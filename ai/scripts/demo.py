"""실제 탐지·임베딩·생성 모델과 FastAPI를 연결하는 합성 문장 시연."""

import argparse
import secrets
import socket
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import uvicorn

from main import create_app
from privacy_memory.api import MemorySettings
from privmask.cli import output
from privmask.detection import LocalModelDetector
from privmask.environment import runtime_info
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError
from privmask.transport import post_json


def main():
    parser = argparse.ArgumentParser(description="실제 모델의 JSON 송수신 시연")
    parser.add_argument("--out", help="기존 결과를 덮어쓰지 않는 새 출력 폴더")
    parser.add_argument("--model-url", default="http://127.0.0.1:8081/v1")
    parser.add_argument("--model", default="Qwen3-1.7B-Q8_0")
    parser.add_argument(
        "--strategy",
        choices=["joint", "per_type", "verified", "verified_all"],
        default="verified",
    )
    parser.add_argument("--ner-dir")
    parser.add_argument("--ner-int8", action="store_true")
    embedding = parser.add_mutually_exclusive_group(required=True)
    embedding.add_argument("--e5-dir")
    embedding.add_argument("--embed-url")
    parser.add_argument("--embed-model", default="")
    parser.add_argument("--response-url", required=True)
    parser.add_argument("--response-model", default="Qwen3-1.7B-Q8_0")
    args = parser.parse_args()
    if args.embed_url and not args.embed_model:
        parser.error("HTTP 임베딩에는 --embed-model이 필요합니다.")

    root = (
        Path(args.out)
        if args.out
        else Path("runtime")
        / (
            "demo-"
            + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            + "-"
            + secrets.token_hex(2)
        )
    )
    root.mkdir(parents=True, exist_ok=False)
    phone, wire = root / "phone", root / "wire"
    token = secrets.token_urlsafe(24)
    settings = MemorySettings(
        token=token,
        database=str(root / "server" / "memory.sqlite3"),
        e5_directory=args.e5_dir or "",
        embedding_url=args.embed_url or "",
        embedding_model=args.embed_model,
        response_url=args.response_url,
        response_model=args.response_model,
    )
    app = create_app(settings)
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, log_level="warning"))
    listener = socket.socket()
    thread = None
    store = None
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        address = f"http://127.0.0.1:{listener.getsockname()[1]}"
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [listener]}, daemon=True
        )
        thread.start()
        started = time.monotonic()
        while not server.started:
            if not thread.is_alive() or time.monotonic() - started > 10:
                raise PrivacyError("memory_server_startup_failed")
            time.sleep(0.05)

        store = LocalStore(phone / "local.sqlite3")
        engine = MaskingEngine(store)
        friend = store.register("demo", "PERSON", "김민수", "대학 친구")
        colleague = store.register("demo", "PERSON", "김민수", "회사 동료")
        organization = store.register(
            "demo", "ORGANIZATION", "가람대학교", "합성 기관", ["가람대"]
        )
        if args.ner_dir:
            from privmask.ner import NERDetector

            detector = NERDetector(args.ner_dir, args.ner_int8)
        else:
            detector = LocalModelDetector(
                args.model_url, args.model, strategy=args.strategy
            )

        cases = [
            ("demo_001", "김민수와 가람대학교에서 만났다.", friend),
            ("demo_002", "김민수와 회의했다.", colleague),
            ("demo_003", "김민수와 다시 산책했다.", friend),
            (
                "demo_contacts",
                "전화는 010-0000-0000, 메일은 User@EXAMPLE.COM이다.",
                friend,
            ),
        ]
        evidence = []
        for rid, text, person in cases:
            sent = False
            output({"request_id": rid, "text": text}, phone / f"{rid}.input.json")
            try:
                prepared = engine.prepare(rid, text, detector)
                output(prepared, phone / f"{rid}.prepared.json")
                decisions = []
                for pending in prepared["pending"]:
                    if pending["type"] == "PERSON":
                        selected, aliases = person, {person["canonical"]}
                    else:
                        selected, aliases = (
                            organization,
                            {organization["canonical"], "가람대"},
                        )
                    if pending["surface"] not in aliases:
                        raise PrivacyError("confirmation_required", stage="identity")
                    decisions.append(
                        {
                            "mention_id": pending["mention_id"],
                            "action": "select_existing",
                            "entity_id": selected["entity_id"],
                        }
                    )
                confirmation = {
                    "request_id": rid,
                    "local_fingerprint": prepared["local_fingerprint"],
                    "decisions": decisions,
                }
                output(confirmation, phone / f"{rid}.confirmation.json")
                payload = engine.finalize(rid, confirmation)
                output(payload, wire / f"{rid}.request.json")
                sent = True
                response = post_json(address + "/v1/memory", payload, token)
                output(response, wire / f"{rid}.response.json")
                output(engine.restore(rid, response), phone / f"{rid}.restored.json")
                evidence.append(
                    {
                        "request_id": rid,
                        "status": "completed",
                        "masked_text": payload["masked_text"],
                        "candidate_review": None,
                        "retrieved_record_ids": response["retrieved_record_ids"],
                        "roundtrip_exact": engine.roundtrip(rid) == text,
                    }
                )
            except PrivacyError as exc:
                evidence.append(
                    {
                        "request_id": rid,
                        "status": "error" if sent else "held",
                        "sent": sent,
                        **exc.details(),
                    }
                )
            finally:
                output(detector.trace, phone / f"{rid}.model-trace.local-only.json")

        ambiguous = {"request_id": "demo_004", "sent": False}
        try:
            pending = engine.prepare("demo_004", "김민수를 만났다.", detector)
            output(pending, phone / "demo_004.pending.json")
            engine.finalize("demo_004")
            ambiguous["status"] = "finalized_without_confirmation"
        except PrivacyError as exc:
            ambiguous["status"] = exc.code

        completed = all(case["status"] == "completed" for case in evidence)
        report = {
            "status": "model_demo_completed" if completed else "partial_demo",
            "transport": "real_fastapi_loopback_http",
            "detection_source": detector.source,
            "model": detector.model,
            "detector_strategy": detector.strategy,
            "response_model": args.response_model,
            "response_source": "model",
            "embedding_kind": "model",
            "dataset_role": "synthetic_demonstration_not_accuracy_benchmark",
            "identity_decisions": "scripted_confirmation_not_automatic_entity_resolution",
            "gold_comparison": False,
            "note": "탐지 정답·정확도는 평가하지 않는다. 오탐·미탐은 실제 출력에서 확인한다.",
            **runtime_info(),
            "cases": evidence,
            "ambiguous_request": ambiguous,
            "output_directory": str(root.resolve()),
        }
        output(store.list_entities("demo"), phone / "registry.local-only.json")
        output(report, root / "report.json")
        output(report)
        return 0 if completed else 2
    finally:
        if store is not None:
            store.close()
        server.should_exit = True
        if thread is not None:
            thread.join(timeout=10)
        listener.close()


if __name__ == "__main__":
    raise SystemExit(main())
