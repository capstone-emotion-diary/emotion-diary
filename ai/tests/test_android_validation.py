import hashlib
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.run_android_validation import (
    _stage_file,
    instrumentation_passed,
    qwen_placement,
    verified_vulkan,
)


class AndroidValidationTest(unittest.TestCase):
    @unittest.skipUnless(
        shutil.which("sh") and shutil.which("sha256sum"), "POSIX tools required"
    )
    def test_binary_adb_staging_preserves_existing_model_if_checksum_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            remote = root / "files/identity-models"
            remote.mkdir(parents=True)
            source = root / "qwen.gguf"
            intact = bytes(range(256)) + b"\r\n" + "한글".encode()
            source.write_bytes(intact)
            adb = ["adb", "-s", "fixture-device"]
            run = subprocess.run

            def emulate_device(args, **kwargs):
                self.assertEqual(args[:-1], [*adb, "shell", "-T"])
                run_as, package, shell, option, script = shlex.split(args[-1])
                self.assertEqual(
                    (run_as, package, shell, option),
                    ("run-as", "example.app", "sh", "-c"),
                )
                return run([shutil.which("sh"), "-c", script], cwd=root, **kwargs)

            with patch(
                "scripts.run_android_validation.subprocess.run",
                side_effect=emulate_device,
            ):
                _stage_file(
                    adb, "example.app", source, hashlib.sha256(intact).hexdigest()
                )
                self.assertEqual((remote / source.name).read_bytes(), intact)
                source.write_bytes(b"corrupted or interrupted transfer")
                with self.assertRaises(subprocess.CalledProcessError):
                    _stage_file(adb, "example.app", source, "0" * 64)
            self.assertEqual((remote / source.name).read_bytes(), intact)
            self.assertEqual(list(remote.iterdir()), [remote / source.name])

    def test_strict_gpu_check_requires_runtime_evidence(self):
        output = 'INSTRUMENTATION_STATUS: stream=IDENTITY_QWEN_PLACEMENT={"backend":"vulkan","device":"Xclipse","gpuModelBytes":123456}\nOK (4 tests)'
        placement = qwen_placement(output)
        self.assertTrue(verified_vulkan(placement))
        self.assertFalse(verified_vulkan(qwen_placement("OK (4 tests)")))
        self.assertFalse(verified_vulkan(qwen_placement("IDENTITY_QWEN_PLACEMENT={}")))
        for changes in ({"backend": "cpu"}, {"device": ""}, {"gpuModelBytes": 0}):
            self.assertFalse(verified_vulkan({**placement, **changes}))

    def test_requires_expected_tests_and_rejects_adb_success_with_test_failure(self):
        self.assertTrue(instrumentation_passed("Time: 1.2\n\nOK (4 tests)\n", 4))
        self.assertTrue(instrumentation_passed("OK (1 test)\n", 1))
        for output in (
            "OK (0 tests)",
            "OK (1 test)",
            "INSTRUMENTATION_RESULT: shortMsg=Process crashed.",
            "FAILURES!!!\nTests run: 4, Failures: 1",
            "OK (4 tests)\nINSTRUMENTATION_FAILED: runner failed",
        ):
            self.assertFalse(instrumentation_passed(output, 4), output)
