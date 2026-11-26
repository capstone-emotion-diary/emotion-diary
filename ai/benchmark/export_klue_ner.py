"""Export the pinned Bespin KLUE NER weights to CPU ONNX for masking benchmarks.

Use an isolated environment with torch==2.6.0 (CPU), transformers==4.48.3,
safetensors==0.5.3, onnx==1.17.0, and onnxruntime==1.23.2.
The directory must contain the original files listed in SOURCE_BLOBS.
"""

import argparse
import gc
import hashlib
import json
from pathlib import Path

from benchmark.combined_frontend import KLUE_REPOSITORY, KLUE_REVISION, KLUE_WEIGHTS

SOURCE_BLOBS = {
    "config.json": "4a3c1737eb362350591b84e49c14be2532c2e219",
    "tokenizer.json": "ee4310f11ce412a8cf61ce9523fccfd691e563bc",
    "tokenizer_config.json": "d64cc32068d28414a3554b08dab85aa4ca8db829",
    "special_tokens_map.json": "e5cc7333cad21d1cec0eaded41e64d7eccf8230d",
    "vocab.txt": "ab97798345dd4631504c73dcde5b879d3d564bac",
}
PROBES = (
    "운동장 너머로 둥근 공이 굴러갔다.",
    "민정 씨가 별빛연구원에 출장 갔어요. team@example.org로 답장했다.",
    "🌿 새잎공방에 들어서자 이태온과 서다빈이 먼저 손을 흔들었다.",
)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def attach_original_weights(path, weights):
    """Point ONNX initializers at the verified safetensors byte ranges without copying 440 MB."""
    import onnx

    with weights.open("rb") as stream:
        header_size = int.from_bytes(stream.read(8), "little")
        inventory = json.loads(stream.read(header_size))
    graph = onnx.load(path, load_external_data=False)
    for value in list(graph.graph.input)[2:]:
        original_key = value.name.removeprefix("model.")
        if original_key not in inventory:
            raise ValueError(
                f"exported weight is missing from the upstream file: {value.name}"
            )
        tensor = inventory[original_key]
        if tensor["dtype"] != "F32":
            raise ValueError(f"unexpected weight type {tensor['dtype']}")
        lo, hi = tensor["data_offsets"]
        weight = graph.graph.initializer.add(
            name=value.name, data_type=onnx.TensorProto.FLOAT
        )
        weight.dims.extend(tensor["shape"])
        weight.data_location = onnx.TensorProto.EXTERNAL
        for key, val in (
            ("location", weights.name),
            ("offset", str(8 + header_size + lo)),
            ("length", str(hi - lo)),
        ):
            weight.external_data.add(key=key, value=val)
        graph.graph.input.remove(value)
    onnx.save(graph, path)


def export(directory):
    import numpy as np
    import onnx
    import onnxruntime as ort
    import torch
    import transformers
    from tokenizers import Tokenizer
    from transformers import AutoModelForTokenClassification

    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    for name, digest in SOURCE_BLOBS.items():
        raw = (directory / name).read_bytes()
        header = f"blob {len(raw)}\0".encode("ascii")
        if hashlib.sha1(header + raw).hexdigest() != digest:
            raise ValueError(f"upstream file changed: {name}")
    if sha256(directory / "model.safetensors") != KLUE_WEIGHTS:
        raise ValueError("upstream weights changed")
    tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
    model = AutoModelForTokenClassification.from_pretrained(
        directory,
        local_files_only=True,
        use_safetensors=True,
        attn_implementation="eager",
    ).eval()

    class TokenLogits(torch.nn.Module):
        def __init__(self, classifier):
            super().__init__()
            self.model = classifier

        def forward(self, input_ids, attention_mask):
            return self.model(input_ids=input_ids, attention_mask=attention_mask).logits

    module = TokenLogits(model).eval()
    inputs = []
    for probe in PROBES:
        enc = tokenizer.encode(probe)
        inputs.append((torch.tensor([enc.ids]), torch.tensor([enc.attention_mask])))
    path = directory / "model.onnx"
    with torch.inference_mode():
        expected = [module(*sample).cpu().numpy() for sample in inputs]
        torch.onnx.export(
            module,
            inputs[0],
            str(path),
            input_names=["input_ids", "attention_mask"],
            output_names=["logits"],
            dynamic_axes={
                k: {0: "batch", 1: "tokens"}
                for k in ("input_ids", "attention_mask", "logits")
            },
            opset_version=17,
            dynamo=False,
            export_params=False,
            do_constant_folding=False,
            keep_initializers_as_inputs=True,
        )
        del module, model
        gc.collect()
        attach_original_weights(path, directory / "model.safetensors")
        onnx.checker.check_model(str(path))
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = opt.inter_op_num_threads = 1
        session = ort.InferenceSession(
            str(path), opt, providers=["CPUExecutionProvider"]
        )
        diffs = []
        for (ids, mask), ref in zip(inputs, expected):
            got = session.run(
                None, {"input_ids": ids.numpy(), "attention_mask": mask.numpy()}
            )[0]
            if not np.array_equal(got.argmax(-1), ref.argmax(-1)) or not np.allclose(
                got, ref, atol=2e-4, rtol=2e-4
            ):
                raise ValueError("ONNX logits differ from the original PyTorch model")
            diffs.append(float(np.max(np.abs(got - ref))))
    metadata = {
        "repository": KLUE_REPOSITORY,
        "revision": KLUE_REVISION,
        "source_weights_sha256": KLUE_WEIGHTS,
        "source_git_blobs": SOURCE_BLOBS,
        "files_sha256": {
            k: sha256(directory / k)
            for k in (
                "config.json",
                "tokenizer.json",
                "model.onnx",
                "model.safetensors",
            )
        },
        "export": {
            "torch": torch.__version__,
            "transformers": transformers.__version__,
            "onnx": onnx.__version__,
            "onnxruntime": ort.__version__,
            "opset": 17,
            "threads": 1,
            "precision": "FP32",
            "providers": session.get_providers(),
            "independent_probes": len(inputs),
            "maximum_logit_differences": diffs,
            "equal_argmax_on_all_probes": True,
        },
    }
    (directory / "manifest.json").write_bytes(
        (json.dumps(metadata, indent=2) + "\n").encode()
    )
    return metadata


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(export(parser.parse_args().directory), indent=2))
