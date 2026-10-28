"""합성 한국어 문장으로 NER과 Privacy Filter의 사람 이름 탐지 결과를 나란히 보여준다.

문장과 이름은 모두 지어낸 것이다. 정답 비교·정확도 집계는 하지 않고 결과만 출력한다.
"""

import argparse
import json
import time
from pathlib import Path

from privmask.protocol import PrivacyError

ROOT = Path(__file__).resolve().parents[1]
SENTENCES = [
    "오늘 한서진이랑 학교 앞에서 떡볶이를 먹었다.",
    "윤다온 선배가 발표 자료를 같이 봐 줬다.",
    "동생 서이찬은 아침부터 기분이 안 좋아 보였다.",
    "점심에 강하린, 문지후와 함께 산책했다.",
    "엄마가 남궁별 이모 댁에 다녀오라고 하셨다.",
    "편의점에서 일하는 도윤슬 씨가 우산을 빌려줬다.",
    "도서관에서 친구를 기다리다가 잠깐 졸았다.",
    "하은이가 시험 끝나고 같이 노래방 가자고 했다.",
    "주말에 탁민재 삼촌이 집에 놀러 오셨다.",
    "팀장님이 회의 시간을 또 바꿨다.",
    "새로 온 전학생 이름은 류가온이었다.",
    "카페에서 우연히 진세아를 만나서 반가웠다.",
    "준서랑 다퉈서 하루 종일 마음이 무거웠다.",
    "담임 선생님 표나래 선생님께 상담을 받았다.",
    "버스에서 할머니께 자리를 양보했다.",
    "어제 봉채윤이 보낸 메시지에 아직 답을 못 했다.",
    "옆집 사는 마루한 아저씨가 강아지를 산책시키고 계셨다.",
    "오랜만에 사촌 은하솔과 통화했다.",
    "Daniel이랑 영어 스터디를 했다.",
    "혼자 공원을 걸으면서 생각을 정리했다.",
]


def persons(detector, text):
    try:
        mentions = detector.detect(text)
    except PrivacyError as exc:
        return {"error": exc.code}
    return [m.surface for m in mentions if m.type == "PERSON"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ner-dir", default=str(ROOT / "models" / "korean-pii-ner"))
    parser.add_argument("--ner-int8", action="store_true")
    parser.add_argument("--pf-dir", default=str(ROOT / "models" / "privacy-filter"))
    parser.add_argument("--pf-threshold", type=float, default=0.0)
    parser.add_argument("--out", help="결과 JSON 저장 경로(선택)")
    args = parser.parse_args()

    from privmask.ner import NERDetector
    from privmask.privacy_filter import PrivacyFilterDetector

    detectors = {
        "ner": NERDetector(args.ner_dir, args.ner_int8),
        "privacy_filter": PrivacyFilterDetector.from_dir(
            args.pf_dir, args.pf_threshold
        ),
    }
    rows = []
    elapsed = {name: 0.0 for name in detectors}
    for index, text in enumerate(SENTENCES, 1):
        row = {"id": index, "text": text}
        for name, detector in detectors.items():
            started = time.perf_counter()
            row[name] = persons(detector, text)
            elapsed[name] += time.perf_counter() - started
        rows.append(row)

    def show(value):
        if isinstance(value, dict):
            return "오류:" + value["error"]
        return ", ".join(value) or "-"

    print(f"{'#':>2}  {'NER':<18} {'Privacy Filter':<18} 문장")
    for row in rows:
        print(
            f"{row['id']:>2}  {show(row['ner']):<18} "
            f"{show(row['privacy_filter']):<18} {row['text']}"
        )
    summary = {
        "sentences": len(rows),
        "same_result": sum(r["ner"] == r["privacy_filter"] for r in rows),
        "elapsed_seconds": {k: round(v, 3) for k, v in elapsed.items()},
        "models": {k: getattr(d, "model", None) for k, d in detectors.items()},
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.out:
        Path(args.out).write_text(
            json.dumps({"rows": rows, "summary": summary}, ensure_ascii=False, indent=2)
            + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
