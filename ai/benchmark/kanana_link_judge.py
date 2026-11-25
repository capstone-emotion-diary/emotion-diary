"""Benchmark Kakao Kanana with the same candidate bundle, grammar and evidence checks."""

import hashlib
import json

from privmask.link_wire import decode, encode
from privmask.linking import LocalLinkJudge
from privmask.protocol import PrivacyError, fingerprint
from privmask.transport import check_url, post_json

SOURCE = "kakaocorp/kanana-2-3b-instruct"
SOURCE_REVISION = "6a5d7889964c4c590299d16e309eabab1f73f8a9"
QUANTIZATION = "mradermacher/kanana-2-3b-instruct-GGUF"
QUANT_REVISION = "45a8a3e5925aa2c3615f6ed49fbc308132c9b587"
MODEL_SHA = "d76035e014a198801ccc1d6f83f59f64a7bf6969b23773d6311e1696a828d74c"
TEMPLATE_SHA = "b8ee6b31575eada17ebbe73d3f1ac65d3efde64f0a25ff922031dec7e1cae3e3"
TOKENIZER_SHA = "1c4be9ecf77c926456fb82d4cf07ff1218a91907f3408f44895d2b01e0f2b5ab"
OFFICIAL_ARGS = {"thinking_mode": "no_think"}


def server_template_args():
    # HF apply_chat_template(tokenize=True) tokenizes the rendered Jinja without
    # automatic BOS. The GGUF stores the standalone tokenizer's BOS default.
    return ["--override-kv", "tokenizer.ggml.add_bos_token=bool:false"]


def verify_server_template(base_url):
    """Fail before measuring if the loaded tokenizer or the model chat template differs."""
    url = check_url(base_url, local_only=True).removesuffix("/v1")
    system = "규칙: 후보만 선택하세요."
    user = '{"text":"동네 공방에서 강보하 씨를 봤다.","ids":["P1","P2"]}'
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    expected = (
        f"<|im_start|>system\n{system}<|im_end|>\n"
        f"<|im_start|>user\n{user}<|im_end|>\n"
        "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )
    # Produced by the pinned official tokenizer.json, with add_special_tokens=False.
    official_ids = [
        128009,
        10594,
        198,
        33811,
        25,
        25246,
        757,
        103498,
        13,
        128010,
        198,
        128009,
        3043,
        198,
        24857,
        2142,
        13809,
        51387,
        1576,
        52536,
        2613,
        859,
        367,
        79377,
        55093,
        13,
        7864,
        2189,
        87635,
        47,
        16,
        7864,
        47,
        17,
        4089,
        92,
        128010,
        198,
        128009,
        105309,
        198,
        128032,
        273,
        128033,
        273,
    ]
    rendered = post_json(
        url + "/apply-template",
        {"messages": messages, "chat_template_kwargs": OFFICIAL_ARGS},
        local_only=True,
    ).get("prompt")
    if rendered != expected:
        raise ValueError("Kanana server rendered a different non-thinking prompt")
    ids = post_json(
        url + "/tokenize",
        {"content": rendered, "add_special": True, "parse_special": True},
        local_only=True,
    ).get("tokens")
    if ids != official_ids:
        raise ValueError("Kanana server token IDs differ from Kakao's tokenizer")
    return {
        "source": SOURCE,
        "source_revision": SOURCE_REVISION,
        "quantization": QUANTIZATION,
        "quantization_revision": QUANT_REVISION,
        "weights_sha256": MODEL_SHA,
        "official_template_sha256": TEMPLATE_SHA,
        "official_tokenizer_sha256": TOKENIZER_SHA,
        "probe_prompt_sha256": hashlib.sha256(expected.encode()).hexdigest(),
        "probe_tokens_equal": len(ids),
        "eos_token_id": 128010,
        "automatic_bos": False,
        "rope": {
            "type": "yarn",
            "factor": 40,
            "original_context_length": 4096,
            "freq_base": 10000,
        },
        "chat_template_kwargs": OFFICIAL_ARGS,
    }


class KananaLinkJudge(LocalLinkJudge):
    def __init__(
        self, base_url, model, *, model_revision, wire_format="input", max_tokens=768
    ):
        if model_revision != MODEL_SHA:
            raise ValueError("Kanana benchmark expects the verified Q4_K_M conversion")
        super().__init__(
            base_url,
            model,
            model_revision=model_revision,
            wire_format=wire_format,
            max_tokens=max_tokens,
        )
        self.identity = fingerprint(
            [self.identity, "kanana-native-no-think-v1", TEMPLATE_SHA]
        )

    def decide(self, bundle):
        system, prompt, grammar = encode(bundle, self.wire_format)
        # Remove Qwen's control directive while preserving all semantic instructions.
        system = system.replace(" /no_think", "")
        result = post_json(
            self.base_url + "/chat/completions",
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0,
                "max_tokens": self.max_tokens,
                "stream": False,
                "chat_template_kwargs": OFFICIAL_ARGS,
                "grammar": grammar,
            },
            local_only=True,
        )
        try:
            choice = result["choices"][0]
            if choice.get("finish_reason") not in ("stop", None):
                raise PrivacyError("model_output_truncated")
            raw = choice["message"]["content"]
            if not isinstance(raw, str) or not raw.strip():
                raise PrivacyError("model_output_empty")
        except (KeyError, IndexError, TypeError):
            raise PrivacyError("invalid_model_response") from None
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            raise PrivacyError("invalid_link_json", stage="identity") from None
        return decode(parsed, bundle, self.wire_format)
