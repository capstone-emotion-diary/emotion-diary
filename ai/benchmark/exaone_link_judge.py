"""Benchmark LG's EXAONE 4.0 1.2B with its official non-reasoning template."""

import hashlib
import json

from privmask.link_wire import decode, encode
from privmask.linking import LocalLinkJudge
from privmask.protocol import PrivacyError, fingerprint
from privmask.transport import chat, check_url, post_json

MODEL_SHA = "7b5e753540183ae4d56e6febd9b48cdd944de53386e6faa8f51c8f98cb2b47df"
GGUF_REVISION = "162446400ea4596377a3ce1d3ddffa32971af0a6"
TOKENIZER_REVISION = "3abf2810673c7c0778df64a73c2d52eab32d91c4"
TEMPLATE_SHA = "c670534b79f38b8ef6e692391cec6e7743793b1528d43e87da93a1e5692b9f64"
TOKENIZER_SHA = "523b110391fc95d5c90ee3eaa05d65d21da1ef25b5766254307aceda9eb24a5b"


def server_template_args(model_path, output_dir):
    template = model_path.with_name("chat_template.jinja")
    official = template.read_bytes()
    if hashlib.sha256(official).hexdigest() != TEMPLATE_SHA:
        raise ValueError(
            "Expected LG's pinned EXAONE 4.0 chat template beside the GGUF"
        )
    # b11879's Jinja interpreter discards the preceding output of an iteration
    # on continue, including the system instructions. Guard the remaining body
    # of this iteration instead. All output expressions and role tokens stay intact.
    source = official.decode("utf-8").replace("            {%- continue %}\n", "")
    source = source.replace(
        "    {%- if role == 'assistant' %}",
        "    {%- if not (i == 0 and role == 'system') %}\n    {%- if role == 'assistant' %}",
    ).replace("\n{% endfor %}", "\n    {%- endif %}\n{% endfor %}")
    compatible = output_dir / "exaone-b11879.jinja"
    compatible.write_bytes(source.encode("utf-8"))
    return [
        "--chat-template-file",
        str(compatible),
        "--override-kv",
        "tokenizer.ggml.add_bos_token=bool:false",
    ]


def verify_server_template(base_url):
    url = check_url(base_url, local_only=True).removesuffix("/v1")
    system = "규칙: 후보만 선택하세요."
    user = "동네 공방에서 강보하 씨를 봤다."
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    expected = (
        f"[|system|]\n{system}[|endofturn|]\n[|user|]\n{user}[|endofturn|]\n"
        "[|assistant|]\n<think>\n\n</think>\n\n"
    )
    # LG's pinned Jinja, followed by its tokenizer with add_special_tokens=False.
    official_ids = [
        357,
        560,
        66180,
        387,
        5224,
        1043,
        3329,
        1130,
        5847,
        375,
        361,
        560,
        360,
        560,
        30812,
        19373,
        41728,
        1588,
        1280,
        1130,
        2610,
        4605,
        2474,
        643,
        375,
        361,
        560,
        359,
        560,
        356,
        560,
        560,
        355,
        560,
        560,
    ]
    rendered = post_json(
        url + "/apply-template",
        {"messages": messages, "chat_template_kwargs": {"enable_thinking": False}},
        local_only=True,
    )["prompt"]
    if rendered != expected:
        raise ValueError(
            "EXAONE server prompt differs from LG's non-reasoning template"
        )
    ids = post_json(
        url + "/tokenize",
        {"content": rendered, "add_special": True, "parse_special": True},
        local_only=True,
    )["tokens"]
    if ids != official_ids:
        raise ValueError("EXAONE server token IDs differ from LG's tokenizer")
    return {
        "publisher": "LGAI-EXAONE",
        "gguf_revision": GGUF_REVISION,
        "model_sha256": MODEL_SHA,
        "official_template_sha256": TEMPLATE_SHA,
        "official_tokenizer_sha256": TOKENIZER_SHA,
        "tokenizer_revision": TOKENIZER_REVISION,
        "probe_prompt_sha256": hashlib.sha256(rendered.encode()).hexdigest(),
        "probe_tokens_equal": len(ids),
        "automatic_bos": False,
        "eos_token_id": 361,
        "chat_template_kwargs": {"enable_thinking": False},
    }


class ExaoneLinkJudge(LocalLinkJudge):
    def __init__(
        self, base_url, model, *, model_revision, wire_format="input", max_tokens=768
    ):
        if model_revision != MODEL_SHA or wire_format != "input":
            raise ValueError("Expected the pinned EXAONE Q4_K_M and input format")
        super().__init__(
            base_url,
            model,
            model_revision=model_revision,
            wire_format=wire_format,
            max_tokens=max_tokens,
        )
        self.identity = fingerprint(
            [self.identity, "exaone-4-official-non-reasoning-v1", TEMPLATE_SHA]
        )

    def decide(self, bundle):
        system, prompt, grammar = encode(bundle, self.wire_format)
        system = system.replace(" /no_think", "")
        # JSON readers recover the original text while special role tokens stay out of the prompt.
        prompt = prompt.replace("[|", "\\u005b|")
        if len(prompt) > 10000:
            raise PrivacyError("link_prompt_budget_exceeded", stage="identity")
        raw = chat(
            self.base_url,
            self.model,
            [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            local_only=True,
            grammar=grammar,
            max_tokens=self.max_tokens,
        )
        try:
            result = json.loads(raw)
        except (TypeError, ValueError):
            raise PrivacyError("invalid_link_json", stage="identity") from None
        return decode(result, bundle, self.wire_format)
