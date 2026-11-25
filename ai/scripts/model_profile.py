"""실제 마스킹 요청의 중첩 구간을 계측한다. 운영 코드에 시간 측정 훅을 넣지 않는다."""

import math
import time
from collections import defaultdict
from contextlib import contextmanager

from privmask.protocol import PrivacyError


class Trace:
    def __init__(self, clock=time.perf_counter):
        self.clock = clock
        self.events = []
        self.stack = []

    @contextmanager
    def span(self, name):
        parent = self.stack[-1] if self.stack else None
        event = {"name": name, "parent": parent, "child_ms": 0.0}
        index = len(self.events)
        self.events.append(event)
        self.stack.append(index)
        started = self.clock()
        try:
            yield
        except BaseException as error:
            event["error_type"] = type(error).__name__
            raise
        finally:
            elapsed = (self.clock() - started) * 1000
            self.stack.pop()
            event.update(inclusive_ms=elapsed, self_ms=elapsed - event.pop("child_ms"))
            if parent is not None:
                self.events[parent]["child_ms"] += elapsed


class Calls:
    def __init__(self, original, trace, names):
        self.original, self.trace, self.names = original, trace, names

    def __getattr__(self, name):
        value = getattr(self.original, name)
        if name not in self.names:
            return value

        def call(*args, **kwargs):
            with self.trace.span(self.names[name]):
                return value(*args, **kwargs)

        return call


class Cursor(Calls):
    def __init__(self, original, trace):
        super().__init__(
            original,
            trace,
            {name: "sqlite_fetch" for name in ("fetchone", "fetchmany", "fetchall")},
        )

    def __iter__(self):
        return self

    def __next__(self):
        row = self.fetchone()
        if row is None:
            raise StopIteration
        return row


class Connection(Calls):
    def __init__(self, original, trace):
        super().__init__(original, trace, {})

    def execute(self, sql, *args, **kwargs):
        verb = sql.lstrip().split(None, 1)[0].upper()
        category = (
            "sqlite_commit"
            if verb == "COMMIT"
            else "sqlite_read"
            if verb == "SELECT"
            else "sqlite_begin_rollback"
            if verb in ("BEGIN", "ROLLBACK")
            else "sqlite_write"
        )
        with self.trace.span(category):
            cursor = self.original.execute(sql, *args, **kwargs)
        return Cursor(cursor, self.trace)


@contextmanager
def instrument(trace, store, encoder, retriever, resolver, judge, engine, detector):
    changes = []

    def replace(target, name, value):
        own = name in vars(target)
        previous = vars(target).get(name)
        setattr(target, name, value)
        changes.append((target, name, own, previous))

    def wrap(target, name, stage):
        original = getattr(target, name)

        def call(*args, **kwargs):
            with trace.span(stage):
                return original(*args, **kwargs)

        replace(target, name, call)

    try:
        replace(store, "db", Connection(store.db, trace))
        replace(
            encoder,
            "tokenizer",
            Calls(encoder.tokenizer, trace, {"encode": "e5_tokenize"}),
        )
        replace(encoder, "session", Calls(encoder.session, trace, {"run": "e5_onnx"}))
        replace(judge, "trace", trace)
        for target, method, stage in (
            (encoder, "embed_query", "e5_query_overhead"),
            (encoder, "embed", "e5_passage_overhead"),
            (encoder, "_vector", "e5_tensor_pool_l2"),
            (store, "link_profiles", "candidate_profile_python"),
            (retriever, "_vector", "vector_cache_python"),
            (retriever, "search", "candidate_rank_python"),
            (resolver, "resolve", "resolver_prompt_python"),
            (resolver, "_validate", "decision_validation"),
            (engine, "_known_alias_review", "known_alias_review"),
            (
                detector,
                "detect",
                "ner_detection"
                if detector.source == "local_ner_model"
                else "provided_span_alignment",
            ),
            (engine, "prepare", "prepare_python"),
            (engine, "finalize", "finalize_tokens_payload_python"),
            (engine, "roundtrip", "roundtrip_python"),
            (engine, "restore", "response_restore_python"),
        ):
            wrap(target, method, stage)
        yield
    finally:
        for target, name, own, previous in reversed(changes):
            if own:
                setattr(target, name, previous)
            else:
                delattr(target, name)


