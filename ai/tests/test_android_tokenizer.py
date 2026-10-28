"""실제 E5 토크나이저와 내보낸 SP 자산의 동등성. 파일 없으면 명시적으로 skip."""

import os
import tempfile
import unittest
from pathlib import Path

from scripts.export_android_models import export_tokenizers, verify_parity


@unittest.skipUnless(
    os.environ.get("E5_TOKENIZER_PATH"), "E5_TOKENIZER_PATH is required"
)
class AndroidTokenizerTest(unittest.TestCase):
    def test_hf_and_sentencepiece_ids_match(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            tokenizer = Path(os.environ["E5_TOKENIZER_PATH"])
            export_tokenizers(tokenizer, path)
            self.assertEqual(verify_parity(tokenizer, path), 16)
