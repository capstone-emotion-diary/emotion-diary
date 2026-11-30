"""Git의 대화 지침을 Bedrock에 동기화하고 동일 내용의 버전은 재사용한다."""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from conversation.prompts import (
    DEFAULT_STYLE,
    MEMORY_POLICY,
    STYLES,
    managed_policy_digest,
    policy_for,
)

CONFIG_PATH = Path(__file__).resolve().parents[1] / "prompts/conversation.bedrock.json"
MANAGED_FIELDS = ("name", "defaultVariant", "variants")


def prompt_definition(name, configuration, style=DEFAULT_STYLE):
    """대화 방식과 모델 설정으로 버전 발행용 CHAT 템플릿을 만든다."""
    if style not in STYLES:
        raise ValueError("invalid_conversation_style")
    # 다른 방식의 지침으로 기존 guided 프롬프트를 덮어쓰지 않도록 이름을 나눈다.
    if style != DEFAULT_STYLE and not name.endswith("-" + style):
        raise ValueError("style_prompt_name_must_end_with_style")
    model_id = configuration["modelId"]
    max_tokens = configuration["maxTokens"]
    variant_name = configuration["variantName"]
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", name):
        raise ValueError("invalid_prompt_name")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", variant_name):
        raise ValueError("invalid_variant_name")
    if not isinstance(model_id, str) or not model_id:
        raise ValueError("invalid_model_id")
    if type(max_tokens) is not int or not 64 <= max_tokens <= 8192:
        raise ValueError("invalid_max_tokens")
    cache_policy = configuration.get("cachePolicyPrefix", False)
    if not isinstance(cache_policy, bool):
        raise ValueError("invalid_cache_policy_prefix")
    policy_blocks = [{"text": policy_for(style)}, {"text": MEMORY_POLICY}]
    if cache_policy:
        # Only shared instructions precede the checkpoint. All session data follows.
        policy_blocks.append({"cachePoint": {"type": "default"}})
    return {
        "name": name,
        "defaultVariant": variant_name,
        "variants": [
            {
                "name": variant_name,
                "modelId": model_id,
                "templateType": "CHAT",
                "inferenceConfiguration": {"text": {"maxTokens": max_tokens}},
                "templateConfiguration": {
                    "chat": {
                        # 실제 대화는 저장하지 않고 호출 시 messages로 전달한다.
                        "messages": [
                            {
                                "role": "user",
                                "content": [{"text": "{{first_user_message}}"}],
                            }
                        ],
                        "system": [
                            *policy_blocks,
                            {"text": "과거 기록 데이터:\n{{memory_context}}"},
                            {
                                "text": "허용 토큰: {{allowed_tokens}}\n"
                                "{{response_guidance}}"
                            },
                        ],
                        "inputVariables": [
                            {"name": "first_user_message"},
                            {"name": "allowed_tokens"},
                            {"name": "response_guidance"},
                            {"name": "memory_context"},
                        ],
                    }
                },
            }
        ],
    }


def same_definition(actual, expected):
    return all(actual.get(key) == expected[key] for key in MANAGED_FIELDS)


