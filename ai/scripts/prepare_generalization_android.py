"""Package locally exported research models for Android; never uploads weights or diaries."""

import argparse
import hashlib
import json
import shutil
from pathlib import Path


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--classifier-dir", type=Path, required=True)
    parser.add_argument("--cleaner-dir", type=Path, required=True)
    parser.add_argument("--base-gguf", type=Path, required=True)
    parser.add_argument("--adapter-gguf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    import onnx
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    if args.out.exists() and any(args.out.iterdir()):
        parser.error("Choose an empty output directory")
    args.out.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(2)
    model = AutoModelForSequenceClassification.from_pretrained(
        args.classifier_dir, local_files_only=True, attn_implementation="eager"
    ).eval()
    if model.config.model_type != "electra" or model.config.id2label != {
        0: "NO_GENERALIZATION",
        1: "GENERALIZE",
    }:
        parser.error("Expected v13 binary ELECTRA classifier")
    tokenizer = AutoTokenizer.from_pretrained(
        args.classifier_dir, local_files_only=True
    )

    class Export(torch.nn.Module):
        def __init__(self, classifier):
            super().__init__()
            self.classifier = classifier

        def forward(self, input_ids, attention_mask, token_type_ids):
            return self.classifier(
                input_ids=input_ids,
                attention_mask=attention_mask,
                token_type_ids=token_type_ids,
            ).logits

    names = ["input_ids", "attention_mask", "token_type_ids"]
    sample = tokenizer("오늘은 조용히 쉬었다.", return_tensors="pt")
    with torch.inference_mode():
        torch.onnx.export(
            Export(model).eval(),
            tuple(sample[name] for name in names),
            str(args.out / "classifier.onnx"),
            input_names=names,
            output_names=["logits"],
            dynamic_axes={
                **{name: {0: "batch", 1: "sequence"} for name in names},
                "logits": {0: "batch"},
            },
            opset_version=17,
            dynamo=False,
        )
    onnx.checker.check_model(str(args.out / "classifier.onnx"))
    model.eval()
    import numpy as np
    import onnxruntime as ort

    session = ort.InferenceSession(
        str(args.out / "classifier.onnx"), providers=["CPUExecutionProvider"]
    )
    probes = [
        "오늘은 조용히 쉬었다.",
        "[PERSON_001]과 커피를 마셨다.",
        "연락처는 [PHONE_001]이다.",
        "모임 회비로 내 월세를 낼 계획이다.",
        "모임 회비를 쓰려다가 그만두었다.",
        "A\t金민수, [MASK] 🧑🏽‍💻 e\u0301 AB",
        "오늘\n[PERSON_002]에게 3.14라고 말했다!",
    ]
    parity = []
    for text in probes:
        inputs = tokenizer(text, return_tensors="pt")
        with torch.inference_mode():
            score = float(model(**inputs).logits.softmax(-1)[0, 1])
        logits = session.run(None, {name: inputs[name].numpy() for name in names})[0]
        values = np.exp(logits - logits.max())
        actual = float((values / values.sum())[0, 1])
        if abs(actual - score) > 0.0001 or (actual >= 0.5) != (score >= 0.5):
            raise RuntimeError("ONNX parity check failed")
        parity.append(
            {"text": text, "ids": inputs["input_ids"][0].tolist(), "score": score}
        )
    (args.out / "device-parity.json").write_text(
        json.dumps({"cases": parity}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    files = {
        "classifier-tokenizer.json": args.classifier_dir / "tokenizer.json",
        "cleaner.gguf": args.base_gguf,
        "cleaner-adapter.gguf": args.adapter_gguf,
        "cleaner-instruction.txt": args.cleaner_dir / "instruction.txt",
    }
    for name, source in files.items():
        shutil.copyfile(source, args.out / name)
    hashes = {name: digest(args.out / name) for name in ["classifier.onnx", *files]}
    identity = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    manifest = {
        "identity": "generalization-v13-v22:" + identity,
        "threshold": 0.5,
        "max_length": 128,
        "files": hashes,
    }
    (args.out / "generalization-assets.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print("Prepared models and manifest in", args.out)


if __name__ == "__main__":
    main()
