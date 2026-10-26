"""서버에서 선택적으로 실행하는 E5 인코더. 로컬 LLM 탐지에는 필요 없다."""

import hashlib
import json
from pathlib import Path

from privmask.protocol import PrivacyError, fingerprint


class E5Embedder:
    kind = "model"

    def __init__(self, directory):
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError:
            raise PrivacyError(
                "semantic_dependencies_missing", stage="retrieval"
            ) from None
        directory = Path(directory)
        try:
            manifest = json.loads(
                (directory / "manifest.json").read_text(encoding="utf-8")
            )
            for filename, digest in manifest["files_sha256"].items():
                path = (directory / filename).resolve()
                if not path.is_relative_to(directory.resolve()):
                    raise PrivacyError("invalid_embedding_manifest", stage="retrieval")
                with path.open("rb") as file:
                    actual = (
                        hashlib.file_digest(file, "sha256").hexdigest()
                        if hasattr(hashlib, "file_digest")
                        else hashlib.sha256(file.read()).hexdigest()
                    )
                if actual != digest:
                    raise PrivacyError("embedding_checksum_mismatch", stage="retrieval")
            self.np = np
            self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
            self.tokenizer.enable_truncation(max_length=512)
            self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            self.session = ort.InferenceSession(
                str(directory / "model_qint8_avx512_vnni.onnx"),
                sess_options=options,
                providers=["CPUExecutionProvider"],
            )
            self.input_names = {value.name for value in self.session.get_inputs()}
            self.identity = "e5-onnx:" + fingerprint(
                {"manifest": manifest, "implementation": "mean-mask-l2-v1"}
            )
        except (OSError, ValueError, KeyError):
            raise PrivacyError("invalid_embedding_files", stage="retrieval") from None

    def _embed(self, text, prefix):
        encoded = self.tokenizer.encode(prefix + text)
        if len(encoded.ids) >= 512:
            # 긴 기록을 조용히 잘라 저장하지 않는다. 이번 시연은 짧은 문장으로 제한한다.
            raise PrivacyError("embedding_input_too_long", stage="retrieval")
        np = self.np
        inputs = {
            "input_ids": np.array([encoded.ids], dtype=np.int64),
            "attention_mask": np.array([encoded.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([encoded.type_ids], dtype=np.int64),
        }
        hidden = self.session.run(
            None, {k: v for k, v in inputs.items() if k in self.input_names}
        )[0]
        mask = inputs["attention_mask"][..., None]
        pooled = (hidden * mask).sum(axis=1) / mask.sum(axis=1)
        vector = pooled[0]
        norm = np.linalg.norm(vector)
        if not np.isfinite(norm) or norm == 0:
            raise PrivacyError("invalid_embedding", stage="retrieval")
        return (vector / norm).tolist()

    def embed(self, text):
        return self._embed(text, "passage: ")

    def embed_query(self, text):
        return self._embed(text, "query: ")