def breakdown(events, server_timings):
    """self 시간만 합산하고 엔진 시간은 HTTP wall의 내부 구성으로 기록한다."""
    components = defaultdict(float)
    for event in events:
        components[event["name"]] += event["self_ms"]
    roots = [event for event in events if event["parent"] is None]
    total = sum(event["inclusive_ms"] for event in roots)
    http = components.get("qwen_http", 0)
    prefill = server_timings.get("prompt_ms")
    decode = server_timings.get("predicted_ms")
    engine_partitioned = (
        http > 0
        and all(
            isinstance(v, (int, float)) and math.isfinite(v) and v >= 0
            for v in (prefill, decode)
        )
        and prefill + decode <= http
    )
    if engine_partitioned:
        del components["qwen_http"]
        components.update(
            qwen_prefill=prefill,
            qwen_decode=decode,
            qwen_http_and_server_other=http - prefill - decode,
        )
    rows = [
        {
            "name": name,
            "milliseconds": value,
            "share_percent": value / total * 100 if total else None,
        }
        for name, value in components.items()
    ]
    return {
        "total_ms": total,
        "engine_partitioned": engine_partitioned,
        "server_timings": server_timings,
        "components": sorted(rows, key=lambda row: row["milliseconds"], reverse=True),
        "accounting_error_ms": total - sum(components.values()),
        "note": "Components use exclusive time. Engine timings subdivide HTTP wall; remaining time includes local HTTP, serialization and unreported server work. Missing/inconsistent engine clocks keep HTTP undivided.",
    }


def profile_request(
    store,
    encoder,
    retriever,
    resolver,
    judge,
    engine,
    detector,
    text,
    request_id,
    *,
    expected_ids=None,
):
    trace = Trace()
    prepared = payload = None
    blocked = None
    restored = None
    with instrument(
        trace, store, encoder, retriever, resolver, judge, engine, detector
    ):
        with trace.span("pipeline_python_other"):
            started = time.perf_counter()
            prepared = engine.prepare(
                request_id, text, detector, resolver=resolver, session_id="benchmark"
            )
            try:
                payload = engine.finalize(request_id)
            except PrivacyError as error:
                if error.code != "confirmation_required":
                    raise
                blocked = error.code
            ready_ms = (time.perf_counter() - started) * 1000
            if payload is not None:
                if engine.roundtrip(request_id) != text:
                    raise ValueError("profile_roundtrip_mismatch")
                restored = engine.restore(
                    request_id,
                    {
                        "request_id": request_id,
                        "response_source": "model",
                        "masked_response": payload["masked_text"],
                        "retrieved_record_ids": [],
                        "retrieved_entity_refs": [],
                    },
                )
    result = breakdown(trace.events, judge.last_metrics.get("server_timings", {}))
    result.update(
        events=trace.events,
        pending_mentions=len(prepared["pending"]),
        finalized=payload is not None,
        blocked=blocked,
        ready_ms=ready_ms if payload is not None else None,
        held_ms=ready_ms if blocked else None,
    )
    if expected_ids is not None:
        found = [(m["surface"], m.get("entity_id")) for m in prepared["mentions"]]
        result["correct_links"] = found == expected_ids
        result["echo_matches_input"] = (
            restored["restored_text"] == text if restored else None
        )
        result["clear_names_in_payload"] = (
            sum(name in payload["masked_text"] for name, _ in expected_ids)
            if payload is not None
            else None
        )
    result["prepare_ms"] = next(
        event["inclusive_ms"]
        for event in trace.events
        if event["name"] == "prepare_python"
    )
    return result
