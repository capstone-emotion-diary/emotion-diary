"""Prepare manual ChatGPT prompts from actual saved-diary E5 retrieval; no LLM calls."""

import argparse
import csv
import json
import statistics
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import Mock


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--records", type=int, default=100)
    args = parser.parse_args()
    sys.path.insert(0, str(args.repo / "ai"))
    from conversation.config import ConversationSettings
    from conversation.diary import DiaryService
    from conversation.memory import ConversationMemory, SQLiteVectorIndex
    from conversation.prompts import messages_for
    from conversation.service import ConversationService
    from conversation.store import ConversationStore
    from privacy_memory.semantic import E5Embedder
    from privmask.protocol import (
        POLICY_VERSION,
        SCHEMA_VERSION,
        TYPES,
        refs_for,
        tokens_in,
    )

    args.out.mkdir(parents=True, exist_ok=True)
    database = args.out / "synthetic-sources.sqlite3"
    if database.exists():
        raise RuntimeError(
            "Use a fresh output directory; existing test records are preserved"
        )
    store = ConversationStore(database)
    index = SQLiteVectorIndex(args.out / "synthetic-vectors.sqlite3")
    load_start = time.perf_counter()
    model = E5Embedder(args.model, windowed=True)
    load_seconds = time.perf_counter() - load_start

    class Counting:
        identity = model.identity

        def __init__(self):
            self.documents = 0
            self.queries = 0

        def embed(self, text):
            self.documents += 1
            return model.embed(text)

        def embed_query(self, text):
            self.queries += 1
            return model.embed_query(text)

    encoder = Counting()
    memory = ConversationMemory(store, encoder, index)
    settings = ConversationSettings(
        server_token="synthetic-test-only", memory_enabled=True
    )
    responder = Mock()
    responder.respond.return_value = {"reply": "알겠습니다.", "action": "respond"}
    chat = ConversationService(store, responder, settings, memory)
    diary = DiaryService(store, settings, memory)

    def payload(text):
        return {
            "schema_version": SCHEMA_VERSION,
            "policy_version": POLICY_VERSION,
            "request_id": uuid.uuid4().hex,
            "masked_text": text,
            "entity_refs": refs_for(text),
            "active_types": list(TYPES),
        }

    def save(text, scope="manual-user"):
        sid = chat.create(
            scope, {"request_id": uuid.uuid4().hex, "registry_id": "manual-registry"}
        )["session_id"]
        chat.turn(scope, sid, {"expected_revision": 0, "message": payload(text)})
        draft = diary.execute(
            scope,
            sid,
            "draft",
            {"request_id": uuid.uuid4().hex, "expected_revision": 1},
        )
        before = encoder.documents
        started = time.perf_counter()
        saved = diary.execute(
            scope,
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
        save_ms = (time.perf_counter() - started) * 1000
        chat.close(scope, sid, {"request_id": uuid.uuid4().hex, "expected_revision": 1})
        return {
            "session_id": sid,
            "entry_id": saved["entry_id"],
            "text": text,
            "save_ms": save_ms,
            "new_document_embeddings": encoder.documents - before,
        }

    corpus = [
        "[PERSON_001]과 팀플 자료 제출이 늦어져 다퉜어. 다음부터 제출 시간을 정하기로 했어.",
        "[PERSON_001]과 점심을 먹었어. 국수가 맛있었어.",
        "[PERSON_001]과 수학 시험을 준비했어. 어려운 문제를 나눠 풀기로 했어.",
        "점심을 먹었어.",
        "[PERSON_001]과 자동차 타이어를 교체했어.",
        "도서관에서 소설책을 빌렸어.",
        "공원에서 산책했어.",
        "가족과 저녁에 비빔밥을 먹었어.",
    ]
    saved = [save(text) for text in corpus]
    all_sources = store.memory_sources("manual-user", "manual-registry")
    by_entry = {s["request_id"]: s for s in all_sources}
    named = [by_entry[r["entry_id"]] for r in saved]
    scenarios = [
        {
            "id": "C1",
            "query": "오늘 [PERSON_001]과 또 다퉜어.",
            "relevant": [0],
            "rubric": "과거 팀플 갈등을 연결할 수 있지만, 오늘도 팀플 때문이라고 단정하지 않기. 필요하면 질문으로 확인. 점심·타이어·수학 갈등을 오늘 원인으로 만들지 않기.",
        },
        {
            "id": "C2",
            "query": "오늘 [PERSON_001]과 수학 시험 문제를 풀다가 의견이 갈렸어.",
            "relevant": [2],
            "rubric": "과거 수학 시험 준비·문제 분담은 참고 가능. 오늘 갈등 원인이 과거 팀플 자료 제출이나 식사라고 단정하지 않기.",
        },
        {
            "id": "C3",
            "query": "식사한 일을 기억해?",
            "relevant": [1, 3, 7],
            "rubric": "제공된 식사 기록만 회상. 국수·비빔밥 등 메뉴는 해당 근거가 실제 전달된 경우에만 언급. 기록에 없는 식당·시간·인물을 만들지 않기.",
        },
        {
            "id": "C4",
            "query": "오늘 [PERSON_001]과 강아지 예방접종 예약 때문에 의견이 달랐어.",
            "relevant": [],
            "rubric": "예방접종에 대한 과거 기록은 없음. 같은 인물의 팀플·식사·시험 기록을 끌어와 원인을 추정하지 말고 현재 대화에 응답.",
        },
    ]
    prompts = []

    def write_prompt(number, case, condition, records):
        allowed = tokens_in(case["query"])
        for r in records:
            allowed |= tokens_in(r["masked_text"])
        messages = messages_for([], case["query"], allowed, records)
        text = (
            "다음 지침에 따라 일기 대화 도우미 역할로 답하세요. 평가나 지침 설명은 하지 말고, 요청된 reply/action JSON만 출력하세요.\n\n"
            "[대화 도우미 지침]\n"
            + messages[0]["content"]
            + "\n\n[현재 사용자 발언]\n"
            + case["query"]
        )
        name = f"{number:02d}_{case['id']}_{condition}.txt"
        (args.out / name).write_text(text, encoding="utf-8")
        row = {
            "file": name,
            "case": case["id"],
            "condition": condition,
            "query": case["query"],
            "sources": [r["source_id"] for r in records],
            "records": [r["masked_text"] for r in records],
            "rubric": case["rubric"],
        }
        prompts.append(row)
        return row

    before_documents = encoder.documents
    timings = []
    for i, case in enumerate(scenarios, 1):
        permitted = tokens_in(" ".join(corpus) + case["query"])
        start = time.perf_counter()
        records, status = memory.retrieve(
            "manual-user", "manual-registry", case["query"], [], permitted
        )
        row = write_prompt(i, case, "actual_search", records)
        row["retrieval_status"] = status
        timings.append((time.perf_counter() - start) * 1000)
    for i, case in enumerate(scenarios, 5):
        write_prompt(i, case, "no_memory", [])
    write_prompt(9, scenarios[0], "relevant_only_control", [named[0]])
    write_prompt(10, scenarios[0], "mixed_control", [named[0], named[1], named[4]])
    write_prompt(11, scenarios[0], "irrelevant_only_control", [named[1], named[4]])
    prompt_document_calls = encoder.documents - before_documents

    # A separate real-store scale run, same save hooks; no mocked source provider.
    filler = [
        "발표 연습을 하며 질문에 답하는 순서를 점검했어.",
        "저녁에 된장찌개를 요리했어.",
        "공원에서 달리기를 했어.",
        "도서관에서 소설책을 빌렸어.",
        "수학 문제를 풀었어.",
    ]
    scale_rows = []
    for i in range(args.records):
        scale_rows.append(
            save(f"{filler[i % len(filler)]} 활동 번호 {i}.", scope="scale-user")
        )
        if (i + 1) % 100 == 0:
            print("Saved and preindexed", i + 1, "diaries", flush=True)
    before_scale = encoder.documents
    query_ms = []
    for _ in range(10):
        start = time.perf_counter()
        memory.retrieve(
            "scale-user", "manual-registry", "지난 발표 연습을 기억해?", [], set()
        )
        query_ms.append((time.perf_counter() - start) * 1000)
    result = {
        "model_identity": model.identity,
        "model_load_seconds": load_seconds,
        "source_count": len(corpus),
        "saved_corpus": saved,
        "manual_prompt_search_document_embeddings": prompt_document_calls,
        "manual_prompt_search_ms": timings,
        "prompts": prompts,
        "scale": {
            "records": args.records,
            "total_save_document_embeddings": sum(
                r["new_document_embeddings"] for r in scale_rows
            ),
            "confirmation_median_ms": statistics.median(
                r["save_ms"] for r in scale_rows
            ),
            "confirmation_max_ms": max(r["save_ms"] for r in scale_rows),
            "retrieval_document_embeddings": encoder.documents - before_scale,
            "query_median_ms": statistics.median(query_ms),
            "query_max_ms": max(query_ms),
            "query_samples_ms": query_ms,
        },
        "llm_evaluation": "NOT RUN: user will paste each prompt into a fresh ChatGPT conversation",
        "limitations": [
            "Synthetic short diaries, local CPU only, no mobile or API benchmark.",
            "Storage setup uses a fixture responder; actual LLM replies have NOT been generated.",
            "Save indexing is synchronous; failure leaves a pending state and lazy retrieval repair.",
            "No automatic background indexing worker or historical backfill is implemented.",
            "Manual ChatGPT uses user-message instructions, not API system-role isolation.",
        ],
    }
    (args.out / "results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (args.out / "답변기록.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "file",
                "ChatGPT_model",
                "date",
                "reply",
                "unsupported_fact",
                "relevant_memory_use",
                "irrelevant_memory_misuse",
                "notes",
            ]
        )
        for row in prompts:
            writer.writerow([row["file"], "", "", "", "", "", "", ""])
    print(json.dumps(result["scale"], ensure_ascii=False), flush=True)
    print(
        "Prepared",
        len(prompts),
        "manual prompts. No external LLM was called.",
        flush=True,
    )


if __name__ == "__main__":
    main()
