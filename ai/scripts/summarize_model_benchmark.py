"""GitHub Actions summary용 결과 표. 실패/미생성 보고서를 성공으로 바꾸지 않는다."""

import json
import sys
from pathlib import Path


def main():
    path = Path(sys.argv[1])
    print("## E5 / Qwen container timings\n")
    if not path.is_file():
        print("No timing report was produced. See the failed setup/build step.")
        return
    report = json.loads(path.read_text(encoding="utf-8"))
    system = report.get("system", {})
    device = report.get("configuration", {}).get("device", "cpu")
    print(
        f"Qwen backend: {device}. CPU quota/period: {system.get('cpu_quota', 'unknown')}. "
        f"Memory limit in bytes: {system.get('memory_limit_bytes', 'unknown')}.\n"
    )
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
    for count, stats in report.get("profile_timings", {}).items():
        profiles = [
            p for p in report.get("profiles", []) if p["mention_count"] == int(count)
        ]
        if not profiles:
            continue
        representative = min(
            profiles, key=lambda p: abs(p["total_ms"] - stats["total"]["p50_ms"])
        )
        print(f"\n### {count} mentions: actual request breakdown\n")
        print(
            f"Cache: `{report.get('profile_cache')}`; finalized: {stats['finalized_count']}/{len(profiles)}.\n"
        )
        if "ready" in stats:
            ready = stats["ready"]
            if ready["count"]:
                print(
                    f"Ready-to-send median: {ready['p50_ms']:.3f} ms ({ready['count']} requests)."
                )
            print(
                f"Expected links matched: {stats['correct_links']}/{len(profiles)}. Held: {stats['held']['count']}."
            )
        over_budget = sum(
            p.get(
                "over_120s_reference",
                any(
                    e["name"] == "qwen_http" and e["inclusive_ms"] > 120000
                    for e in p.get("events", [])
                ),
            )
            for p in profiles
        )
        print(
            f"Calls over the 120s reference: {over_budget}/{len(profiles)}. Diagnostic HTTP timeout: {report['configuration'].get('benchmark_request_timeout_seconds', 'not recorded')}s.\n"
        )
        print(
            "The table uses one observed request nearest the median total; rows are exclusive and add to its total.\n"
        )
        print("| Component | Time (ms) | Share |")
        print("|---|---:|---:|")
        for row in representative["components"]:
            print(
                f"| {row['name']} | {row['milliseconds']:.3f} | {row['share_percent']:.3f}% |"
            )
        print(f"| **Total** | **{representative['total_ms']:.3f}** | **100%** |")
        print(
            f"\nEngine time partition available: {representative['engine_partitioned']}; accounting residual: {representative['accounting_error_ms']:.9f} ms."
        )
        if representative["blocked"]:
            print(
                f"\nFinalize blocked: `{representative['blocked']}`. Restore was not executed."
            )
    print(
        "\nFirst load uses a fresh process; the OS file cache is not cleared. Prompt reuse is disabled."
    )


if __name__ == "__main__":
    main()
