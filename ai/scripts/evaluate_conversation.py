"""합성 장기 대화를 실제 E5·Bedrock으로 실행한다. 오류 뒤 자동 재생성하지 않는다."""

import argparse
import json
import math
import os
import re
import time
import uuid
from pathlib import Path
from statistics import median
from unittest.mock import patch

from botocore.client import BaseClient
from fastapi.testclient import TestClient

from conversation.client import ConversationClient
from conversation.config import ConversationSettings
from conversation.prompts import DEFAULT_STYLE, STYLES
from main import create_app
from privmask.detection import Mention, rule_mentions
from privmask.local import LocalStore, MaskingEngine
from privmask.protocol import PrivacyError

AI = Path(__file__).parents[1]
SURFACES = "박지민|김서윤|두별대학교|두별대|지민|서윤"


class AssumedSpans:
    """탐지 완료만 가정하고 확인·치환·연락처 규칙은 실제 코드를 실행한다."""

    source = "evaluation_assumed_spans"

    def detect(self, text):
        mentions = [
            Mention(
                "",
                "ORGANIZATION" if m.group().startswith("두별") else "PERSON",
                m.group(),
                m.start(),
                m.end(),
                self.source,
            )
            for m in re.finditer(SURFACES, text)
        ]
        mentions.extend(
            Mention("", kind, text[start:end], start, end, source)
            for kind, start, end, source in rule_mentions(text)
        )
        return sorted(mentions, key=lambda m: m.start)


class APIClient(ConversationClient):
    def __init__(self, engine, http, token):
        super().__init__(engine, "http://testserver", token)
        self.http = http

    def request(self, method, path, body=None):
        response = self.http.request(
            method, path, json=body, headers={"Authorization": "Bearer " + self.token}
        )
        value = response.json()
        if response.status_code >= 400:
            raise PrivacyError(
                value.get("error", "unexpected_http_error"), stage="transport"
            )
        return value


QUESTION_MARKS = ("?", "？")


def style_metrics(rows):
    """대화 방식이 지켜졌는지 보는 관찰 지표. 답변을 고치거나 다시 생성하지 않는다."""
    completed = [row for row in rows if row["status"] == "ok"]
    asked = [row for row in completed if row["response"]["action"] == "ask_followup"]
    unrequested = [row for row in completed if not row.get("requests_question")]
    consecutive = sum(
        1
        for before, after in zip(completed, completed[1:])
        if before["scenario"] == after["scenario"]
        and before["response"]["action"] == "ask_followup"
        and after["response"]["action"] == "ask_followup"
    )
    return {
        "ask_followup_turns": len(asked),
        "ask_followup_ratio": round(len(asked) / len(completed), 3)
        if completed
        else None,
        # 사용자가 질문을 청하지 않은 턴에서 AI가 먼저 물은 수. comforting은 0이어야 한다.
        "unrequested_ask_followup": sum(
            1 for row in unrequested if row["response"]["action"] == "ask_followup"
        ),
        "unrequested_question_mark_endings": sum(
            1
            for row in unrequested
            if row["response"]["masked_reply"].rstrip().endswith(QUESTION_MARKS)
        ),
        # listening은 두 턴 연속 질문하지 않는다.
        "consecutive_ask_followup": consecutive,
    }


def summarize(report):
    completed = [row for row in report["rows"] if row["status"] == "ok"]
    times = sorted(row["seconds"] for row in completed)
    calls = report["aws_calls"]
    checks = [ok for row in completed for ok in row["checks"].values()]
    return {
        "completed_turns": len(completed),
        "attempted_turns": len(report["rows"]),
        "aws_calls": len(calls),
        "extra_calls": sum(
            max(0, row.get("aws_calls", 0) - 1) for row in report["rows"]
        ),
        "turn_seconds_p50": median(times) if times else None,
        "turn_seconds_p95": times[math.ceil(len(times) * 0.95) - 1] if times else None,
        "input_tokens": sum(
            (c.get("usage") or {}).get("inputTokens", 0) for c in calls
        ),
        "output_tokens": sum(
            (c.get("usage") or {}).get("outputTokens", 0) for c in calls
        ),
        "passed_observable_checks": sum(checks),
        "total_observable_checks": len(checks),
        "style": report.get("style", DEFAULT_STYLE),
        "style_metrics": style_metrics(report["rows"]),
    }


def check_turn(response, checks):
    reply = response["masked_reply"]
    result = {}
    if "action" in checks:
        result["action"] = response["action"] == checks["action"]
    if "max_chars" in checks:
        result["max_chars"] = len(reply) <= checks["max_chars"]
    if "forbidden" in checks:
        result["forbidden_absent"] = all(t not in reply for t in checks["forbidden"])
    if "expected_terms" in checks:
        result["expected_term_present"] = any(
            t in reply for t in checks["expected_terms"]
        )
    return result


