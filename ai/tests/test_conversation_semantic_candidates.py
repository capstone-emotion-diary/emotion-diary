"""Issue #16: semantic candidates must not require shared surface words."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from conversation.context import topic_overlap
from conversation.memory import ConversationMemory, SQLiteVectorIndex


class RecordingEmbedder:
    identity = "semantic-candidate-fixture-v1"

    def __init__(self, document=None, query=None):
        self.documents = []
        self.queries = []
        self.document = document or [1.0, 0.0]
        self.query = query or [1.0, 0.0]

    def embed(self, text):
        self.documents.append(text)
        return self.document

    def embed_query(self, text):
        self.queries.append(text)
        return self.query


class SemanticCandidatesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Mock()
        self.source = {
            "source_id": "source-one",
            "session_id": "past-session",
            "masked_text": "점심을 먹었어.",
            "context_people": [],
            "turn_index": 1,
            "memory_revision": 0,
        }
        self.store.memory_sources.return_value = [self.source]
        self.embedder = RecordingEmbedder()
        self.index = SQLiteVectorIndex(Path(self.temp.name) / "vectors.sqlite3")
        self.memory = ConversationMemory(self.store, self.embedder, self.index)

    def retrieve(self, text="식사한 일을 기억해?", permitted=None, turns=None):
        return self.memory.retrieve(
            "user-a", "registry-a", text, turns or [], permitted or set()
        )

    def test_synonyms_without_word_overlap_reach_semantic_search(self):
        self.assertFalse(
            topic_overlap("식사한 일을 기억해?", self.source["masked_text"])
        )
        records, status = self.retrieve()
        self.assertEqual(status, "provided")
        self.assertEqual([r["source_id"] for r in records], ["source-one"])
        self.assertEqual(self.embedder.documents, ["점심을 먹었어."])
        self.store.memory_sources.assert_called_once_with("user-a", "registry-a")

    def test_low_similarity_is_not_forced_into_results(self):
        self.embedder.document = [0.0, 1.0]
        records, status = self.retrieve()
        self.assertEqual((records, status), ([], "empty"))
        self.assertEqual(len(self.embedder.documents), 1)

    def test_past_tense_anecdote_is_not_a_request_for_recall(self):
        self.embedder.document = [0.87, (1 - 0.87**2) ** 0.5]
        records, status = self.retrieve("지난 주말에 수족관에 다녀왔어.")
        self.assertEqual((records, status), ([], "empty"))

    def test_cached_documents_are_not_embedded_on_every_query(self):
        self.retrieve()
        self.retrieve("식사했던 경험이 있어?")
        self.assertEqual(len(self.embedder.documents), 1)
        self.assertEqual(len(self.embedder.queries), 2)

    def test_unrestorable_token_is_filtered_before_embedding(self):
        self.source["masked_text"] = "[PERSON_001]과 점심을 먹었어."
        records, status = self.retrieve()
        self.assertEqual((records, status), ([], "empty"))
        self.assertEqual(self.embedder.documents, [])

    def test_different_person_is_still_filtered(self):
        self.source["masked_text"] = "[PERSON_002]와 점심을 먹었어."
        records, _ = self.retrieve(
            "[PERSON_001]과 식사한 일을 기억해?",
            {"[PERSON_001]", "[PERSON_002]"},
        )
        self.assertEqual(records, [])
        self.assertEqual(self.embedder.documents, [])

    def test_omitted_person_uses_recent_user_context(self):
        self.source["masked_text"] = "[PERSON_001]과 점심을 먹었어."
        turns = [{"payload": {"masked_text": "[PERSON_001] 이야기를 할게."}}]
        records, status = self.retrieve(permitted={"[PERSON_001]"}, turns=turns)
        self.assertEqual(status, "provided")
        self.assertEqual(len(records), 1)

    def test_explicit_memory_exclusion_still_blocks_embedding(self):
        records, status = self.retrieve("과거 기록은 꺼내지 마.")
        self.assertEqual((records, status), ([], "paused"))
        self.assertEqual(self.embedder.documents, [])

    def test_standalone_corrected_negative_is_recallable_verbatim(self):
        self.source["masked_text"] = "정정할게. 점심은 안 먹었어."
        records, status = self.retrieve()
        self.assertEqual(status, "provided")
        self.assertEqual(
            [r["masked_text"] for r in records], ["정정할게. 점심은 안 먹었어."]
        )

    def test_no_registry_does_not_access_sources(self):
        result = self.memory.retrieve("user-a", "", "식사했어?", [], set())
        self.assertEqual(result, ([], "no_registry"))
        self.store.memory_sources.assert_not_called()


if __name__ == "__main__":
    unittest.main()
