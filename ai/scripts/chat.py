"""외부 대화 API를 사용하는 JSON·대화형 CLI. 원문은 로컬에서 먼저 치환한다."""

import argparse
import os
import sqlite3
import sys
import uuid
from pathlib import Path

from conversation.client import ConversationClient
from privmask.cli import output
from privmask.detection import LocalModelDetector
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError, canonical_json


def talk(args, engine, client):
    session_id = args.session_id
    if session_id is None:
        session_id = client.create("create_" + uuid.uuid4().hex)["session_id"]
    else:
        client.link(session_id)
    output(
        {
            "session_id": session_id,
            "commands": {":quit": "종료", ":exit": "대화 보존 후 나가기"},
        }
    )
    detector = None
    while True:
        try:
            text = input("나> ").strip()
        except (EOFError, KeyboardInterrupt):
            output({"session_id": session_id, "status": "paused"})
            return 0
        if text == ":exit":
            output({"session_id": session_id, "status": "paused"})
            return 0
        if text == ":quit":
            output(client.close(session_id))
            return 0
        if not text:
            continue
        request_id = "chat_" + uuid.uuid4().hex
        input_path = Path("runtime/chat-local") / f"{request_id}.input.json"
        output({"request_id": request_id, "text": text}, input_path)
        try:
            if detector is None:
                if args.ner_dir:
                    from privmask.ner import NERDetector

                    detector = NERDetector(args.ner_dir, args.ner_int8)
                else:
                    detector = LocalModelDetector(
                        args.detector_url, args.detector_model, strategy=args.strategy
                    )
            prepared = engine.prepare(request_id, text, detector)
            if prepared["pending"]:
                path = Path("runtime/chat-local") / f"{request_id}.prepared.json"
                output(prepared, path)
                output(
                    {
                        "status": "needs_confirmation",
                        "session_id": session_id,
                        "request_id": request_id,
                        "prepared_file": str(path),
                        "next": "로컬에서 finalize 확인 후 같은 session_id와 request_id로 chat send를 실행하세요.",
                    }
                )
                return 2
            engine.finalize(request_id)
            result = client.send(session_id, request_id)
            print("AI> " + result["restored_text"])
        except PrivacyError as exc:
            output(
                {
                    "status": "error",
                    "session_id": session_id,
                    "request_id": request_id,
                    "input_file": str(input_path),
                    **exc.details(),
                    "next": "입력은 로컬 파일에 보존됩니다. 확정된 요청은 같은 ID로 send하고 미확정 요청은 입력 파일로 prepare부터 다시 진행하세요.",
                }
            )
            return 2


def main(argv=None):
    parser = argparse.ArgumentParser(description="마스킹된 여러 턴의 일기 대화")
    parser.add_argument("--db", default="runtime/phone/local.sqlite3")
    parser.add_argument("--scope", default="demo")
    parser.add_argument("--server", default="http://127.0.0.1:8000")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create")
    create.add_argument("--request-id", required=True)
    create.add_argument("--out")
    send = commands.add_parser("send")
    send.add_argument("--session-id", required=True)
    send.add_argument("--request-id", required=True)
    send.add_argument("--out")
    show = commands.add_parser("show")
    show.add_argument("--session-id", required=True)
    show.add_argument("--out")
    close = commands.add_parser("close")
    close.add_argument("--session-id", required=True)
    close.add_argument("--request-id")
    close.add_argument("--out")
    interactive = commands.add_parser("talk")
    interactive.add_argument("--session-id")
    interactive.add_argument("--ner-dir")
    interactive.add_argument("--ner-int8", action="store_true")
    interactive.add_argument("--detector-url", default="http://127.0.0.1:8081/v1")
    interactive.add_argument("--detector-model", default="Qwen3-1.7B-Q8_0")
    interactive.add_argument(
        "--strategy",
        choices=["joint", "per_type", "verified", "verified_all"],
        default="verified",
    )
    args = parser.parse_args(argv)
    store = None
    try:
        token = os.environ.get("CONVERSATION_SERVER_TOKEN") or os.environ.get(
            "PRIVMASK_SERVER_TOKEN", ""
        )
        store = LocalStore(args.db)
        engine = MaskingEngine(store, args.scope)
        client = ConversationClient(engine, args.server, token)
        if args.command == "talk":
            return talk(args, engine, client)
        if args.command == "create":
            result = client.create(args.request_id)
        elif args.command == "send":
            result = client.send(args.session_id, args.request_id)
        elif args.command == "show":
            result = client.show(args.session_id)
        else:
            result = client.close(args.session_id, args.request_id)
        output(result, args.out)
        return 0
    except PrivacyError as exc:
        print(canonical_json({"status": "error", **exc.details()}), file=sys.stderr)
        return 2
    except (OSError, ValueError, sqlite3.Error):
        print(
            canonical_json({"status": "error", "error": "local_operation_failed"}),
            file=sys.stderr,
        )
        return 2
    finally:
        if store is not None:
            store.close()


if __name__ == "__main__":
    raise SystemExit(main())
