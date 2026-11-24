"""Measure an authenticated masked conversation over loopback HTTP and real Bedrock."""

import argparse
import json
import os
import secrets
import socket
import threading
import time
from pathlib import Path
from unittest.mock import patch

import boto3
import httpx
import uvicorn
from evaluate_conversation import check_turn

from conversation.config import ConversationSettings
from conversation.history import NOTE_POLICY, prepare_history
from conversation.prompts import PROMPT_VERSION
from main import create_app
from privmask.protocol import POLICY_VERSION, SCHEMA_VERSION, TYPES, refs_for


def measure(client, path, body):
    first = None
    final_first = None
    resets = 0
    event = ""
    start = time.perf_counter()
    with client.stream("POST", path, json=body) as response:
        response.raise_for_status()
        for line in response.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                elapsed = round(1000 * (time.perf_counter() - start))
                data = json.loads(line[6:])
                if event == "delta" and data["text"]:
                    if first is None:
                        first = elapsed
                    if final_first is None:
                        final_first = elapsed
                elif event == "reset":
                    final_first = None
                    resets += 1
                elif event in {"done", "error"}:
                    if event == "done" and final_first is None:
                        final_first = elapsed
                    return {
                        "status": event,
                        "first_ms": first if first is not None else final_first,
                        "final_first_ms": final_first if event == "done" else None,
                        "total_ms": elapsed,
                        "resets": resets,
                        "data": data,
                    }
    raise RuntimeError("stream ended without a terminal event")


def run(args):
    if any(
        os.getenv(k)
        for k in (
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "AWS_SESSION_TOKEN",
            "AWS_BEARER_TOKEN_BEDROCK",
        )
    ):
        raise ValueError("Use the named profile without credential overrides")
    os.environ["AWS_PROFILE"] = args.profile
    os.environ["AWS_DEFAULT_REGION"] = args.region
    account = boto3.Session().client("sts").get_caller_identity()["Account"]
    if account != args.account:
        raise ValueError("AWS account does not match requested account")
    scenarios = {}
    for file in args.scenario:
        batch = json.loads(file.read_text(encoding="utf-8"))
        if scenarios.keys() & batch.keys():
            raise ValueError("Duplicate session name")
        scenarios.update(batch)
    args.output.mkdir(parents=True, exist_ok=False)
    settings = ConversationSettings(
        provider="bedrock",
        server_token=secrets.token_hex(24),
        database=str(args.output / "conversation.db"),
        bedrock_region=args.region,
        model_name=args.model,
        memory_enabled=True,
        memory_e5_directory=str(args.e5_dir.resolve()),
        memory_e5_file="model.onnx",
        memory_e5_device=args.e5_device,
        bedrock_output_mode="json_schema",
        timeout_seconds=120,
        max_prompt_chars=args.prompt_budget,
    )
    app = create_app(conversation_settings=settings)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    report = {
        "policy": PROMPT_VERSION,
        "account_suffix": account[-4:],
        "model": args.model,
        "e5_device": settings.memory_e5_device,
        "region": args.region,
        "prompt_budget": settings.max_prompt_chars,
        "rows": [],
    }
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        worker = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        worker.start()
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                timeout=150,
                trust_env=False,
                headers={"Authorization": "Bearer " + settings.server_token},
            ) as client:
                while not server.started:
                    if not worker.is_alive():
                        raise RuntimeError("Server startup failed")
                    time.sleep(0.02)
                for scenario, turns in scenarios.items():
                    create = client.post(
                        "/v1/conversations",
                        json={"request_id": scenario, "registry_id": "evaluation"},
                    )
                    create.raise_for_status()
                    path = "/v1/conversations/" + create.json()["session_id"]
                    revision = 0
                    for turn in turns:
                        # Fixed inputs in both versions, including after a follow-up.
                        text = turn["text"]
                        refs = refs_for(text)
                        body = {
                            "expected_revision": revision,
                            "use_memory": True,
                            "memory_entity_refs": refs,
                            "message": {
                                "schema_version": SCHEMA_VERSION,
                                "policy_version": POLICY_VERSION,
                                "request_id": turn["label"],
                                "masked_text": text,
                                "entity_refs": refs,
                                "active_types": list(TYPES),
                            },
                        }
                        # Read the number of retained turns at the actual model boundary.
                        # Serial sessions in this local benchmark have only one active turn.
                        retained = None
                        excerpt_indices = []

                        def observe_history(turns, *args, **kwargs):
                            nonlocal retained
                            messages, guidance = prepare_history(turns, *args, **kwargs)
                            retained = (len(messages) - 2) // 2
                            _, marker, notes = guidance.partition(NOTE_POLICY)
                            if marker:
                                excerpt_indices.extend(
                                    n["turn_index"] for n in json.loads(notes)
                                )
                            return messages, guidance

                        with patch(
                            "conversation.responder.prepare_history", observe_history
                        ):
                            row = measure(client, path + "/turns/stream", body)
                        row.update(
                            history_turns=revision,
                            retained_turns=retained,
                            excerpt_indices=excerpt_indices,
                        )
                        data = row.pop("data")
                        row.update(case=turn["label"], user=text, expect=turn["expect"])
                        if row["status"] == "done":
                            revision = data["revision"]
                            row.update(
                                reply=data["masked_reply"],
                                action=data["action"],
                                checks=check_turn(data, turn.get("checks", {})),
                            )
                        else:
                            row.update(
                                error=data["error"],
                                checks=dict.fromkeys(turn.get("checks", {}), False),
                            )
                        report["rows"].append(row)
                        (args.output / "report.json").write_text(
                            json.dumps(report, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                        if data.get("error") == "bedrock_outcome_unknown":
                            raise RuntimeError(
                                "Outcome unknown; stop without regeneration"
                            )
                    if args.generate_diary:
                        if revision != len(turns):
                            raise RuntimeError(
                                "Incomplete conversation for diary evaluation"
                            )
                        start = time.perf_counter()
                        diary = client.post(
                            path + "/diary-generate",
                            json={
                                "request_id": "diary_" + scenario,
                                "expected_revision": revision,
                            },
                        )
                        elapsed = round(1000 * (time.perf_counter() - start))
                        diary.raise_for_status()
                        report.setdefault("diaries", {})[scenario] = {
                            "text": diary.json()["masked_text"],
                            "total_ms": elapsed,
                        }
                        (args.output / "report.json").write_text(
                            json.dumps(report, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                    close = client.post(
                        path + "/close",
                        json={
                            "request_id": "close_" + scenario,
                            "expected_revision": revision,
                        },
                    )
                    close.raise_for_status()
        finally:
            server.should_exit = True
            worker.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", action="append", type=Path, required=True)
    parser.add_argument("--generate-diary", action="store_true")
    parser.add_argument("--e5-device", choices=("cpu", "directml"), default="cpu")
    parser.add_argument(
        "--prompt-budget", type=int, default=ConversationSettings.max_prompt_chars
    )
    for name in ("e5-dir", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("profile", "account", "region", "model"):
        parser.add_argument("--" + name, required=True)
    run(parser.parse_args())
