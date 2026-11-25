"""파일 기반 CLI. 준비·복원 결과는 로컬 자료다."""

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

from .combined import STRATEGIES as COMBINED_STRATEGIES
from .detectors import build_detector
from .environment import runtime_info
from .link_options import add_link_options, context_resolver
from .local import LocalStore, MaskingEngine
from .protocol import PrivacyError, canonical_json
from .transport import check_url, post_json

LLM_STRATEGIES = ("joint", "per_type", "verified", "verified_all")


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise PrivacyError("input_file_invalid") from None


def output(value, path=None):
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.replace(target)
    else:
        print(text, end="")


def main(argv=None):
    parser = argparse.ArgumentParser(description="휴대폰 로컬 개인정보 마스킹 JSON CLI")
    parser.add_argument("--db", default="runtime/phone/local.sqlite3")
    parser.add_argument("--scope", default="demo")
    commands = parser.add_subparsers(dest="command", required=True)
    register = commands.add_parser("register", help="확인된 인물·기관·값 사전 등록")
    register.add_argument(
        "--type", required=True, choices=["PERSON", "ORGANIZATION", "PHONE", "EMAIL"]
    )
    register.add_argument("--canonical", required=True)
    register.add_argument("--label", default="")
    register.add_argument("--alias", action="append", default=[])
    register.add_argument("--out")
    entities = commands.add_parser("entities", help="로컬 대응표 확인; 서버 전송 금지")
    entities.add_argument("--out")
    prepare = commands.add_parser("prepare")
    prepare.add_argument(
        "--input", required=True, help="request_id와 text가 있는 로컬 JSON"
    )
    prepare.add_argument("--ner-dir", help="비교용 한국어 전용 로컬 탐지 모델")
    prepare.add_argument("--ner-int8", action="store_true")
    prepare.add_argument(
        "--pf-dir",
        help="비교용 OpenAI Privacy Filter 로컬 모델 폴더. 사람 이름만 탐지하며 "
        "기관(ORGANIZATION)은 탐지하지 않음",
    )
    prepare.add_argument(
        "--pf-contacts",
        action="store_true",
        help="정규식이 놓친 지원 형식 전화·이메일을 Privacy Filter로 보완(기본 꺼짐)",
    )
    prepare.add_argument(
        "--pf-threshold",
        type=float,
        default=0.0,
        help="구간 토큰의 최소 확률이 이 값보다 낮으면 버림(0~1, 기본 0)",
    )
    prepare.add_argument(
        "--combined",
        action="store_true",
        help="NER·Privacy Filter·정규식 결합 탐지기. 기본 전략은 privmask/combined.toml, "
        "--strategy로 변경. 전략에 필요한 모델 폴더를 --ner-dir·--pf-dir로 지정",
    )
    prepare.add_argument("--model-url", default="http://127.0.0.1:8081/v1")
    prepare.add_argument("--model", default="Qwen3-1.7B-Q8_0")
    prepare.add_argument("--mode", choices=["strict", "unique_alias"], default="strict")
    prepare.add_argument(
        "--strategy",
        choices=[*LLM_STRATEGIES, *COMBINED_STRATEGIES],
        help="LLM 탐지 전략(기본 verified) 또는 --combined의 결합 전략"
        "(기본은 combined.toml)",
    )
    prepare.add_argument("--out", required=True)
    add_link_options(prepare)
    prepare.add_argument(
        "--session-id", default="default", help="대화 세션 ID; 사용자 scope와 별개"
    )
    finalize = commands.add_parser("finalize")
    finalize.add_argument("--request-id", required=True)
    finalize.add_argument("--confirmation")
    finalize.add_argument("--out", required=True, help="마스킹된 서버 전송 JSON")
    review = commands.add_parser(
        "review", help="전송 전 후보 수정; 자동 탐지와 구분해 새 요청 생성"
    )
    review.add_argument("--source-request-id", required=True)
    review.add_argument("--request-id", required=True)
    review.add_argument("--candidates", required=True)
    review.add_argument("--out", required=True)
    send = commands.add_parser("send")
    send.add_argument("--request-id", required=True)
    send.add_argument("--server", default="http://127.0.0.1:8090")
    send.add_argument("--out", required=True)
    restore = commands.add_parser("restore")
    restore.add_argument("--request-id", required=True)
    restore.add_argument("--response", required=True)
    restore.add_argument("--out", required=True)
    roundtrip = commands.add_parser("roundtrip")
    roundtrip.add_argument("--request-id", required=True)
    roundtrip.add_argument("--out")
    args = parser.parse_args(argv)
    started = time.perf_counter()
    store = None
    try:
        store = LocalStore(args.db)
        engine = MaskingEngine(store, args.scope)
        if args.command == "register":
            result = store.register(
                args.scope, args.type, args.canonical, args.label, args.alias
            )
        elif args.command == "entities":
            result = store.list_entities(args.scope)
        elif args.command == "prepare":
            item = load_json(args.input)
            if not isinstance(item, dict) or set(item) != {"request_id", "text"}:
                raise PrivacyError("invalid_input_fields")
            if args.combined:
                if args.strategy is not None and args.strategy in LLM_STRATEGIES:
                    raise PrivacyError("invalid_combined_strategy")
                if args.pf_contacts or args.pf_threshold:
                    # 결합 탐지기의 PF 설정은 combined.toml을 따른다.
                    raise PrivacyError("privacy_filter_options_with_combined")
            else:
                if args.strategy is not None and args.strategy not in LLM_STRATEGIES:
                    raise PrivacyError("combined_strategy_requires_combined")
                if args.ner_dir and args.pf_dir:
                    raise PrivacyError("conflicting_detectors")
                if not args.pf_dir and (args.pf_contacts or args.pf_threshold):
                    raise PrivacyError("privacy_filter_options_without_pf_dir")
            if args.combined:
                detector = build_detector(
                    "combined",
                    ner_directory=args.ner_dir,
                    pf_directory=args.pf_dir,
                    quantized=args.ner_int8,
                    combination=args.strategy,
                )
            elif args.ner_dir:
                detector = build_detector(
                    "ner", directory=args.ner_dir, quantized=args.ner_int8
                )
            elif args.pf_dir:
                detector = build_detector(
                    "privacy_filter",
                    directory=args.pf_dir,
                    threshold=args.pf_threshold,
                    contacts=args.pf_contacts,
                )
            else:
                detector = build_detector(
                    "llm",
                    base_url=args.model_url,
                    model=args.model,
                    api_key=os.environ.get("PRIVMASK_DETECTOR_KEY"),
                    strategy=args.strategy or "verified",
                )
            resolver = context_resolver(args)
            result = engine.prepare(
                item["request_id"],
                item["text"],
                detector,
                args.mode,
                resolver=resolver,
                session_id=args.session_id,
            )
            result = {
                **result,
                "measurement": {
                    "elapsed_seconds": round(time.perf_counter() - started, 4),
                    **runtime_info(),
                    "model": getattr(detector, "model", None),
                },
            }
            if args.combined:
                result["measurement"]["combined"] = detector.metadata
            elif args.pf_dir:
                result["measurement"]["privacy_filter"] = detector.metadata
        elif args.command == "finalize":
            result = engine.finalize(
                args.request_id,
                load_json(args.confirmation) if args.confirmation else None,
            )
        elif args.command == "review":
            reviewed = load_json(args.candidates)
            if not isinstance(reviewed, dict) or set(reviewed) != {"candidates"}:
                raise PrivacyError("invalid_review_file", stage="detection")
            result = engine.review(
                args.source_request_id, args.request_id, reviewed["candidates"]
            )
        elif args.command == "send":
            token = os.environ.get("PRIVMASK_SERVER_TOKEN")
            if not token:
                raise PrivacyError("missing_server_token")
            # 임의 JSON 대신 DB에서 확정된 허용 필드의 전송 본문을 읽는다.
            result = post_json(
                check_url(args.server) + "/v1/memory",
                engine.payload(args.request_id),
                token,
            )
        elif args.command == "restore":
            result = engine.restore(args.request_id, load_json(args.response))
        else:
            result = {
                "request_id": args.request_id,
                "roundtrip_text": engine.roundtrip(args.request_id),
            }
        output(result, getattr(args, "out", None))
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
