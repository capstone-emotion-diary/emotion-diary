import platform
import sys
from pathlib import Path


def runtime_info():
    android = (
        sys.platform == "android"
        or hasattr(sys, "getandroidapilevel")
        or Path("/system/bin/getprop").is_file()
    )
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "android_executed": android,
    }
