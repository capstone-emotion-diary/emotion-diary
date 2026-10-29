"""Actual E5/link LLM/conversation LLM → confirmed diary recall smoke evaluation.

Uses synthetic inputs and assumed name spans; never claims NER or phone validation.
The caller supplies a running OpenAI-compatible local model server.
"""

import argparse
import hashlib
import json
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

from conversation.client import ConversationClient
from conversation.config import ConversationSettings
from conversation.memory import LazyConversationMemory
from conversation.responder import ConversationResponder
from conversation.service import ConversationService
from conversation.store import ConversationStore
from main import create_app
from privacy_memory.semantic import E5Embedder
from privmask.linking import ContextResolver, LocalLinkJudge
from privmask.local import LocalStore, MaskingEngine
from privmask.ner import explicit_mentions
from privmask.protocol import PrivacyError
from privmask.retrieval import CandidateRetriever


class AssumedSpans:
    source = "synthetic_assumed_name_spans_not_ner"

    def detect(self, text):
        surface = "합성민수"
        start = text.index(surface)
        return explicit_mentions(text, [("PERSON", start, start + len(surface))])


def evaluate(args):
    report = {
        "method": "actual E5 + Qwen linking + conversation model + FastAPI/SQLite; synthetic assumed spans; PC only",
        "model": args.model,
        "steps": [],
        "passed": False,
    }
    if args.gguf:
        with args.gguf.open("rb") as file:
            report["gguf_sha256"] = hashlib.file_digest(file, "sha256").hexdigest()
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="diary-memory-") as directory:
        settings = ConversationSettings(
            server_token="synthetic-model-evaluation-token",
            scope="evaluation",
            database=str(Path(directory) / "server.sqlite3"),
            model_base_url=args.model_url,
            model_name=args.model,
            timeout_seconds=120,
            max_output_tokens=512,
            max_prompt_chars=40000,
            memory_enabled=True,
            memory_e5_directory=str(args.e5_dir),
            memory_e5_file=args.e5_file,
        )
        store = ConversationStore(settings.database)
        memory = LazyConversationMemory(store, settings)
        app = create_app(conversation_settings=settings)
        app.state.conversation_runtime._service = ConversationService(
            store, ConversationResponder(settings), settings, memory
        )
        local_path = Path(directory) / "phone.sqlite3"
        local = LocalStore(local_path)
        try:
            local.register("evaluation", "PERSON", "합성민수", label="회사 동료")
            engine = MaskingEngine(local, "evaluation")
            embedder = E5Embedder(args.e5_dir, model_file=args.e5_file)
            report["encoder_identity"] = embedder.identity
            resolver = ContextResolver(
                CandidateRetriever(embedder, 5),
                LocalLinkJudge(
                    args.model_url, args.model, model_revision=report.get("gguf_sha256")
                ),
            )
            with TestClient(app) as http:

                def request(method, path, body=None):
                    if "합성민수" in json.dumps(body, ensure_ascii=False):
                        raise AssertionError("raw name leaked to server")
                    response = http.request(
                        method,
                        path,
                        json=body,
                        headers={"Authorization": "Bearer " + settings.server_token},
                    )
                    if response.status_code >= 400:
                        raise PrivacyError(response.json()["error"])
                    return response.json()

                def caller():
                    client = ConversationClient(
                        engine, "http://localhost:8000", settings.server_token
                    )
                    client.request = request
                    return client

                def prepare(sid, rid, text):
                    begin = time.perf_counter()
                    prepared = engine.prepare(
                        rid, text, AssumedSpans(), resolver=resolver, session_id=sid
                    )
                    if prepared["pending"]:
                        raise PrivacyError("evaluation_link_requires_confirmation")
                    result = engine.finalize(rid)
                    report["steps"].append(
                        {
                            "stage": rid + "_mask",
                            "seconds": time.perf_counter() - begin,
                            "masked_text": result["masked_text"],
                        }
                    )

                client = caller()
                sid = client.create("source-session")["session_id"]
                prepare(
                    sid,
                    "source-turn",
                    "회사 동료 합성민수와 발표 연습을 했어. 질문은 두 개였어. 추가 질문 없이 짧게 들어줘.",
                )
                begin = time.perf_counter()
                answer = client.send(sid, "source-turn")
                report["steps"].append(
                    {
                        "stage": "source_conversation",
                        "seconds": time.perf_counter() - begin,
                        "reply": answer["masked_reply"],
                    }
                )
                draft = client.diary_draft(sid, "draft")
                prepare(
                    sid,
                    "edit",
                    "회사 동료 합성민수와 발표 연습을 했다. 질문은 세 개였다.",
                )
                draft = client.diary_edit(
                    sid, draft["draft_id"], draft["draft_revision"], "edit"
                )
                confirmed = client.diary_confirm(
                    sid,
                    draft["draft_id"],
                    draft["draft_revision"],
                    "confirm",
                    draft["source_request_ids"],
                )
                client.close(sid, "close-source")
                registry = client.registry_id
                local.close()
                local = LocalStore(local_path)
                engine = MaskingEngine(local, "evaluation")
                client = caller()
                assert client.registry_id == registry
                current = client.create("current-session")["session_id"]
                prepare(
                    current,
                    "recall",
                    "지난번 회사 동료 합성민수와 발표 연습할 때 질문이 몇 개였는지 알려줘. 질문은 하지 마.",
                )
                begin = time.perf_counter()
                result = client.send(current, "recall")
                sources = store.memory_sources("evaluation", registry)
                report["steps"].append(
                    {
                        "stage": "diary_recall_conversation",
                        "seconds": time.perf_counter() - begin,
                        "reply": result["masked_reply"],
                        "memory": result["memory"],
                    }
                )
                report["checks"] = {
                    "registry_survived_restart": client.registry_id == registry,
                    "confirmed_diary_is_only_source": len(sources) == 1
                    and sources[0].get("source_kind") == "confirmed_diary",
                    "confirmed_entry_retrieved": result["memory"]["status"]
                    == "provided"
                    and any(
                        s["request_id"] == confirmed["entry_id"]
                        for s in result["memory"]["sources"]
                    ),
                    "edited_fact_recalled": any(
                        word in result["restored_text"]
                        for word in ["세 개", "세개", "3개", "3 개"]
                    )
                    and not any(
                        word in result["restored_text"]
                        for word in ["두 개", "두개", "2개", "2 개"]
                    ),
                    "local_name_restored": "합성민수" in result["restored_text"],
                }
                report["passed"] = all(report["checks"].values())
        except (PrivacyError, AssertionError) as exc:
            report["error"] = exc.code if isinstance(exc, PrivacyError) else str(exc)
        finally:
            local.close()
    report["elapsed_seconds"] = time.perf_counter() - started
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-url", default="http://127.0.0.1:8081/v1")
    parser.add_argument("--model", default="Qwen3-1.7B-Q4_K_M")
    parser.add_argument("--gguf", type=Path)
    parser.add_argument("--e5-dir", type=Path, required=True)
    parser.add_argument("--e5-file", default="model.onnx")
    parser.add_argument(
        "--out", type=Path, default=Path("runtime/diary-memory-evaluation.json")
    )
    args = parser.parse_args()
    report = evaluate(args)
    print(
        json.dumps(
            {
                "passed": report["passed"],
                "checks": report.get("checks"),
                "error": report.get("error"),
                "report": str(args.out),
            },
            ensure_ascii=False,
        )
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
