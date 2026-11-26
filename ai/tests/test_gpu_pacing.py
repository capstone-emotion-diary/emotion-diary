import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from scripts.gpu_pacing import cuda_offload_evidence, request_pacing

CUDA = """ggml_cuda_init: found 1 CUDA devices:
  Device 0: NVIDIA GeForce RTX 4070 SUPER, compute capability 8.9, VMM: yes
load_tensors: offloaded 29/29 layers to GPU
load_tensors:        CUDA0 model buffer size =  1013.11 MiB
"""


class GpuBenchmarkTest(unittest.TestCase):
    def test_verified_offload_requires_layers_and_nvidia_device_memory(self):
        evidence = cuda_offload_evidence(CUDA)
        self.assertEqual(evidence["offloaded_layers"], 29)
        self.assertEqual(evidence["cuda0_model_buffer_mib"], 1013.11)
        for old, new in (
            ("29/29", "0/29"),
            ("CUDA0 model", "CUDA_Host model"),
            ("NVIDIA GeForce", "another device"),
            ("1013.11", "0"),
        ):
            with (
                self.subTest(new=new),
                self.assertRaisesRegex(RuntimeError, "unverified"),
            ):
                cuda_offload_evidence(CUDA.replace(old, new))

    def test_final_model_allocation_supersedes_fit_dry_run(self):
        dry_run = CUDA.replace("1013.11", "0.00")
        real = CUDA.replace("1013.11", "1050.43")
        self.assertEqual(
            cuda_offload_evidence(dry_run + real)["cuda0_model_buffer_mib"], 1050.43
        )
        for final in (
            dry_run,
            CUDA.replace("29/29", "0/29"),
            "offloaded 29/29 layers to GPU\n",
        ):
            with (
                self.subTest(final=final),
                self.assertRaisesRegex(RuntimeError, "unverified"),
            ):
                cuda_offload_evidence(real + final)

    def test_full_duty_sends_no_signals(self):
        child = Mock()
        with request_pacing(child, 100):
            pass
        self.assertFalse(child.mock_calls)

    def test_stopped_server_is_resumed_on_request_error(self):
        child = Mock()
        child.poll.return_value = None
        paused = threading.Event()
        signals = SimpleNamespace(SIGSTOP=19, SIGCONT=18)
        child.send_signal.side_effect = lambda sig: (
            paused.set() if sig == signals.SIGSTOP else None
        )
        with (
            patch("scripts.gpu_pacing.os", SimpleNamespace(name="posix")),
            patch("scripts.gpu_pacing.signal", signals),
        ):
            with self.assertRaisesRegex(ValueError, "request failed"):
                with request_pacing(child, 1):
                    self.assertTrue(paused.wait(1))
                    raise ValueError("request failed")
        self.assertEqual(child.send_signal.call_args.args, (signals.SIGCONT,))
