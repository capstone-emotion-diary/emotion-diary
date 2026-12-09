"""S26 응답 시간·품질 비교 정리.

  python summarize.py judge   --local chat-report.json --service service-timing.csv
      → judge-input.md (GPT에 붙여넣을 시나리오별 블록), judge-key.json (A/B 정답표)
  python summarize.py summary --local chat-report.json --service service-timing.csv [--scores quality-scores.csv]
      → results.md (발표용 표)

표준 라이브러리만 쓴다. 이 폴더에서 실행한다.
"""

import argparse
import csv
import json
import random
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCAL_NAME = "로컬 LLM 단독"
SERVICE_NAME = "우리 서비스"


def load_plan(args):
    return json.loads(Path(args.plan).read_text(encoding="utf-8"))


def out_path(args, name):
    """기본 계획(scenarios.json)이 아니면 결과 파일 이름 앞에 계획 이름을 붙여 서로 덮어쓰지 않게 한다."""
    stem = Path(args.plan).stem
    return HERE / (name if stem == "scenarios" else f"{stem}-{name}")


def load_local(path):
    report = json.loads(Path(path).read_text(encoding="utf-8"))
    if report.get("state") != "completed":
        print(
            f"주의: 로컬 보고서 상태가 {report.get('state')!r}입니다. 끝까지 실행됐는지 확인하세요."
        )
    return report


