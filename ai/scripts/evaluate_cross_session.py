"""Compare retrieval locally or measure Bedrock replies via the streaming HTTP API."""

import argparse
import json
import os
import secrets
import socket
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import boto3
import httpx
import uvicorn
from evaluate_conversation_stream import measure

from conversation.config import ConversationSettings
from conversation.diary import DiaryService
from conversation.memory import LazyConversationMemory
from conversation.prompts import PROMPT_VERSION
from conversation.service import ConversationService
from conversation.store import ConversationStore
from main import create_app
from privmask.protocol import POLICY_VERSION, SCHEMA_VERSION, TYPES, refs_for

AI = Path(__file__).resolve().parents[1]
REGISTRY = "synthetic"
REFS = refs_for("[PERSON_001] [PERSON_002]")


def message(text, key):
    return dict(
        schema_version=SCHEMA_VERSION,
        policy_version=POLICY_VERSION,
        request_id=key,
        masked_text=text,
        entity_refs=refs_for(text),
        active_types=list(TYPES),
    )


def seed(settings, scenarios):
    store = ConversationStore(settings.database)
    memory = LazyConversationMemory(store, settings)
    responder = Mock()
    responder.respond.return_value = {"reply": "네.", "action": "respond"}
    chat = ConversationService(store, responder, settings, memory)
    diary = DiaryService(store, settings, memory)
    for name, turns in scenarios["histories"].items():
        sid = chat.create(
            settings.scope, {"request_id": name, "registry_id": REGISTRY}
        )["session_id"]
        for i, text in enumerate(turns):
            chat.turn(
                settings.scope,
                sid,
                {"expected_revision": i, "message": message(text, f"seed-{i}")},
            )
        if name in scenarios["confirmed"]:
            draft = diary.execute(
                settings.scope,
                sid,
                "draft",
                {"expected_revision": len(turns), "request_id": "draft"},
            )
            edited = diary.execute(
                settings.scope,
                sid,
                "edit_draft",
                {
                    "request_id": "edit",
                    "draft_id": draft["draft_id"],
                    "expected_draft_revision": draft["draft_revision"],
                    "message": message(scenarios["confirmed"][name], "edit"),
                },
            )
            diary.execute(
                settings.scope,
                sid,
                "confirm_diary",
                {
                    "request_id": "confirm",
                    "draft_id": edited["draft_id"],
                    "expected_draft_revision": edited["draft_revision"],
                    "confirmed": True,
                    "reviewed_source_ids": edited["source_request_ids"],
                },
            )
        chat.close(
            settings.scope,
            sid,
            {"expected_revision": len(turns), "request_id": "close"},
        )
    return memory, {
        s["source_id"]: s["masked_text"]
        for s in store.memory_sources(settings.scope, REGISTRY)
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--scenario", type=Path, default=AI / "evaluation/cross-session-v15.json"
    )
    parser.add_argument("--without-memory", action="store_true")
    parser.add_argument(
        "--timeout", type=int, choices=range(1, 121), metavar="SECONDS", default=120
    )
    parser.add_argument("--local-retrieval", action="store_true")
    parser.add_argument("--profile", help="AWS CLI profile for the live comparison")
    parser.add_argument(
        "--account", help="Expected account, checked before invoking Bedrock"
    )
    args = parser.parse_args()
    model = "au.anthropic.claude-sonnet-4-6"
    region = "ap-southeast-2"
    if not args.local_retrieval:
        if not args.profile or not args.account:
            parser.error("Live evaluation requires --profile and --account")
        if any(
            os.getenv(k)
            for k in (
                "AWS_ACCESS_KEY_ID",
                "AWS_SESSION_TOKEN",
                "AWS_SECRET_ACCESS_KEY",
                "AWS_BEARER_TOKEN_BEDROCK",
            )
        ):
            raise ValueError("Use the named account profile")
        os.environ.update(AWS_PROFILE=args.profile, AWS_DEFAULT_REGION=region)
        if (
            boto3.Session().client("sts").get_caller_identity()["Account"]
            != args.account
        ):
            raise ValueError("Unexpected AWS account")
    args.output.mkdir(parents=True, exist_ok=False)
    scenarios = json.loads(args.scenario.read_text(encoding="utf-8"))
    settings = ConversationSettings(
        database=str(args.output / "sessions.sqlite3"),
        server_token=secrets.token_hex(24),
        provider="bedrock",
        model_name=model,
        bedrock_region=region,
        bedrock_output_mode="json_schema",
        timeout_seconds=args.timeout,
        memory_enabled=not args.without_memory,
        memory_e5_directory=str(AI / "models/multilingual-e5-small-portable"),
        memory_e5_file="model.onnx",
    )
    memory, sources = seed(settings, scenarios)
    report = {
        "policy": PROMPT_VERSION,
        "memory": settings.memory_enabled,
        "local_retrieval_only": args.local_retrieval,
        "model": None if args.local_retrieval else model,
        "rows": [],
    }
    output = args.output / "report.json"

    def save(row):
        report["rows"].append(row)
        output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    if args.local_retrieval:
        for name, turns in scenarios["sessions"].items():
            history = []
            for text in turns:
                start = time.perf_counter()
                records, status = (
                    memory.retrieve(
                        settings.scope,
                        REGISTRY,
                        text,
                        history,
                        {r["token"] for r in REFS},
                    )
                    if settings.memory_enabled
                    else ([], "disabled")
                )
                save(
                    dict(
                        case=name,
                        user=text,
                        status=status,
                        ms=round((time.perf_counter() - start) * 1000),
                        sources=[r["masked_text"] for r in records],
                    )
                )
                history.append({"payload": {"masked_text": text}, "reply": ""})
        return
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(conversation_settings=settings),
            log_level="error",
            access_log=False,
        )
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        worker.start()
        try:
            while not server.started:
                if not worker.is_alive():
                    raise RuntimeError("HTTP server startup failed")
                time.sleep(0.02)
            with httpx.Client(
                base_url=f"http://127.0.0.1:{sock.getsockname()[1]}",
                headers={"Authorization": "Bearer " + settings.server_token},
                timeout=150,
                trust_env=False,
            ) as client:
                for name, turns in scenarios["sessions"].items():
                    created = client.post(
                        "/v1/conversations",
                        json={"request_id": "new-" + name, "registry_id": REGISTRY},
                    )
                    created.raise_for_status()
                    path = "/v1/conversations/" + created.json()["session_id"]
                    for i, text in enumerate(turns):
                        row = measure(
                            client,
                            path + "/turns/stream",
                            {
                                "expected_revision": i,
                                "message": message(text, f"turn-{i}"),
                                "memory_entity_refs": REFS,
                                "use_memory": settings.memory_enabled,
                            },
                        )
                        data = row.pop("data")
                        save(
                            dict(
                                case=name,
                                user=text,
                                **row,
                                reply=data.get("masked_reply"),
                                error=data.get("error"),
                                sources=[
                                    sources[s["source_id"]]
                                    for s in data.get("memory", {}).get("sources", [])
                                ],
                            )
                        )
                        if row["status"] != "done":
                            break
                    else:
                        start = time.perf_counter()
                        d = client.post(
                            path + "/diary-generate",
                            json={
                                "request_id": "diary",
                                "expected_revision": len(turns),
                            },
                        ).json()
                        save(
                            dict(
                                case=name,
                                diary=d.get("masked_text"),
                                error=d.get("error"),
                                total_ms=round((time.perf_counter() - start) * 1000),
                            )
                        )
        finally:
            server.should_exit = True
            worker.join()


if __name__ == "__main__":
    main()
