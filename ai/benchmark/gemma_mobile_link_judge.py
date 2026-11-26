"""Text-only Gemma 4 E2B masking judge using Google's tokenizer and non-thinking format."""

import hashlib
import json
from pathlib import Path

from tokenizers import Tokenizer

from privmask.link_wire import decode, encode
from privmask.linking import LocalLinkJudge
from privmask.protocol import PrivacyError, fingerprint
from privmask.transport import post_json

MODEL_SHA = "fa401b55b07ee70a54c6dae3903c783a6e65064312529ea57175cb5f8dec6634"
GGUF_REVISION = "675cff42a74c774d6cb76f76d8eacb49b48c9b93"
TOKENIZER_REV = "6befbaca7398925921802abd1f277b495b78b738"
TOKENIZER_SHA = "cc8d3a0ce36466ccc1278bf987df5f71db1719b9ca6b4118264f45cb627bfe0f"
TEMPLATE_SHA = "0a2c8073c878ab1da004bee933a998606537bbb62016310352c7285c3f01c5b5"
PROBE_IDS = [
    2,
    105,
    9731,
    107,
    240309,
    241812,
    236787,
    157539,
    237860,
    71207,
    152748,
    236761,
    106,
    107,
    105,
    2364,
    107,
    14937,
    1005,
    12375,
    238036,
    238789,
    14907,
    238348,
    7726,
    28529,
    237660,
    237239,
    106393,
    237482,
    114892,
    237131,
    236761,
    4337,
    2643,
    138609,
    236791,
    236770,
    4337,
    236791,
    236778,
    99471,
    106,
    107,
    105,
    4368,
    107,
]


def render(system, user_json):
    # Exact text-only two-role specialization of the pinned publisher template.
    # Escape less-than inside the user JSON so a literal <|turn> or <eos> in
    # a diary cannot become a model role or a stop token. JSON parses identically.
    user_json = user_json.replace("<", "\\u003c")
    return (
        f"<bos><|turn>system\n{system.strip()}<turn|>\n<|turn>user\n"
        f"{user_json.strip()}<turn|>\n<|turn>model\n"
    )


class GemmaMobileLinkJudge(LocalLinkJudge):
    def __init__(
        self,
        base_url,
        model,
        *,
        token_dir: Path,
        model_revision,
        wire_format,
        reference_ids=None,
    ):
        if model_revision != MODEL_SHA or wire_format != "input":
            raise ValueError("expected pinned Gemma 4 E2B QAT weights and input format")
        super().__init__(base_url, model, model_revision=MODEL_SHA, wire_format="input")
        tokenizer_file = token_dir / "tokenizer.json"
        if (
            hashlib.sha256(tokenizer_file.read_bytes()).hexdigest() != TOKENIZER_SHA
            or hashlib.sha256(
                (token_dir / "chat_template.jinja").read_bytes()
            ).hexdigest()
            != TEMPLATE_SHA
        ):
            raise ValueError("unexpected Google tokenizer or template")
        self.reference_ids = reference_ids
        self.tokenizer = (
            Tokenizer.from_file(str(tokenizer_file)) if reference_ids is None else None
        )
        self.identity = fingerprint(
            [self.identity, TOKENIZER_REV, TEMPLATE_SHA, "official-e2b-nothink"]
        )
        self.trace = []

    def native_ids(self, txt):
        return post_json(
            self.base_url.removesuffix("/v1") + "/tokenize",
            {"content": txt, "add_special": False, "parse_special": True},
            local_only=True,
        )["tokens"]

    def encode_ids(self, txt):
        if self.tokenizer is not None:
            return self.tokenizer.encode(txt, add_special_tokens=False).ids
        ids = self.native_ids(txt)
        if self.reference_ids[hashlib.sha256(txt.encode()).hexdigest()] != fingerprint(
            ids
        ):
            raise ValueError(
                "native token IDs deviate from the publisher on a measured input"
            )
        return ids

    def probe(self):
        txt = render(
            "규칙: 후보만 선택하세요.",
            '{"text":"동네 공방에서 강보하 씨를 봤다.","ids":["P1","P2"]}',
        )
        official = (
            self.tokenizer.encode(txt, add_special_tokens=False).ids
            if self.tokenizer is not None
            else PROBE_IDS
        )
        native = self.native_ids(txt)
        if official != PROBE_IDS or native != official:
            raise ValueError(
                "Gemma server/tokenizer does not match pinned two-role reference"
            )
        return {
            "official_ids": len(official),
            "bos_count": official.count(2),
            "sha": hashlib.sha256(txt.encode()).hexdigest(),
        }

    def decide(self, bundle):
        system, user, grammar = encode(bundle, self.wire_format)
        system = system.replace(" /no_think", "")
        text = render(system, user)
        ids = self.encode_ids(text)
        if len(user) > 10000 or len(ids) + self.max_tokens > 4096:
            raise PrivacyError("link_prompt_budget_exceeded", stage="identity")
        result = post_json(
            self.base_url.removesuffix("/v1") + "/completion",
            {
                "prompt": ids,
                "grammar": grammar,
                "n_predict": self.max_tokens,
                "temperature": 0,
                "cache_prompt": False,
                "stream": False,
            },
            local_only=True,
        )
        if result.get("stop_type") == "limit" or result.get("stopped_limit"):
            raise PrivacyError("model_output_truncated", stage="identity")
        try:
            decision = json.loads(result["content"])
        except (KeyError, ValueError, TypeError):
            raise PrivacyError("invalid_link_json", stage="identity") from None
        self.trace.append(
            {
                "input_tokens": len(ids),
                "output_tokens": result.get("tokens_predicted"),
                "timings": result.get("timings"),
                "prompt_sha256": hashlib.sha256(text.encode()).hexdigest(),
            }
        )
        return decode(decision, bundle, self.wire_format)
