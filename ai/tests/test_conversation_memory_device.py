import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from conversation.config import ConversationSettings
from conversation.memory import LazyConversationMemory
from conversation.store import ConversationStore
from privacy_memory.semantic import E5Embedder
from privmask.protocol import PrivacyError


class MemoryDeviceTest(unittest.TestCase):
    def test_server_device_selects_model_file(self):
        for device, filename in [
            ("directml", "model.onnx"),
            ("cuda", "model.onnx"),
            ("cpu", "model_qint8_avx512_vnni.onnx"),
        ]:
            with patch.dict(
                os.environ, {"CONVERSATION_MEMORY_E5_DEVICE": device}, clear=True
            ):
                settings = ConversationSettings.from_environment()
                self.assertFalse(settings.configuration_error)
                self.assertEqual(settings.memory_e5_device, device)
                self.assertEqual(settings.memory_e5_file, filename)

    def test_cuda_request_requires_cuda_provider(self):
        try:
            import onnxruntime as ort
        except ImportError:
            self.skipTest("Requires ONNX Runtime")
        with patch.object(
            ort, "get_available_providers", return_value=["CPUExecutionProvider"]
        ):
            with self.assertRaisesRegex(PrivacyError, "embedding_gpu_unavailable"):
                E5Embedder(".", device="cuda")

    @unittest.skipUnless(
        os.environ.get("TEST_DIRECTML_E5_DIR"), "Windows GPU and portable E5 required"
    )
    def test_server_embeds_and_ranks_with_directml(self):
        self.check_gpu(
            os.environ["TEST_DIRECTML_E5_DIR"], "directml", "DmlExecutionProvider"
        )

    @unittest.skipUnless(
        os.environ.get("TEST_CUDA_E5_DIR"), "NVIDIA GPU and portable E5 required"
    )
    def test_server_embeds_and_ranks_with_cuda(self):
        self.check_gpu(os.environ["TEST_CUDA_E5_DIR"], "cuda", "CUDAExecutionProvider")

    def check_gpu(self, directory, device, provider):
        import onnxruntime as ort

        with tempfile.TemporaryDirectory() as temp:
            settings = ConversationSettings(
                database=str(Path(temp) / "sessions.sqlite3"),
                memory_e5_device=device,
                memory_e5_directory=directory,
                memory_e5_file="model.onnx",
            )
            options = ort.SessionOptions()
            options.enable_profiling = True
            options.profile_file_prefix = str(Path(temp) / "gpu")
            with patch.object(ort, "SessionOptions", return_value=options):
                memory = LazyConversationMemory(
                    ConversationStore(settings.database), settings
                ).service()
            passages = {
                "walk": "공원에서 산책했어.",
                "ceramics": "도자기 수업에서 그릇을 빚었어.",
            }
            vectors = {
                key: memory.embedder.embed(text) for key, text in passages.items()
            }
            model_id = memory.embedder.identity
            memory.index.put(model_id, vectors)
            query = memory.embedder.embed_query("지난번 도자기 수업 기억나?")
            stored = memory.index.get(model_id, set(vectors))
            self.assertEqual(
                memory.index.nearest(model_id, query, stored, 1)[0][1], "ceramics"
            )
            profile = Path(memory.embedder.session.end_profiling())
            events = json.loads(profile.read_text(encoding="utf-8"))
            self.assertTrue(
                any(e.get("args", {}).get("provider") == provider for e in events)
            )
