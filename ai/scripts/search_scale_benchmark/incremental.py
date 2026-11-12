"""Use actual save hooks to append 100 diaries to a copy of the 1k fixture."""

import argparse
import json
import shutil
import statistics
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import Mock


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--model", type=Path, required=True)
    p.add_argument("--folder", type=Path, required=True)
    p.add_argument("--mode", choices=["eager", "lazy"], default="eager")
    args = p.parse_args()
    sys.path.insert(0, str(args.repo / "ai"))
    from conversation.config import ConversationSettings
    from conversation.diary import DiaryService
    from conversation.memory import ConversationMemory, SQLiteVectorIndex
    from conversation.service import ConversationService
    from conversation.store import ConversationStore
    from privacy_memory.semantic import E5Embedder
    from privmask.protocol import POLICY_VERSION, SCHEMA_VERSION, TYPES, refs_for

    out = args.folder / ("incremental-" + args.mode)
    out.mkdir(exist_ok=True)
    for name in ["sources.sqlite3", "vectors.sqlite3"]:
        if (out / name).exists():
            raise RuntimeError("Use fresh incremental folder")
        shutil.copyfile(args.folder / "1000" / name, out / name)
    encoder = E5Embedder(args.model, windowed=True)
    calls = [0]

    class Count:
        identity = encoder.identity

        def embed(self, text):
            calls[0] += 1
            return encoder.embed(text)

        def embed_query(self, text):
            return encoder.embed_query(text)

    store = ConversationStore(out / "sources.sqlite3")
    memory = ConversationMemory(
        store, Count(), SQLiteVectorIndex(out / "vectors.sqlite3")
    )
    settings = ConversationSettings(
        server_token="synthetic-fixture-only", memory_enabled=True
    )
    responder = Mock()
    responder.respond.return_value = {"reply": "알겠습니다.", "action": "respond"}
    service = ConversationService(
        store, responder, settings, memory if args.mode == "eager" else None
    )
    diary = DiaryService(store, settings, memory if args.mode == "eager" else None)
    from itertools import count

    serial = count(1)
    uuid.uuid4 = lambda: uuid.UUID(int=next(serial))
    samples = []
    start_batch = time.perf_counter()
    for i in range(100):
        start = time.perf_counter()
        sid = service.create(
            "bench", {"request_id": uuid.uuid4().hex, "registry_id": "reg"}
        )["session_id"]
        text = f"오늘 발표 연습 {i}번을 진행하고 질문에 답했어."
        message = {
            "schema_version": SCHEMA_VERSION,
            "policy_version": POLICY_VERSION,
            "request_id": uuid.uuid4().hex,
            "masked_text": text,
            "entity_refs": refs_for(text),
            "active_types": list(TYPES),
        }
        service.turn("bench", sid, {"expected_revision": 0, "message": message})
        draft = diary.execute(
            "bench",
            sid,
            "draft",
            {"request_id": uuid.uuid4().hex, "expected_revision": 1},
        )
        diary.execute(
            "bench",
            sid,
            "confirm_diary",
            {
                "request_id": uuid.uuid4().hex,
                "draft_id": draft["draft_id"],
                "expected_draft_revision": draft["draft_revision"],
                "confirmed": True,
                "reviewed_source_ids": draft["source_request_ids"],
            },
        )
        service.close(
            "bench", sid, {"request_id": uuid.uuid4().hex, "expected_revision": 1}
        )
        samples.append((time.perf_counter() - start) * 1000)
    total = (time.perf_counter() - start_batch) * 1000
    added_calls = calls[0]
    searches = []
    for _ in range(8):
        start = time.perf_counter()
        memory.retrieve(
            "bench",
            "reg",
            "지난 발표 연습을 기억해?",
            [],
            {f"[PERSON_{i:03d}]" for i in range(1, 5)},
        )
        searches.append((time.perf_counter() - start) * 1000)
    result = {
        "mode": args.mode,
        "new_diaries": 100,
        "new_document_calls": added_calls,
        "search_document_calls": calls[0] - added_calls,
        "batch_total_ms": total,
        "full_save_median_ms": statistics.median(samples),
        "full_save_max_ms": max(samples),
        "search_median_ms": statistics.median(searches),
        "search_samples_ms": searches,
        "limitations": [
            "Copy of benchmark DB; previous 1000 short synthetic records plus 100 new ones.",
            "Turn responder is a fixture. Save timing includes session create/turn/draft/confirm/close, but no external LLM.",
            "New diary embeddings use actual E5, no text deduplication cache.",
        ],
    }
    (out / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
