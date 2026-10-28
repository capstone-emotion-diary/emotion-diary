"""실제 E5가 긴 질의의 뒷부분을 버리지 않고 벡터를 생성하는지 확인한다."""

import unittest
from pathlib import Path

from privacy_memory.semantic import E5Embedder
from privmask.protocol import PrivacyError

MODEL = Path(__file__).parents[1] / "models/multilingual-e5-small"


@unittest.skipUnless((MODEL / "manifest.json").exists(), "로컬 E5 모델 없음")
class EmbeddingWindowsTest(unittest.TestCase):
    def test_real_long_query_uses_multiple_complete_windows(self):
        embedder = E5Embedder(MODEL, windowed=True)
        text = ("발표 질문을 준비하고 답변을 연습했다. " * 100)[
            :1950
        ] + " 하지만 실제 발표는 취소됐다."
        calls = []
        original = embedder._vector

        def observe(ids, mask, types):
            calls.append(ids)
            return original(ids, mask, types)

        embedder._vector = observe
        vector = embedder.embed_query(text)
        self.assertGreater(len(calls), 1)
        self.assertTrue(all(len(ids) <= 512 for ids in calls))
        decoded = " ".join(embedder.tokenizer.decode(ids) for ids in calls)
        self.assertIn("취소", decoded)
        self.assertEqual(len(vector), 384)
        self.assertAlmostEqual(sum(v * v for v in vector), 1.0, places=5)
        legacy = E5Embedder(MODEL)
        self.assertNotEqual(legacy.identity, embedder.identity)
        with self.assertRaisesRegex(PrivacyError, "embedding_input_too_long"):
            legacy.embed_query(text)
        first, second = (
            legacy.embed_query("짧은 발표 기록"),
            embedder.embed_query("짧은 발표 기록"),
        )
        self.assertAlmostEqual(
            sum(a * b for a, b in zip(first, second, strict=True)), 1.0, places=5
        )
