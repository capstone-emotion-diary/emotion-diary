"""Measure cold and warm retrieval on the selected device, using a temporary DB."""

import argparse
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from conversation.config import ConversationSettings
from conversation.memory import LazyConversationMemory
from conversation.store import ConversationStore, timestamp
from privacy_memory.memory import unit_vector

PASSAGES = (
    "도서관에서 한국 시집을 빌렸어.",
    "냉장고에서 사과를 꺼냈어.",
    "정류장에서 버스를 기다렸어.",
    "모자를 세탁하고 베란다에 널었어.",
    "베란다 꽃에 물을 줬어.",
    "체육관에서 배드민턴을 쳤어.",
    "오래간만에 시장에서 보리차를 샀어.",
    "저녁엔 수학 문제를 풀었어.",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "directml", "cuda"), default="cpu")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        settings = ConversationSettings(
            database=str(Path(tmp) / "synthetic.sqlite3"),
            memory_enabled=True,
            memory_e5_device=args.device,
            memory_e5_directory=str(
                Path(__file__).resolve().parents[1]
                / "models/multilingual-e5-small-portable"
            ),
            memory_e5_file="model.onnx",
        )
        store = ConversationStore(settings.database)
        memory = LazyConversationMemory(store, settings).service()
        vectors = {text: unit_vector(memory.embedder.embed(text)) for text in PASSAGES}
        for count in (20, 200, 2000):
            registry = f"size-{count}"
            with store.transaction(write=True) as db:
                for i in range(count):
                    sid = f"{registry}-{i // 20}"
                    stamp = timestamp()
                    if i % 20 == 0:
                        db.execute(
                            """INSERT INTO conversations(scope,session_id,creation_request_id,creation_response,
                            status,revision,created_at,updated_at,registry_id) VALUES(?,?,?,'{}','closed',20,?,?,?)""",
                            (settings.scope, sid, sid, stamp, stamp, registry),
                        )
                    db.execute(
                        """INSERT INTO conversation_turns VALUES(?,?,?,'x',?,?,'네.','respond','{}','local','local',?)""",
                        (
                            settings.scope,
                            sid,
                            f"t-{i}",
                            i % 20 + 1,
                            json.dumps(
                                {"masked_text": PASSAGES[i % len(PASSAGES)]},
                                ensure_ascii=False,
                            ),
                            stamp,
                        ),
                    )
            chunks = memory.chunks(store.memory_sources(settings.scope, registry))
            memory.index.put(
                memory.embedder.identity,
                {k: vectors[r["masked_text"]] for k, r in chunks.items()},
            )
            samples = []
            for _ in range(8):
                start = perf_counter()
                rows, _ = memory.retrieve(
                    settings.scope,
                    registry,
                    "지난번에 도서관에서 무슨 책을 빌렸지?",
                    [],
                    set(),
                )
                samples.append(round((perf_counter() - start) * 1000, 2))
                if not rows or PASSAGES[0] not in [r["masked_text"] for r in rows]:
                    raise ValueError("Expected source was not retrieved")
            print(
                json.dumps(
                    {
                        "device": args.device,
                        "records": count,
                        "first_ms": samples[0],
                        "median_ms": median(samples[1:]),
                        "warm_ms": samples[1:],
                    }
                )
            )


if __name__ == "__main__":
    main()