def load_service(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def local_last_reply(report, scenario):
    for run in report.get("runs", []):
        if run["scenario"] == scenario and run["repetition"] == 0:
            last = run["turns"][-1]
            return last.get("text", "") if last.get("ok") else ""
    return ""


def service_last_reply(rows, scenario, turns):
    for r in rows:
        if r["scenario"] == scenario and r["repetition"] == "0" and int(r["turn"]) == turns:
            return r["reply_text"].strip()
    return ""


def judge(args):
    plan = load_plan(args)
    report = load_local(args.local)
    rows = load_service(args.service)
    rng = random.Random(args.seed)
    key, blocks = {}, []
    for s in plan["scenarios"]:
        users = s["userTurns"]
        answers = {
            LOCAL_NAME: local_last_reply(report, s["id"]),
            SERVICE_NAME: service_last_reply(rows, s["id"], len(users)),
        }
        for name, text in answers.items():
            if not text:
                raise SystemExit(f"{s['id']}: {name}의 마지막 답변(반복 0)이 비어 있습니다.")
        order = [LOCAL_NAME, SERVICE_NAME]
        rng.shuffle(order)
        key[s["id"]] = {"A": order[0], "B": order[1]}
        history = "\n".join(f"사용자: {u}" for u in users[:-1])
        blocks.append(
            f"## {s['id']}\n\n[앞선 사용자 발화]\n{history}\n\n[마지막 사용자 발화]\n{users[-1]}"
            f"\n\n[답변 A]\n{answers[order[0]]}\n\n[답변 B]\n{answers[order[1]]}\n"
        )
    out_path(args, "judge-input.md").write_text("\n".join(blocks), encoding="utf-8")
    out_path(args, "judge-key.json").write_text(
        json.dumps(key, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    names = [out_path(args, n).name for n in ("judge-input.md", "judge-key.json")]
    print(f"{names[0]}, {names[1]} 생성. {names[1]}은 채점이 끝날 때까지 열지 않습니다.")


def stats(values):
    if not values:
        return "측정 없음"
    v = sorted(values)
    return f"{statistics.median(v) / 1000:.1f}초 (최소 {v[0] / 1000:.1f} · 최대 {v[-1] / 1000:.1f}, n={len(v)})"


def summary(args):
    plan = load_plan(args)
    report = load_local(args.local)
    rows = load_service(args.service)
    turns = max(len(s["userTurns"]) for s in plan["scenarios"])

    ids = [s["id"] for s in plan["scenarios"]]
    local_all, local_by_turn = [], {t: [] for t in range(1, turns + 1)}
    local_by_id, svc_by_id = {i: [] for i in ids}, {i: [] for i in ids}
    failures = 0
    for run in report.get("runs", []):
        for t in run["turns"]:
            if t.get("ok"):
                local_all.append(t["durationMs"])
                local_by_turn[t["turn"]].append(t["durationMs"])
                local_by_id.setdefault(run["scenario"], []).append(t["durationMs"])
            else:
                failures += 1
    svc_all, svc_by_turn = [], {t: [] for t in range(1, turns + 1)}
    for r in rows:
        if r["service_ms"].strip():
            ms = float(r["service_ms"])
            svc_all.append(ms)
            svc_by_turn[int(r["turn"])].append(ms)
            svc_by_id.setdefault(r["scenario"], []).append(ms)

    out = [
        "# S26 응답 시간·품질 비교 (예비 평가)",
        "",
        f"- 기기: {report.get('device', '?')} · 로컬 모델: {report.get('model', '?')} · 백엔드 요청: {report.get('backendRequested', '?')}",
        f"- 로컬 콜드 스타트(엔진 초기화): {report.get('initializeMs', 0) / 1000:.1f}초 — 아래 응답 시간에는 포함하지 않음",
        f"- 로컬 실패 턴: {failures}",
        "- 응답 시간 기준: 사용자 발화 전송 → 답변 전체 표시. 서비스는 마스킹·일반화·서버·외부 LLM·복원 포함.",
        "",
        "## 응답 시간 (중앙값)",
        "",
        f"| 구성 | 전체 턴 | {' | '.join(f'{t}번째 턴' for t in range(1, turns + 1))} |",
        "|---|---|" + "---|" * turns,
        f"| {LOCAL_NAME} | {stats(local_all)} | "
        + " | ".join(stats(local_by_turn[t]) for t in range(1, turns + 1))
        + " |",
        f"| {SERVICE_NAME} | {stats(svc_all)} | "
        + " | ".join(stats(svc_by_turn[t]) for t in range(1, turns + 1))
        + " |",
    ]

    if turns == 1:
        # 단일 턴 계획(본 측정)은 입력별로도 보여 준다.
        out += [
            "",
            "## 입력별 응답 시간 (중앙값)",
            "",
            f"| 입력 | {LOCAL_NAME} | {SERVICE_NAME} |",
            "|---|---|---|",
        ]
        out += [f"| {i} | {stats(local_by_id[i])} | {stats(svc_by_id[i])} |" for i in ids]

    scores_path = Path(args.scores) if args.scores else out_path(args, "quality-scores.csv")
    key_path = out_path(args, "judge-key.json")
    if scores_path.exists() and key_path.exists():
        key = json.loads(key_path.read_text(encoding="utf-8"))
        with open(scores_path, encoding="utf-8-sig", newline="") as f:
            score_rows = [r for r in csv.DictReader(f) if r["A_context"].strip()]
        crit = [("context", "맥락 유지"), ("natural", "자연스러움"), ("faithful", "사실 충실도")]
        per = {LOCAL_NAME: {c: [] for c, _ in crit}, SERVICE_NAME: {c: [] for c, _ in crit}}
        for r in score_rows:
            for side in ("A", "B"):
                name = key[r["scenario"]][side]
                for c, _ in crit:
                    per[name][c].append(float(r[f"{side}_{c}"]))
        if score_rows:
            out += [
                "",
                "## 답변 품질 (GPT 채점, 1~5점 평균)",
                "",
                "| 구성 | " + " | ".join(label for _, label in crit) + " |",
                "|---|" + "---|" * len(crit),
            ]
            for name in (LOCAL_NAME, SERVICE_NAME):
                cells = [
                    f"{statistics.mean(per[name][c]):.1f}" if per[name][c] else "-" for c, _ in crit
                ]
                out.append(f"| {name} | " + " | ".join(cells) + " |")
            out += [
                "",
                (
                    f"시나리오 {len({r['scenario'] for r in score_rows})}개 · 시나리오당 마지막 답변 1쌍 · "
                    f"채점 {len(score_rows)}회(블라인드 A/B). 예비 평가이며 사람 평가가 아니다."
                ),
            ]
    out_path(args, "results.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("judge", "summary"):
        s = sub.add_parser(name)
        s.add_argument("--local", required=True)
        s.add_argument("--service", required=True)
        s.add_argument("--plan", default=str(HERE / "scenarios.json"))
        if name == "judge":
            s.add_argument("--seed", type=int, default=20261211)
        else:
            s.add_argument("--scores")
    args = p.parse_args()
    (judge if args.cmd == "judge" else summary)(args)


if __name__ == "__main__":
    main()
