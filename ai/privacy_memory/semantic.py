"""서버에서 선택적으로 실행하는 E5 인코더. 로컬 LLM 탐지에는 필요 없다."""

import hashlib
import json
from pathlib import Path

from privmask.protocol import PrivacyError, fingerprint


class E5Embedder:
    kind = "model"

    def __init__(
        self,
        directory,
        *,
        windowed=False,
        model_file="model_qint8_avx512_vnni.onnx",
        device="cpu",
    ):
        self.windowed = windowed
        try:
            import numpy as np
            import onnxruntime as ort
            from tokenizers import Tokenizer
        except ImportError:
            raise PrivacyError(
                "semantic_dependencies_missing", stage="retrieval"
            ) from None
        providers = {
            "cpu": "CPUExecutionProvider",
            "directml": "DmlExecutionProvider",
            "cuda": "CUDAExecutionProvider",
        }
        if device not in providers:
            raise PrivacyError("invalid_embedding_device", stage="retrieval")
        gpu = device != "cpu"
        provider = providers[device]
        if gpu and provider not in ort.get_available_providers():
            raise PrivacyError("embedding_gpu_unavailable", stage="retrieval")
        directory = Path(directory)
        try:
            manifest = json.loads(
                (directory / "manifest.json").read_text(encoding="utf-8")
            )
            if model_file not in manifest["files_sha256"]:
                raise PrivacyError("unverified_embedding_model", stage="retrieval")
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
            # 길이는 직접 검사한다. 토크나이저가 먼저 자르면 뒷부분 부정·조건을 잃는다.
            self.tokenizer.no_truncation()
            self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
            options = ort.SessionOptions()
            options.intra_op_num_threads = 2
            if device == "directml":
                options.enable_mem_pattern = False
                options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            try:
                if device == "cuda":
                    ort.preload_dlls(directory="")
                self.session = ort.InferenceSession(
                    str(directory / model_file),
                    sess_options=options,
                    providers=[provider],
                )
            except Exception as exc:
                if gpu:
                    raise PrivacyError(
                        "embedding_gpu_unavailable", stage="retrieval"
                    ) from exc
                raise
            if gpu:
                if self.session.get_providers()[0] != provider:
                    raise PrivacyError("embedding_gpu_unavailable", stage="retrieval")
                self.session.disable_fallback()
            self.input_names = {value.name for value in self.session.get_inputs()}
            contract = {
                "manifest": manifest,
                "implementation": "window-mean-mask-l2-v2"
                if windowed
                else "mean-mask-l2-v1",
            }
            if model_file != "model_qint8_avx512_vnni.onnx":
                contract["model_file"] = model_file
            if gpu:
                contract["execution_provider"] = provider
            self.identity = "e5-onnx:" + fingerprint(contract)
        except (OSError, ValueError, KeyError):
            raise PrivacyError("invalid_embedding_files", stage="retrieval") from None

    def _embed(self, text, prefix):
        encoded = self.tokenizer.encode(prefix + text)
        if len(encoded.ids) < 512 or (self.windowed and len(encoded.ids) == 512):
            return self._vector(encoded.ids, encoded.attention_mask, encoded.type_ids)
        if not self.windowed:
            raise PrivacyError("embedding_input_too_long", stage="retrieval")
        prefix_ids = self.tokenizer.encode(prefix, add_special_tokens=False).ids
        content = self.tokenizer.encode(text, add_special_tokens=False).ids
        start = self.tokenizer.token_to_id("<s>")
        end = self.tokenizer.token_to_id("</s>")
        if start is None or end is None:
            raise PrivacyError("invalid_embedding_files", stage="retrieval")
        budget = 512 - len(prefix_ids) - 2
        if len(content) > budget * 64:
            raise PrivacyError("embedding_input_too_long", stage="retrieval")
        # 모든 토큰 창을 임베딩한다. 이 분할은 검색 벡터 전용이며 원문 근거는 통째로 전달한다.
        vectors, weights = [], []
        for offset in range(0, len(content), budget):
            chunk = content[offset : offset + budget]
            ids = [start, *prefix_ids, *chunk, end]
            vectors.append(self._vector(ids, [1] * len(ids), [0] * len(ids)))
            weights.append(len(chunk))
        pooled = self.np.average(self.np.array(vectors), axis=0, weights=weights)
        norm = self.np.linalg.norm(pooled)
        if not self.np.isfinite(norm) or norm == 0:
            raise PrivacyError("invalid_embedding", stage="retrieval")
        return (pooled / norm).tolist()

    def _vector(self, ids, attention_mask, type_ids):
        np = self.np
        inputs = {
            "input_ids": np.array([ids], dtype=np.int64),
            "attention_mask": np.array([attention_mask], dtype=np.int64),
            "token_type_ids": np.array([type_ids], dtype=np.int64),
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
