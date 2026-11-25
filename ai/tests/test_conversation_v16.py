import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_conversation_memory import TestEmbedder, payload

from conversation.config import ConversationSettings
from conversation.diary import DiaryService
from conversation.evidence import correction_groups, diary_units
from conversation.memory import ConversationMemory, SQLiteVectorIndex
from conversation.responder import ConversationResponder
from conversation.service import ConversationService
from conversation.store import ConversationStore
from privmask.protocol import PrivacyError


class MemoryRevisionsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = ConversationStore(Path(directory.name) / "data")
        self.settings = ConversationSettings(memory_enabled=True)
        self.index = SQLiteVectorIndex(self.store.path + ".vectors")
        self.responder = Mock()
        self.responder.respond.return_value = {"reply": "네.", "action": "respond"}
        self.restart()
        self.number = 0

    def restart(self):
        self.memory = ConversationMemory(self.store, TestEmbedder(), self.index)
        self.chat = ConversationService(
            self.store, self.responder, self.settings, self.memory
        )
        self.diary = DiaryService(self.store, self.settings, self.memory)

    def session(self, words, *, close=True, registry="phone"):
        self.number += 1
        sid = self.chat.create(
            "user", {"request_id": f"create-{self.number}", "registry_id": registry}
        )["session_id"]
        for i, text in enumerate(words):
            self.chat.turn(
                "user",
                sid,
                {
                    "expected_revision": i,
                    "message": payload(text),
                    "memory_entity_refs": [],
                },
            )
        if close:
            self.chat.close(
                "user", sid, {"request_id": "close", "expected_revision": len(words)}
            )
        return sid

    def recall(self, query, registry="phone"):
        self.session([query], close=False, registry=registry)
        return [
            s["masked_text"]
            for s in self.responder.respond.call_args.kwargs["memories"]
        ]

    def test_interrupted_implicit_correction(self):
        original = "월요일에 도서관에서 시집을 빌렸어."
        separate = "돌아오는 길에 붕어빵을 두 개 샀어."
        corrected = "아, 달력을 보니까 화요일이었네."
        self.session([original, separate, corrected])
        self.assertEqual(
            self.recall("지난번 도서관에서 시집을 빌린 요일은?"), [original, corrected]
        )
        self.assertEqual(self.recall("지난번 붕어빵은 몇 개였지?"), [separate])

    def test_recall_keeps_following_qualifier_below_similarity_threshold(self):
        original = "발표 때 자신감이 있었어."
        qualifier = "아직 실제로 한 것은 아니고 리허설에서 느낀 거야."
        self.session([original, qualifier])
        self.assertEqual(self.recall("지난 발표를 기억해?"), [original, qualifier])
        self.assertEqual(self.recall("지난 발표를 기억해?", registry="other"), [])

    def test_schedule_cancellation_after_an_unrelated_event(self):
        plan = "발표는 금요일에 하기로 했어."
        cancel = "아까 말한 일정은 취소했어."
        self.session([plan, "간식으로 사과를 먹었어.", cancel])
        self.assertEqual(self.recall("지난 발표 일정을 기억해?"), [plan, cancel])

    def test_unpermitted_qualifier_suppresses_original(self):
        self.session(
            ["발표 때 자신감이 있었어.", "다만 [PERSON_001] 앞에서 연습한 거야."]
        )
        self.assertEqual(self.recall("지난 발표를 기억해?"), [])

    def test_indivisible_diary_unit_must_fit_in_full_before_indexing(self):
        for size in [5999, 6000, 6001]:
            text = "발표 " + "가" * (size - 3)
            rows = [
                {
                    "source_kind": "confirmed_diary",
                    "source_id": key,
                    "masked_text": part,
                }
                for key, part in diary_units("original", text)
            ]
            self.assertEqual(rows[0]["masked_text"], text)
            self.assertEqual(bool(ConversationMemory.chunks(rows)), size <= 6000)
        quoted = (
            "민수는 “" + "가" * 6000 + "라고 썼다 다음 날 발표를 연습했다”라고 말했다."
        )
        self.assertEqual(list(diary_units("original", quoted)), [("original", quoted)])

    def test_long_edited_diary_retrieves_complete_evidence_only(self):
        original = "발표 준비를 했다."
        sid = self.session([original], close=False)
        d = self.diary.execute(
            "user", sid, "draft", {"request_id": "draft", "expected_revision": 1}
        )
        kept = "다음 날 발표를 연습했다. 하지만 아직 무대에 서지는 않았다."
        # No sentence punctuation between the long first event and the next day.
        edit = payload("가" * 6001 + "라고 썼다 " + kept)
        e = self.diary.execute(
            "user",
            sid,
            "edit_draft",
            {
                "request_id": edit["request_id"],
                "draft_id": d["draft_id"],
                "expected_draft_revision": d["draft_revision"],
                "message": edit,
            },
        )
        self.diary.execute(
            "user",
            sid,
            "confirm_diary",
            {
                "request_id": "confirm",
                "confirmed": True,
                "draft_id": d["draft_id"],
                "expected_draft_revision": e["draft_revision"],
                "reviewed_source_ids": d["source_request_ids"],
            },
        )
        self.chat.close("user", sid, {"request_id": "close", "expected_revision": 1})
        self.restart()
        self.assertEqual(self.recall("지난 발표를 기억해?"), [kept])

    def test_multiple_revisions_still_return_latest(self):
        rows = [
            "도서관에서 네 권을 빌렸어.",
            "정정할게. 도서관에서 세 권을 빌렸어.",
            "정정할게. 도서관에서 두 권을 빌렸어.",
            "정정할게. 도서관에서 한 권을 빌렸어.",
        ]
        self.session(rows)
        result = self.recall("지난번 도서관에서 몇 권을 빌렸지?")
        self.assertEqual(result[-1], rows[-1])

    def test_durable_refusal_survives_restart_and_allows_reversal(self):
        fact = "도예 수업에서 접시를 빚었어."
        self.session([fact])
        self.session(["앞으로 지난 도예 수업 이야기는 꺼내지 마."])
        self.restart()
        self.assertEqual(self.recall("지난 도예 수업에서 뭘 빚었지?"), [])
        self.session(["앞으로 지난 도예 수업 이야기는 다시 참고해도 돼."])
        self.assertEqual(self.recall("지난 도예 수업에서 뭘 빚었지?"), [fact])

    def test_control_and_fact_keep_evidence_with_mobile_punctuation(self):
        for separator in (". ", ", ", " "):
            sid = self.session(
                [
                    "지난 도예 수업 이야기는 꺼내지 마"
                    + separator
                    + "오늘은 식탁을 닦았어."
                ],
                close=False,
            )
            with patch(
                "conversation.diary.ConversationResponder.compose_diary",
                return_value="식탁을 닦았다.",
            ) as writer:
                self.diary.execute(
                    "user",
                    sid,
                    "generate_diary",
                    {"request_id": "write", "expected_revision": 1},
                )
            self.assertEqual(
                [r["text"] for r in writer.call_args.args[0]], ["오늘은 식탁을 닦았어."]
            )

    def test_a_question_cannot_become_a_fact_after_close(self):
        self.session(["지난번에 내가 도서관에 빨간 우산을 놓고 왔었나?"])
        self.assertFalse(self.recall("지난번 도서관에 놓고 온 물건이 뭐였지?"))

    def test_question_before_fact_does_not_enter_future_evidence(self):
        self.session(["지난번에 빨간 우산을 놓고 왔었나? 오늘은 열쇠를 찾았어."])
        self.assertEqual(
            [r["masked_text"] for r in self.store.memory_sources("user", "phone")],
            ["오늘은 열쇠를 찾았어."],
        )

    def test_same_unit_does_not_link_conflicting_explicit_people(self):
        rows = [
            {
                "source_id": "a",
                "session_id": "s",
                "turn_index": 1,
                "masked_text": "[PERSON_001]은 월요일에 부산으로 갔어.",
            },
            {
                "source_id": "b",
                "session_id": "s",
                "turn_index": 2,
                "masked_text": "다시 보니 [PERSON_002]는 화요일에 부산으로 갔네.",
            },
        ]
        self.assertEqual(correction_groups(rows)["b"], ["b"])

    def test_legacy_registry_rebuild_skips_excluded_sessions(self):
        self.session(["앞으로 지난 도예 수업 이야기는 꺼내지 마."])
        sid = self.session(["앞으로 지난 수영 대회 이야기는 꺼내지 마."])
        self.store.exclude_memory("user", sid)
        # Simulate the schema of an installation predating preference persistence.
        with self.store.transaction(write=True) as db:
            db.execute("DROP TABLE conversation_memory_preferences")
        for _ in range(2):
            self.store = ConversationStore(self.store.path)
            _, rules = self.store.catalog_state("user", "phone")
            self.assertEqual(len(rules), 1)
            self.assertIn("도예", rules[0][1].topics)

    def test_other_active_session_requires_new_epoch_after_durable_optout(self):
        sid = self.session(["오늘은 비가 왔어."], close=False)
        self.session(["앞으로 지난 도예 수업 이야기는 꺼내지 마."])
        with self.assertRaises(PrivacyError) as error:
            self.chat.turn(
                "user", sid, {"expected_revision": 1, "message": payload("안녕")}
            )
        self.assertEqual(
            error.exception.code, "conversation_memory_changed_start_new_session"
        )

    def test_timeout_upper_bound_at_identical_clock_ticks(self):
        clock = 8.002
        self.assertGreater(clock + 120 - clock, 120)
        responder = ConversationResponder(
            ConversationSettings(
                database=self.store.path,
                server_token="x" * 16,
                provider="bedrock",
                timeout_seconds=120,
            )
        )
        with (
            patch("conversation.responder.time.monotonic", return_value=clock),
            patch(
                "conversation.responder.converse",
                return_value='{"reply":"네.","action":"respond"}',
            ) as call,
        ):
            responder.respond([], "안녕", set())
        self.assertEqual(call.call_args.args[0].timeout_seconds, 120)

    def test_contrast_does_not_attach_to_unrelated_event(self):
        lunch = "점심에 식당에서 된장찌개를 먹었어."
        self.session([lunch, "퇴근길에는 택시가 아니라 버스를 탔어."])
        self.assertEqual(self.recall("지난번 점심에 식당에서 뭘 먹었지?"), [lunch])

    def test_ambiguous_date_does_not_revive_either_original(self):
        self.session(
            [
                "월요일에 시집을 샀어.",
                "토요일에 안경을 찾았어.",
                "정정할게. 화요일이었어.",
            ]
        )
        self.assertFalse(self.recall("지난번에 시집 산 요일은?"))

    def test_confirmed_diary_minimizes_evidence_and_survives_restart(self):
        public = "전시장에서 청자 꽃병을 봤다."
        private = "저녁에는 동생과 생활비 문제로 다퉜다."
        sid = self.session([public, private], close=False)
        draft = self.diary.execute(
            "user", sid, "draft", {"request_id": "draft", "expected_revision": 2}
        )
        self.diary.execute(
            "user",
            sid,
            "confirm_diary",
            {
                "request_id": "confirm",
                "draft_id": draft["draft_id"],
                "expected_draft_revision": draft["draft_revision"],
                "confirmed": True,
                "reviewed_source_ids": draft["source_request_ids"],
            },
        )
        self.chat.close("user", sid, {"request_id": "close", "expected_revision": 2})
        self.restart()
        self.assertEqual(self.recall("지난 전시장에서 뭘 봤지?"), [public])

    def test_cached_view_invalidated_by_separate_store_writer(self):
        fact = "도예 수업에서 접시를 빚었어."
        sid = self.session([fact])
        query = "지난 도예 수업에서 뭘 빚었지?"
        self.assertEqual(self.recall(query), [fact])
        ConversationStore(self.store.path).exclude_memory("user", sid)
        self.assertFalse(self.recall(query))

    def test_temporary_and_quoted_controls_do_not_persist(self):
        fact = "도예 수업에서 접시를 빚었어."
        self.session([fact])
        self.session(
            [
                "이번 턴만 지난 도예 수업 이야기는 꺼내지 마.",
                "쪽지에 ‘앞으로 도예 수업 이야기는 꺼내지 마’라고 적혀 있었어.",
            ]
        )
        _, rules = self.store.catalog_state("user", "phone")
        self.assertEqual(rules, [])
        self.assertIn(fact, self.recall("지난 도예 수업에서 뭘 빚었지?"))

    def test_registry_preference_isolation(self):
        fact = "도예 수업에서 접시를 빚었어."
        self.session([fact], registry="other")
        self.session(["앞으로 지난 도예 수업 이야기는 꺼내지 마."])
        self.assertEqual(
            self.recall("지난 도예 수업에서 뭘 빚었지?", registry="other"), [fact]
        )

    def test_disable_recall_removes_indirect_echoes_from_assistant_context(self):
        self.session(["도예 수업에서 흙고래를 빚었어."])
        self.responder.respond.return_value = {
            "reply": "흙고래였어요.",
            "action": "respond",
        }
        sid = self.session(["지난 도예 수업에서 뭘 빚었지?"], close=False)
        with patch.object(self.memory, "retrieve", return_value=([], "empty")):
            for i, text in enumerate(["오늘은 수첩을 샀어.", "새 수첩이야."], 1):
                self.chat.turn(
                    "user",
                    sid,
                    {
                        "expected_revision": i,
                        "message": payload(text),
                        "memory_entity_refs": [],
                        "use_memory": i == 1,
                    },
                )
        history = self.responder.respond.call_args.args[0]
        self.assertTrue(history[0]["response"]["memory"]["sources"])
        self.assertFalse(history[1]["response"]["memory"]["sources"])
        self.assertFalse(any("흙고래" in t["reply"] for t in history))
        self.assertEqual(history[1]["payload"]["masked_text"], "오늘은 수첩을 샀어.")
