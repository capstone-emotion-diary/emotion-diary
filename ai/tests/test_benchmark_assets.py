import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import setup_model_benchmark as setup


class BenchmarkAssetsTest(unittest.TestCase):
    def test_platform_specific_q4_hash_is_recorded_and_tampering_is_not_reused(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "models" / "model-Q8_0.gguf"
            source.parent.mkdir()
            source.write_bytes(b"verified-source")
            source_sha = hashlib.sha256(source.read_bytes()).hexdigest()
            binaries = root / "caller-bin"
            binaries.mkdir()
            (binaries / "llama-server").write_bytes(b"test-server")
            (binaries / "llama-quantize").write_bytes(b"test-quantizer")
            generated = b"GGUF-platform-specific-test-output"

            def quantize(command, **kwargs):
                self.assertEqual(command[-2:], ["Q4_K_M", "2"])
                Path(command[3]).write_bytes(generated)

            with (
                patch.object(setup, "ROOT", root),
                patch.object(
                    setup,
                    "MODELS",
                    {"1.7B": ("test/model", "fixed", source.name, source_sha)},
                ),
                patch.object(setup, "download"),
                patch.object(setup.subprocess, "run", side_effect=quantize) as command,
            ):
                model = setup.prepare(root / "runtime", binaries)
                manifest = json.loads(
                    model.with_name(model.name + ".manifest.json").read_text()
                )
                self.assertEqual(
                    manifest["sha256"], hashlib.sha256(generated).hexdigest()
                )
                self.assertFalse(manifest["matches_reference_q4"])
                self.assertEqual(manifest["source_sha256"], source_sha)
                self.assertEqual(
                    manifest["reference_q4_sha256"], setup.REFERENCE_Q4_SHA
                )
                command.reset_mock()
                setup.prepare(root / "runtime", binaries)
                command.assert_not_called()
                model.write_bytes(b"GGUF-changed-after-setup")
                setup.prepare(root / "runtime", binaries)
                command.assert_called_once()
                self.assertEqual(model.read_bytes(), generated)