def run(args, directory):
    directory.mkdir(parents=True, exist_ok=False)
    release = (
        {} if args.model else json.loads(args.release.read_text(encoding="utf-8-sig"))
    )
    style = args.style
    # 방식별 관리형 프롬프트는 sync_bedrock_prompt.py --style로 만든 릴리스 파일을 쓴다.
    if release and release.get("style", DEFAULT_STYLE) != style:
        raise ValueError("release_style_mismatch")
    style_arns = (
        {f"bedrock_prompt_arn_{style}": release["promptVersionArn"]}
        if release and style != DEFAULT_STYLE
        else {}
    )
    settings = ConversationSettings(
        **style_arns,
        server_token=uuid.uuid4().hex + uuid.uuid4().hex,
        scope="eval_" + uuid.uuid4().hex,
        database=str(directory / "server.sqlite3"),
        provider="bedrock",
        bedrock_region=args.region,
        bedrock_prompt_arn=release.get("promptVersionArn", ""),
        bedrock_policy_digest=release.get("policyDigest", ""),
        model_name=args.model or "",
        bedrock_prompt_memory_context=True,
        bedrock_output_mode="json_schema",
        memory_enabled=True,
        memory_e5_directory=str(args.e5_dir),
        memory_e5_file=args.e5_file,
        timeout_seconds=120,
        context_compaction_enabled=not args.full_history,
    )
    plans = json.loads(args.scenario_file.read_text(encoding="utf-8"))
    report = {
        "method": "actual Bedrock/E5; assumed name spans; actual masking/confirmation; TestClient",
        "prompt_version": release.get("promptVersion"),
        "model_identifier": settings.model_identifier,
        "limits": {
            key: getattr(settings, key)
            for key in (
                "max_message_chars",
                "max_reply_chars",
                "max_prompt_chars",
                "max_output_tokens",
            )
        },
        "full_history": args.full_history,
        "style": style,
        "rows": [],
        "aws_calls": [],
        "status": "running",
    }
    output = directory / "report.json"

    def save():
        output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    store = LocalStore(directory / "local.sqlite3")
    entities = {
        "club": store.register(
            settings.scope, "PERSON", "박지민", label="동아리 친구", aliases=["지민"]
        ),
        "lab": store.register(
            settings.scope, "PERSON", "박지민", label="연구실 동료", aliases=["지민"]
        ),
        "seoyun": store.register(settings.scope, "PERSON", "김서윤", aliases=["서윤"]),
        "university": store.register(
            settings.scope, "ORGANIZATION", "두별대학교", aliases=["두별대"]
        ),
    }
    current = {"case": "initializing"}
    original = BaseClient._make_api_call

    def observe(client, operation, params):
        if (
            client.meta.service_model.service_name != "bedrock-runtime"
            or operation != "Converse"
        ):
            return original(client, operation, params)
        encoded = json.dumps(params, ensure_ascii=False)
        if any(
            term in encoded
            for term in (
                "박지민",
                "김서윤",
                "두별대",
                "010-0000-1234",
                "club.test@example.invalid",
            )
        ):
            raise RuntimeError("unmasked_synthetic_term")
        call = {"case": current["case"], "status": "started", "request": params}
        report["aws_calls"].append(call)
        save()
        started = time.monotonic()
        try:
            result = original(client, operation, params)
        except Exception as exc:
            call.update(status="error", error_type=type(exc).__name__)
            save()
            raise
        call.update(
            status="ok",
            seconds=round(time.monotonic() - started, 3),
            usage=result.get("usage"),
            output=result.get("output"),
        )
        save()
        return result

    try:
        with (
            patch.object(BaseClient, "_make_api_call", observe),
            TestClient(create_app(conversation_settings=settings)) as http,
        ):
            caller = APIClient(
                MaskingEngine(store, settings.scope), http, settings.server_token
            )
            for scenario, specs in plans.items():
                sid = caller.create(
                    "create_" + uuid.uuid4().hex,
                    None if style == DEFAULT_STYLE else style,
                )["session_id"]
                last_action = None
                if args.stretch_turns and scenario == "current_b":
                    additions = [
                        {
                            "label": f"stretch_{i}",
                            "text": (
                                f"산책 기록 {i + 1}번째야. "
                                + "길을 천천히 걸으며 바람 소리와 발소리를 들었어. 특별한 사건이나 만남은 없었고 오늘 정리한 약속 상태는 바꾸지 않았어. 추가 질문 없이 짧게 들어줘. "
                                * 24
                            )[:1700],
                            "jimin": [],
                            "expect": "장기 문맥 처리와 기존 정정 보존",
                        }
                        for i in range(args.stretch_turns)
                    ]
                    if additions:
                        additions[-1] = {
                            "label": "stretch_final_recall",
                            "text": "산책 전에 정리했던 답장 지연 시간과 취소된 약속, 연구실 케이블 수량을 기억나는 근거로 확인해줘. 모르면 추측하지 마.",
                            "jimin": [],
                            "expect": "2시간·일요일후보취소·케이블4개",
                        }
                    specs = [*specs[:-1], *additions, specs[-1]]
                for index, spec in enumerate(specs, 1):
                    current["case"] = spec["label"]
                    rid = "turn_" + uuid.uuid4().hex
                    text = (
                        spec.get("after_question", spec["text"])
                        if last_action == "ask_followup"
                        else spec["text"]
                    )
                    prepared = caller.engine.prepare(
                        rid, text, AssumedSpans(), mode="unique_alias"
                    )
                    same_name = [
                        m
                        for m in prepared["mentions"]
                        if m["surface"] in {"박지민", "지민"}
                    ]
                    assigned = {
                        m["mention_id"]: key
                        for m, key in zip(same_name, spec.get("jimin", []), strict=True)
                    }
                    decisions = [
                        {
                            "mention_id": p["mention_id"],
                            "action": "select_existing",
                            "entity_id": entities[assigned[p["mention_id"]]][
                                "entity_id"
                            ],
                        }
                        for p in prepared["pending"]
                    ]
                    confirmation = (
                        {
                            "request_id": rid,
                            "local_fingerprint": prepared["local_fingerprint"],
                            "decisions": decisions,
                        }
                        if decisions
                        else None
                    )
                    payload = caller.engine.finalize(rid, confirmation)
                    row = {
                        "scenario": scenario,
                        "turn": index,
                        "case": spec["label"],
                        "expect": spec["expect"],
                        "requests_question": spec.get("requests_question", False),
                        "masked_user": payload["masked_text"],
                        "status": "started",
                    }
                    report["rows"].append(row)
                    save()
                    started = time.monotonic()
                    first_call = len(report["aws_calls"])
                    try:
                        response = caller.send(
                            sid, rid, use_memory=spec["label"] != "b13_no_memory"
                        )
                    except PrivacyError as exc:
                        row.update(
                            status="error",
                            error=exc.code,
                            seconds=round(time.monotonic() - started, 3),
                            aws_calls=len(report["aws_calls"]) - first_call,
                        )
                        report["status"] = "stopped_without_regeneration"
                        save()
                        raise
                    row.update(
                        status="ok",
                        response=response,
                        seconds=round(time.monotonic() - started, 3),
                        aws_calls=len(report["aws_calls"]) - first_call,
                        input_chars=len(payload["masked_text"]),
                        reply_chars=len(response["masked_reply"]),
                        checks=check_turn(response, spec.get("checks", {})),
                    )
                    last_action = response["action"]
                    save()
                    print(
                        json.dumps(
                            {
                                "case": spec["label"],
                                "turn": index,
                                "memory": response.get("memory", {}).get("status"),
                                "reply": response["masked_reply"],
                            },
                            ensure_ascii=False,
                        ),
                        flush=True,
                    )
                caller.close(sid)
            report["status"] = "completed_needs_semantic_review"
            save()
    finally:
        store.close()
        report["summary"] = summarize(report)
        save()
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--scenario-file",
        type=Path,
        default=AI / "evaluation/conversation-scenarios.json",
    )
    model = parser.add_mutually_exclusive_group()
    model.add_argument("--model", help="Direct Bedrock model or inference profile ID")
    model.add_argument(
        "--release", type=Path, default=AI / "runtime/bedrock/prompt-release-dev.json"
    )
    parser.add_argument(
        "--e5-dir", type=Path, default=AI / "models/multilingual-e5-small"
    )
    parser.add_argument("--profile", default="capstone")
    parser.add_argument("--e5-file", default="model_qint8_avx512_vnni.onnx")
    parser.add_argument("--region", default="ap-southeast-2")
    parser.add_argument("--repeat", type=int, choices=range(1, 6), default=1)
    parser.add_argument("--full-history", action="store_true")
    parser.add_argument(
        "--style",
        choices=STYLES,
        default=DEFAULT_STYLE,
        help="대화 방식. 관리형 프롬프트면 --release도 같은 방식의 릴리스 파일이어야 한다.",
    )
    parser.add_argument("--stretch-turns", type=int, choices=range(0, 61), default=0)
    args = parser.parse_args()
    if any(
        os.environ.get(key)
        for key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")
    ):
        raise ValueError(
            "프로필보다 우선하는 AWS 키 환경변수가 없는 터미널에서 실행하세요"
        )
    os.environ["AWS_PROFILE"] = args.profile
    os.environ["AWS_DEFAULT_REGION"] = args.region
    if args.output.exists():
        raise ValueError("기존 평가 결과를 덮어쓰지 않는다")
    for number in range(args.repeat):
        print(run(args, args.output / f"run-{number + 1}"), flush=True)


if __name__ == "__main__":
    main()
