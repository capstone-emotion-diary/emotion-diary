"""로컬 단독 기준선 APK에 넣을 scenarios.json을 만든다.

시스템 지침은 서비스와 같은 ai/conversation/prompts.py의 policy_for(style)에서 가져온다.
서비스는 reply/action JSON과 마스킹 토큰을 쓰지만 기준선은 원문을 그대로 넣고 평문으로 답하므로,
그 형식에 관한 문장만 빼고 대화 방식 지침은 그대로 둔다.

저장소 루트에서:
    python app/tests/device/chat-baseline/prepare.py
    python app/tests/device/chat-baseline/prepare.py --plan docs/s26-response-eval/timing-inputs.json
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "ai"))

from conversation.prompts import PROMPT_VERSION, policy_for

SOURCE = ROOT / "docs" / "s26-response-eval" / "scenarios.json"
OUT = Path(__file__).resolve().parent / "src" / "main" / "assets" / "scenarios.json"

# 서비스 전용 출력 형식·마스킹 토큰에 관한 문장. 기준선에는 해당하지 않는다.
DROP = re.compile(r"reply|action|JSON|마스킹 토큰|ask_followup|respond|offer_wrap_up")


def baseline_system(style):
    kept = []
    for line in policy_for(style).splitlines():
        sentences = re.split(r"(?<=[.다])\s+", line)
        sentences = [s for s in sentences if s and not DROP.search(s)]
        if sentences:
            kept.append(" ".join(sentences))
    kept.append("답은 사용자에게 건넬 말만 평문으로 쓴다.")
    return "\n".join(kept)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--plan", default=str(SOURCE), help="입력 계획 JSON (기본: 대화 시나리오)")
    plan = json.loads(Path(p.parse_args().plan).read_text(encoding="utf-8"))
    style = plan.get("style", "guided")
    out = {
        "promptSource": f"ai/conversation/prompts.py {PROMPT_VERSION} style={style} (format lines removed)",
        "system": baseline_system(style),
        "scenarios": plan["scenarios"],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {OUT} ({len(out['scenarios'])} scenarios, system {len(out['system'])} chars)")


if __name__ == "__main__":
    main()
