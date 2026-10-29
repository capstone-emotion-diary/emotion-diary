"""고정 revision과 해시를 검증하는 자산 준비 경계를 검사한다."""

import io
import json
import unittest
from unittest.mock import patch

from scripts.setup_local_model import pinned_file_sha256


class IdentityModelAssetsTest(unittest.TestCase):
    revision = "a" * 40

    def metadata(self, **changes):
        value = {
            "sha": self.revision,
            "siblings": [{"rfilename": "model.gguf", "lfs": {"sha256": "b" * 64}}],
        }
        value.update(changes)
        return io.BytesIO(json.dumps(value).encode())

    def test_pinned_lfs_sha256(self):
        with patch(
            "scripts.setup_local_model.urllib.request.urlopen",
            return_value=self.metadata(),
        ) as request:
            actual = pinned_file_sha256("Qwen/test", self.revision, "model.gguf")
        self.assertEqual(actual, "b" * 64)
        self.assertIn(self.revision, request.call_args.args[0])

    def test_revision_mismatch_or_missing_file_or_invalid_hash(self):
        for response in [
            self.metadata(sha="c" * 40),
            self.metadata(siblings=[]),
            self.metadata(
                siblings=[{"rfilename": "model.gguf", "lfs": {"sha256": "not-a-hash"}}]
            ),
        ]:
            with (
                self.subTest(),
                patch(
                    "scripts.setup_local_model.urllib.request.urlopen",
                    return_value=response,
                ),
            ):
                with self.assertRaises(ValueError):
                    pinned_file_sha256("Qwen/test", self.revision, "model.gguf")

    def test_branch_name_is_not_a_pinned_revision(self):
        with self.assertRaisesRegex(ValueError, "invalid_model_revision"):
            pinned_file_sha256("Qwen/test", "main", "model.gguf")
