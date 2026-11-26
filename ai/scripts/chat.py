"""외부 대화 API를 사용하는 JSON·대화형 CLI. 원문은 로컬에서 먼저 치환한다."""

import argparse
import os
import sqlite3
import sys
import uuid
from pathlib import Path

from conversation.client import ConversationClient
from conversation.prompts import STYLES
from privmask.cli import output
from privmask.detectors import build_detector
from privmask.link_options import add_link_options, context_resolver
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError, canonical_json


def send_turn(args, engine, client, session_id, request_id, **options):
    if args.demo:
        print(f"원문 [{request_id}]  {engine.roundtrip(request_id)}")
        print("전송 문장  " + engine.payload(request_id)["masked_text"], flush=True)
    result = client.send(session_id, request_id, **options)
    if args.demo:
        print("서버 AI 답변  " + result["masked_reply"], flush=True)
    return result


def talk(args, engine, client):
    resolver = context_resolver(args)
    session_id = args.session_id
    if session_id is None:
        style = getattr(args, "style", None)
        session_id = client.create("create_" + uuid.uuid4().hex, style)["session_id"]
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
                if args.combined:
                    detector = build_detector(
                        "combined", ner_directory=args.ner_dir, quantized=args.ner_int8
                    )
                elif args.ner_dir:
                    detector = build_detector(
                        "ner", directory=args.ner_dir, quantized=args.ner_int8
                    )
                else:
                    detector = build_detector(
                        "llm",
                        base_url=args.detector_url,
                        model=args.detector_model,
                        strategy=args.strategy,
                    )
            prepared = engine.prepare(
                request_id, text, detector, resolver=resolver, session_id=session_id
            )
            if prepared["pending"]:
                path = Path("runtime/chat-local") / f"{request_id}.prepared.json"
                output(prepared, path)
                output(
                    {
                        "status": "needs_confirmation",
                        "session_id": session_id,
                        "request_id": request_id,
                        "prepared_file": str(path),
                        "next": "로컬에서 finalize 확인 후 같은 session_id와 request_id로 chat send"
                        + (" --demo" if args.demo else "")
                        + "를 실행하세요.",
                    }
                )
                return 2
            engine.finalize(request_id)
            result = send_turn(args, engine, client, session_id, request_id)
            if not args.demo:
                print("AI> " + result["restored_text"])
        except PrivacyError as exc:
            output(
                {
                    "status": "error",
                    "session_id": session_id,
                    "request_id": request_id,
                    "input_file": str(input_path),
                    **exc.details(),
                    "next": (
                        "응답을 받지 못했습니다. 다시 생성하면 추가 비용이 발생할 수 있습니다. "
                        "chat show로 pending_generation.attempt를 조회하고, 원할 때만 "
                        "chat send --regenerate-after-attempt N을 명시하세요."
                        if exc.code == "bedrock_outcome_unknown"
                        else "입력은 로컬 파일에 보존됩니다. 같은 ID로 상태를 확인하고 전송하세요."
                    ),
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
    create.add_argument("--style", choices=STYLES, help="대화 방식(기본 guided)")
    create.add_argument("--out")
    send = commands.add_parser("send")
    send.add_argument("--session-id", required=True)
    send.add_argument("--request-id", required=True)
    send.add_argument("--out")
    send.add_argument("--no-memory", action="store_true")
    send.add_argument(
        "--regenerate-after-attempt",
        type=int,
        help="추가 비용 가능성에 동의하고 조회한 미해결 attempt를 한 번 재생성합니다.",
    )
    show = commands.add_parser("show")
    show.add_argument("--session-id", required=True)
    show.add_argument("--out")
    close = commands.add_parser("close")
    close.add_argument("--session-id", required=True)
    close.add_argument("--request-id")
    close.add_argument("--out")
    exclude = commands.add_parser("exclude-memory")
    exclude.add_argument("--session-id", required=True)
    exclude.add_argument("--out")
    interactive = commands.add_parser("talk")
    interactive.add_argument("--session-id")
    interactive.add_argument(
        "--style", choices=STYLES, help="새 세션의 대화 방식(기본 guided)"
    )
    interactive.add_argument(
        "--combined", action="store_true", help="한국어 사람·기관 및 연락처 결합 탐지"
    )
    interactive.add_argument("--ner-dir")
    interactive.add_argument("--ner-int8", action="store_true")
    interactive.add_argument("--detector-url", default="http://127.0.0.1:8081/v1")
    interactive.add_argument("--detector-model", default="Qwen3-1.7B-Q8_0")
    interactive.add_argument(
        "--strategy",
        choices=["joint", "per_type", "verified", "verified_all"],
        default="verified",
    )
    for command in (interactive, send):
        command.add_argument(
            "--demo",
            action="store_true",
            help="같은 턴의 원문, 전송 문장, 서버 답변을 터미널에 표시",
        )
    add_link_options(interactive)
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
            result = client.create(args.request_id, args.style)
        elif args.command == "send":
            result = send_turn(
                args,
                engine,
                client,
                args.session_id,
                args.request_id,
                regenerate_after_attempt=args.regenerate_after_attempt,
                use_memory=not args.no_memory,
            )
        elif args.command == "show":
            result = client.show(args.session_id)
        elif args.command == "exclude-memory":
            result = client.exclude_memory(args.session_id)
        else:
            result = client.close(args.session_id, args.request_id)
        if args.command != "send" or not args.demo or args.out:
            output(result, args.out)
        return 0
    except PrivacyError as exc:
        if exc.code == "bedrock_outcome_unknown":
            print(
                "응답을 받지 못했습니다. 다시 생성하면 추가 비용이 발생할 수 있습니다. "
                "show로 attempt를 확인한 뒤 원할 때만 --regenerate-after-attempt N을 사용하세요.",
                file=sys.stderr,
            )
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
