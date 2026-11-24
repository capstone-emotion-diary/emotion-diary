"""로컬 전용 모드 CLI.

python -m local_only chat --session runtime/local_only/session.json
python -m local_only diary --session runtime/local_only/session.json
python -m local_only stats --session runtime/local_only/session.json
"""

import argparse
import json
import statistics
import sys
from dataclasses import replace

from privmask.protocol import PrivacyError

from .config import LocalOnlySettings
from .responder import LocalOnlyResponder
from .session import LocalConversation, LocalSession

DEFAULT_SESSION = "runtime/local_only/session.json"
DIARY_COMMANDS = {"/일기", "/diary"}
EXIT_COMMANDS = {"/끝", "/exit", "/quit"}


def build(args):
    settings = LocalOnlySettings.from_environment()
    overrides = {}
    if args.base_url:
        overrides["base_url"] = args.base_url
    if args.model:
        overrides["model_name"] = args.model
    settings = replace(settings, **overrides)
    session = LocalSession(args.session)
    return LocalConversation(LocalOnlyResponder(settings), session)


def seconds(metrics):
    return f"{metrics['total_ms'] / 1000:.1f}초"


def fail(error):
    # 오류에는 코드만 남긴다(원문·답변을 출력하지 않는다).
    print(json.dumps({"error": error.code}, ensure_ascii=False), file=sys.stderr)


def run_diary(conversation):
    try:
        text, metrics = conversation.diary()
    except PrivacyError as error:
        fail(error)
        return 1
    print("\n[일기]\n" + text)
    print(f"(일기 생성 {seconds(metrics)})", file=sys.stderr)
    return 0


def chat(conversation):
    print(
        "로컬 LLM과 대화합니다. 일기를 만들려면 /일기, 끝내려면 /끝을 입력하세요.",
        file=sys.stderr,
    )
    while True:
        try:
            text = input("나> ")
        except EOFError:
            return 0
        command = text.strip()
        if not command:
            continue
        if command in EXIT_COMMANDS:
            return 0
        if command in DIARY_COMMANDS:
            return run_diary(conversation)
        try:
            result, metrics = conversation.turn(text)
        except PrivacyError as error:
            fail(error)
            continue
        print("AI> " + result["reply"])
        print(f"({result['action']}, {seconds(metrics)})", file=sys.stderr)


def stats(session):
    """세션의 측정값 요약. 대화 내용은 출력하지 않는다."""
    totals = [turn["metrics"]["total_ms"] for turn in session.turns]
    rates = [
        call["predicted_per_second"]
        for turn in session.turns
        for call in turn["metrics"]["calls"]
        if "predicted_per_second" in call
    ]
    summary = {
        "model": session.data["model"],
        "turns": len(totals),
        "turn_ms_median": statistics.median(totals) if totals else None,
        "turn_ms_max": max(totals) if totals else None,
        "retries": sum(len(turn["metrics"]["calls"]) - 1 for turn in session.turns),
        "tokens_per_second_median": statistics.median(rates) if rates else None,
        "diary_ms": (session.data["diary"] or {}).get("metrics", {}).get("total_ms"),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(prog="python -m local_only")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("chat", "diary", "stats"):
        command = commands.add_parser(name)
        command.add_argument("--session", default=DEFAULT_SESSION)
        if name != "stats":
            command.add_argument("--base-url", help="loopback 모델 서버 주소만 허용")
            command.add_argument("--model", help="모델 서버에 보낼 모델 이름")
    args = parser.parse_args(argv)
    try:
        if args.command == "stats":
            return stats(LocalSession(args.session))
        conversation = build(args)
    except PrivacyError as error:
        fail(error)
        return 2
    if args.command == "chat":
        return chat(conversation)
    return run_diary(conversation)


if __name__ == "__main__":
    sys.exit(main())
