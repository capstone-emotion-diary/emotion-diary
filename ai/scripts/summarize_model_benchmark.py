"""GitHub Actions summary용 결과 표. 실패/미생성 보고서를 성공으로 바꾸지 않는다."""

import json
import sys
from pathlib import Path


def main():
    path = Path(sys.argv[1])
    print("## E5 / Qwen cloud CPU speed\n")
    print("Linux CPU quota 2, memory 4 GiB. These are not measured Android times.\n")
    if not path.is_file():
        print("No timing report was produced. See the failed setup/build step.")
        return
    report = json.loads(path.read_text(encoding="utf-8"))
    print(f"Status: **{report['status']}**\n")
    model = report.get("qwen_manifest", {})
    print(f"Qwen SHA-256: `{model.get('sha256', 'unavailable')}`\n")
    print(
        f"Matches reference Q4: **{model.get('matches_reference_q4', 'not recorded')}**\n"
    )
    if report.get("error"):
        print(f"Error: `{report['error']}`\n")
    print("| Stage | Samples | p50 (ms) | p95 (ms) |")
    print("|---|---:|---:|---:|")
    for stage, result in report.get("timings", {}).items():
        print(
            f"| {stage} | {result['count']} | {result['p50_ms']:.3f} | {result['p95_ms']:.3f} |"
        )
    print(
        "\nFirst load uses a fresh process; the OS file cache is not cleared. Prompt reuse is disabled."
    )


if __name__ == "__main__":
    main()
