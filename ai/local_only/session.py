"""로컬 전용 대화 세션. 원문 대화와 일기는 이 기기의 파일에만 저장한다."""

import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from privmask.protocol import PrivacyError

VERSION = 1


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class LocalSession:
    """세션 하나를 JSON 파일 하나로 저장한다. 원자적 교체로 중간 상태를 남기지 않는다."""

    def __init__(self, path):
        self.path = Path(path)
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise PrivacyError("local_session_unreadable") from None
            if not isinstance(data, dict) or data.get("version") != VERSION:
                raise PrivacyError("local_session_unreadable")
        else:
            data = {
                "version": VERSION,
                "session_id": uuid.uuid4().hex,
                "created_at": now(),
                "model": None,
                "turns": [],
                "diary": None,
            }
        self.data = data

    @property
    def turns(self):
        return self.data["turns"]

    def history(self):
        """외부 모드 프롬프트 코드가 읽는 이력 형식으로 바꾼다.

        외부 모드의 필드 이름(masked_text)을 그대로 쓰지만, 로컬 모드에서는 원문이 들어간다.
        """
        return [
            {
                "request_id": turn["request_id"],
                "turn_index": turn["turn_index"],
                "payload": {"masked_text": turn["text"]},
                "reply": turn["reply"],
                "action": turn["action"],
            }
            for turn in self.turns
        ]

    def add_turn(self, text, result, metrics):
        self.turns.append(
            {
                "request_id": uuid.uuid4().hex,
                "turn_index": len(self.turns),
                "created_at": now(),
                "text": text,
                "reply": result["reply"],
                "action": result["action"],
                "metrics": metrics,
            }
        )

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_name(self.path.name + ".partial")
        partial.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(partial, self.path)


class LocalConversation:
    """대화 한 턴과 일기 생성을 로컬 응답기로 처리하고 측정값과 함께 저장한다."""

    def __init__(self, responder, session):
        self.responder = responder
        self.session = session
        session.data["model"] = responder.local.model_name

    def turn(self, text):
        limit = self.responder.local.max_message_chars
        if not isinstance(text, str) or not text.strip():
            raise PrivacyError("invalid_text", stage="request_validation")
        if len(text) > limit:
            raise PrivacyError(
                "conversation_message_too_long", stage="request_validation"
            )
        if self.session.data["diary"] is not None:
            raise PrivacyError("conversation_closed")
        started = time.perf_counter()
        result = self.responder.respond(self.session.history(), text, set())
        metrics = {
            "total_ms": round((time.perf_counter() - started) * 1000, 1),
            "calls": self.responder.calls,
        }
        self.session.add_turn(text, result, metrics)
        self.session.save()
        return result, metrics

    def diary(self):
        if not self.session.turns:
            raise PrivacyError("no_diary_material")
        # 외부 모드와 같이 사용자 발언만 시간순으로 일기 재료로 쓴다.
        sources = [{"text": turn["text"]} for turn in self.session.turns]
        started = time.perf_counter()
        text = self.responder.compose_diary(sources)
        metrics = {
            "total_ms": round((time.perf_counter() - started) * 1000, 1),
            "calls": self.responder.calls,
        }
        self.session.data["diary"] = {
            "created_at": now(),
            "text": text,
            "metrics": metrics,
        }
        self.session.save()
        return text, metrics
