"""Verify CUDA offload and pace a single benchmark server on POSIX."""

import os
import re
import signal
import threading
from contextlib import contextmanager

PACING_PERIOD_SECONDS = 0.1


def cuda_offload_evidence(log_text):
    """Require both an NVIDIA device and model tensors actually stored on CUDA0."""
    lines = log_text.splitlines()
    device = next(
        (
            line.strip()
            for line in lines
            if re.search(
                r"\b(?:using device CUDA0\s*\(NVIDIA|Device 0:\s*NVIDIA)\b", line, re.I
            )
        ),
        None,
    )
    # A fit dry-run can precede the real allocation with 0 MiB on CUDA0.
    # Never pair a final layer count with an earlier load's model buffer.
    layer = buffer = None
    for line in lines:
        allocation = re.search(
            r"\boffloaded\s+(\d+)\s*/\s*(\d+)\s+layers to GPU\b", line, re.I
        )
        if allocation:
            layer, buffer = allocation, None
        elif layer:
            size = re.search(
                r"\bCUDA0\s+model buffer size\s*=\s*(\d+(?:\.\d+)?)\s+MiB\b", line, re.I
            )
            if size:
                buffer = size
    if not device or not layer or not buffer:
        raise RuntimeError(
            "benchmark_cuda_offload_unverified: need NVIDIA device 0, model buffer on CUDA0 and offloaded layer count in server log"
        )
    offloaded, total = map(int, layer.groups())
    buffer_mib = float(buffer[1])
    if not 0 < offloaded <= total or buffer_mib <= 0:
        raise RuntimeError(
            "benchmark_cuda_offload_unverified: no positive model offload on CUDA0"
        )
    return {
        "device_log": device,
        "offloaded_layers": offloaded,
        "total_layers": total,
        "cuda0_model_buffer_mib": buffer_mib,
        "layers_log": layer[0],
        "buffer_log": buffer[0],
    }


@contextmanager
def request_pacing(process, duty_percent, *, period_seconds=PACING_PERIOD_SECONDS):
    """Pace CPU submission to CUDA by stopping only the owned server process."""
    if not 1 <= duty_percent <= 100 or period_seconds <= 0:
        raise ValueError("invalid pacing configuration")
    if duty_percent == 100:
        yield
        return
    if os.name != "posix":
        raise ValueError("paced GPU requests require POSIX process signals")
    if process is None or process.poll() is not None:
        raise RuntimeError("pacing requires a running child server")
    finish = threading.Event()
    paused = threading.Event()
    errors = []
    run_seconds = period_seconds * (duty_percent / 100)

    def resume():
        if paused.is_set():
            try:
                process.send_signal(signal.SIGCONT)
            except ProcessLookupError:
                pass
            paused.clear()

    def pace():
        try:
            while not finish.wait(run_seconds) and process.poll() is None:
                process.send_signal(signal.SIGSTOP)
                paused.set()
                if finish.wait(period_seconds - run_seconds):
                    break
                resume()
        except ProcessLookupError:
            pass
        except OSError as error:
            errors.append(error)
        finally:
            resume()

    worker = threading.Thread(target=pace, name="benchmark-request-pacing", daemon=True)
    worker.start()
    try:
        yield
    finally:
        finish.set()
        try:
            worker.join()
        finally:
            resume()
    if errors:
        raise RuntimeError("benchmark_gpu_pacing_failed") from errors[0]
