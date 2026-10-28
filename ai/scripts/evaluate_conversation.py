"""합성 장기 대화를 실제 E5·Bedrock으로 실행한다. 오류 뒤 자동 재생성하지 않는다."""

import argparse
import json
import os
import re
import time
import uuid
from pathlib import Path
from unittest.mock import patch

from botocore.client import BaseClient
from fastapi.testclient import TestClient

from conversation.client import ConversationClient
from conversation.config import ConversationSettings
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


def run(args, directory):
    directory.mkdir(parents=True, exist_ok=False)
    release = json.loads(args.release.read_text(encoding="utf-8-sig"))
    settings = ConversationSettings(
        server_token=uuid.uuid4().hex + uuid.uuid4().hex,
        scope="eval_" + uuid.uuid4().hex,
        database=str(directory / "server.sqlite3"),
        provider="bedrock",
        bedrock_region=args.region,
        bedrock_prompt_arn=release["promptVersionArn"],
        bedrock_prompt_memory_context=True,
        bedrock_output_mode="json_schema",
        memory_enabled=True,
        memory_e5_directory=str(args.e5_dir),
        timeout_seconds=120,
        context_compaction_enabled=not args.full_history,
    )
    plans = json.loads(args.scenario_file.read_text(encoding="utf-8"))
    report = {
        "method": "actual Bedrock/E5; assumed name spans; actual masking/confirmation; TestClient",
        "prompt_version": release["promptVersion"],
        "full_history": args.full_history,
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
                sid = caller.create("create_" + uuid.uuid4().hex)["session_id"]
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
                    prepared = caller.engine.prepare(
                        rid, spec["text"], AssumedSpans(), mode="unique_alias"
                    )
                    same_name = [
                        m
                        for m in prepared["mentions"]
                        if m["surface"] in {"박지민", "지민"}
                    ]
                    assigned = {
                        m["mention_id"]: key
                        for m, key in zip(same_name, spec["jimin"], strict=True)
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
                        "masked_user": payload["masked_text"],
                        "status": "started",
                    }
                    report["rows"].append(row)
                    save()
                    started = time.monotonic()
                    try:
                        response = caller.send(
                            sid, rid, use_memory=spec["label"] != "b13_no_memory"
                        )
                    except PrivacyError as exc:
                        row.update(status="error", error=exc.code)
                        report["status"] = "stopped_without_regeneration"
                        save()
                        raise
                    row.update(
                        status="ok",
                        response=response,
                        seconds=round(time.monotonic() - started, 3),
                    )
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
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--scenario-file",
        type=Path,
        default=AI / "evaluation/conversation-scenarios.json",
    )
    parser.add_argument(
        "--release", type=Path, default=AI / "runtime/bedrock/prompt-release-dev.json"
    )
    parser.add_argument(
        "--e5-dir", type=Path, default=AI / "models/multilingual-e5-small"
    )
    parser.add_argument("--profile", default="capstone")
    parser.add_argument("--region", default="ap-southeast-2")
    parser.add_argument("--repeat", type=int, choices=range(1, 6), default=1)
    parser.add_argument("--full-history", action="store_true")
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