def definition_digest(definition):
    raw = json.dumps(definition, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def find_prompt(client, name):
    matches = [
        prompt
        for page in client.get_paginator("list_prompts").paginate()
        for prompt in page.get("promptSummaries", [])
        if prompt["name"] == name
    ]
    if len(matches) > 1:
        raise ValueError("ambiguous_prompt_name")
    return matches[0]["id"] if matches else None


def sync_prompt(client, definition, *, prompt_id=None, create=False, commit="local"):
    digest = definition_digest(definition)
    description = f"sha256:{digest} git:{commit}"
    if prompt_id is None:
        if not create:
            raise ValueError("prompt_id_required")
        prompt_id = find_prompt(client, definition["name"])
        if prompt_id is None:
            created = client.create_prompt(**definition, description=description)
            prompt_id = created["id"]

    current = client.get_prompt(promptIdentifier=prompt_id)
    if current["name"] != definition["name"]:
        raise ValueError("prompt_name_mismatch")
    if not same_definition(current, definition):
        # 이 스크립트가 관리하지 않는 기존 암호화 설정은 보존한다.
        update = dict(definition)
        if current.get("customerEncryptionKeyArn"):
            update["customerEncryptionKeyArn"] = current["customerEncryptionKeyArn"]
        client.update_prompt(
            promptIdentifier=prompt_id, description=description, **update
        )

    # 같은 내용의 과거 버전을 재사용해 재실행과 되돌리기의 중복 발행을 막는다.
    for page in client.get_paginator("list_prompts").paginate(
        promptIdentifier=prompt_id
    ):
        for summary in page.get("promptSummaries", []):
            version = summary.get("version", "")
            if not version.isdigit() or not summary.get("description", "").startswith(
                f"sha256:{digest} "
            ):
                continue
            existing = client.get_prompt(
                promptIdentifier=prompt_id, promptVersion=version
            )
            if same_definition(existing, definition):
                return existing, digest, False

    # 동시 실행이나 콘솔 편집으로 다른 내용이 발행되지 않도록 직전에 확인한다.
    current = client.get_prompt(promptIdentifier=prompt_id)
    if not same_definition(current, definition):
        raise ValueError("prompt_changed_during_sync")
    token = hashlib.sha256(f"{prompt_id}:{digest}".encode()).hexdigest()
    version = client.create_prompt_version(
        promptIdentifier=prompt_id, description=description, clientToken=token
    )
    if not same_definition(version, definition):
        raise ValueError("published_prompt_does_not_match_git")
    return version, digest, True


def main(argv=None):
    parser = argparse.ArgumentParser(description="Git 대화 지침을 Bedrock에 동기화")
    parser.add_argument("--name", required=True)
    parser.add_argument("--prompt-id")
    parser.add_argument("--create", action="store_true")
    parser.add_argument(
        "--style",
        choices=STYLES,
        default=DEFAULT_STYLE,
        help="대화 방식. guided가 아니면 --name이 -<style>로 끝나야 한다.",
    )
    parser.add_argument("--profile")
    parser.add_argument("--region", default="ap-southeast-2")
    parser.add_argument("--commit", default=os.environ.get("GITHUB_SHA", "local"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        if not re.fullmatch(r"(?:[a-fA-F0-9]{7,64}|local)", args.commit):
            raise ValueError("invalid_git_commit")
        definition = prompt_definition(
            args.name,
            json.loads(CONFIG_PATH.read_text(encoding="utf-8")),
            args.style,
        )
        result = {
            "name": args.name,
            "style": args.style,
            "region": args.region,
            "gitCommit": args.commit,
            "sha256": definition_digest(definition),
        }
        if args.dry_run:
            result["dryRun"] = True
        else:
            session = boto3.Session(profile_name=args.profile, region_name=args.region)
            client = session.client(
                "bedrock-agent",
                config=Config(
                    connect_timeout=10,
                    read_timeout=30,
                    retries={"mode": "standard", "total_max_attempts": 3},
                ),
            )
            try:
                version, digest, published = sync_prompt(
                    client,
                    definition,
                    prompt_id=args.prompt_id,
                    create=args.create,
                    commit=args.commit,
                )
            finally:
                client.close()
            result.update(
                promptId=version["id"],
                promptVersion=version["version"],
                promptVersionArn=version["arn"],
                policyDigest=managed_policy_digest(version["arn"], args.style),
                sha256=digest,
                published=published,
                supportsMemoryContext=True,
            )
        encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 0
    except ClientError as exc:
        print("Bedrock 동기화 실패: " + exc.response["Error"]["Code"], file=sys.stderr)
    except (BotoCoreError, OSError, ValueError, KeyError) as exc:
        print("Bedrock 동기화 실패: " + type(exc).__name__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
