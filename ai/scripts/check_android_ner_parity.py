"""Compare the Android Kotlin detector against real, pinned Python FP32 output on a JVM.

From ai/, with Java 17+, kotlinc 2.1.21, Python model dependencies, and a directory
containing onnxruntime-1.23.2.jar (desktop), json-20250107.jar and kotlin-stdlib-2.1.21.jar:
    python -m scripts.check_android_ner_parity --ner-dir models/korean-pii-ner --jars /path/to/jars

Alternatively pass --compiler-jars with kotlin-compiler-embeddable and its dependencies.
All inputs are synthetic. This checks runtime parity, not masking accuracy or device speed.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from privmask.contacts import rule_mentions
from privmask.ner import MAPPED, NERDetector

AI = Path(__file__).resolve().parents[1]
ANDROID = AI.parent / "app/modules/local-identity/android/src/main"
CORPUS = AI / "evaluation/pipeline-selection/confirmation-diary-120-v1.json"
CORPUS_SHA = "f9b4e71e9deaf99c4093349372cca3b2dc9cd8b32ecf91aeb02d9306127c147c"
EXAMPLES = {
    "name-ending": "내 이름은 김민아.",
    "emoji": "😀 오늘 삼성전자에서 김민수를 만났다.",
    "neutral": "오늘은 하늘이 맑았다.",
    "window": "오늘 " * 530 + "삼성전자에서 김민수를 만났다.",
    "mixed": "A\t金민수, [MASK] 🧑🏽‍💻 e\u0301 AB",
    "contacts": "✨ 김민수 02.1234.5678 / email@example.com 에서 일했다.",
    "unknown": "😀 김\u200b민수\u0378와  東京",
    "newline": "강민지는 산책했다.\n오늘 김윤아 씨가 왔다.",
    "reserved": "안녕[MASK]하세요. 김는 [CLS]Park [SEP] Lee [PAD]",
}


def fixture(model_dir, directory):
    registry = json.loads((ANDROID / "assets/ner-assets.json").read_bytes())
    for name, entry in registry["files"].items():
        source = model_dir / Path(entry["source"]).name
        with source.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != entry["sha256"]:
                raise ValueError(f"Unexpected model asset: {source.name}")
        shutil.copyfile(source, directory / name)
    raw = CORPUS.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(raw).hexdigest() != CORPUS_SHA:
        raise ValueError("Unexpected diary corpus")
    examples = {case["id"]: case["text"] for case in json.loads(raw)}
    examples.update(EXAMPLES)
    detector = NERDetector(model_dir)
    output = []
    for ident, text in examples.items():
        chars = list(text)
        for _, start, end, _ in rule_mentions(text, extended=True):
            chars[start:end] = " " * (end - start)
        view = "".join(chars)
        encoded = detector.tokenizer.encode(view, add_special_tokens=False)
        tokens = [[i, a, b] for i, (a, b) in zip(encoded.ids, encoded.offsets)]
        spans = [
            [MAPPED[label], a, b, view[a:b]]
            for label, a, b in detector.raw_spans(view, window=True)
            if label in MAPPED
        ]
        output.append({"id": ident, "text": view, "tokens": tokens, "spans": spans})
    path = directory / "expected.json"
    path.write_text(json.dumps(output, ensure_ascii=False), encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ner-dir", type=Path, required=True)
    parser.add_argument("--jars", type=Path, required=True)
    parser.add_argument("--java", default="java")
    parser.add_argument("--compiler-jars", type=Path)
    args = parser.parse_args()
    runtime = sorted(str(p.resolve()) for p in args.jars.glob("*.jar"))
    classpath = os.pathsep.join(runtime)
    compiler = ["kotlinc"]
    if args.compiler_jars:
        jars = sorted(str(p.resolve()) for p in args.compiler_jars.glob("*.jar"))
        compiler = [
            args.java,
            "-cp",
            os.pathsep.join(jars + runtime),
            "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
        ]
    src = ANDROID / "java/expo/modules/localidentity"
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        reference = fixture(args.ner_dir, directory)
        jar = directory / "comparison.jar"
        subprocess.run(
            [
                *compiler,
                "-no-stdlib",
                "-no-reflect",
                "-jvm-target",
                "17",
                "-cp",
                classpath,
                "-d",
                jar,
                src / "NerTokenizer.kt",
                src / "NerRuntime.kt",
                AI / "scripts/ner_parity/Compare.kt",
            ],
            check=True,
        )
        subprocess.run(
            [
                args.java,
                "-cp",
                os.pathsep.join([str(jar), *runtime]),
                "expo.modules.localidentity.CompareKt",
                directory,
                reference,
            ],
            check=True,
        )


if __name__ == "__main__":
    main()
