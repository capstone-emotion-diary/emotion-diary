"""서버의 종료된 마스킹 대화와 확정 일기를 검색한다. 벡터는 재생성 가능한 색인이다."""

import json
import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from privacy_memory.memory import unit_vector
from privmask.protocol import (
    TOKEN,
    PrivacyError,
    canonical_json,
    fingerprint,
    tokens_in,
)

from .context import active_people, current_topic, retrieval_query
from .controls import memory_allowed, memory_rules, wrapping_up

STOP_WORDS = {
    "오늘",
    "내일",
    "다시",
    "조금",
    "그냥",
    "친구",
    "기분",
    "그때",
    "나는",
    "너무",
    "정말",
    "있어",
    "했어",
}


def terms(text):
    words = re.findall(r"[가-힣]{2,}|[a-zA-Z0-9]{3,}", TOKEN.sub(" ", text).lower())
    return {
        re.sub(r"(?:에게|에서|으로|은|는|이|가|을|를)$", "", w)
        for w in words
        if w not in STOP_WORDS
    }


def related_entities(current, previous):
    current_people = {t for t in current if t.startswith("[PERSON_")}
    previous_people = {t for t in previous if t.startswith("[PERSON_")}
    if current_people and previous_people:
        # 같은 기관·연락처가 서로 다른 인물의 일치를 대신하지 못하게 한다.
        return bool(current_people & previous_people)
    return not (current and previous and not current & previous)


class SQLiteVectorIndex:
    def __init__(self, path):
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS memory_vectors(
                model_id TEXT NOT NULL,chunk_id TEXT NOT NULL,embedding TEXT NOT NULL,
                PRIMARY KEY(model_id,chunk_id))""")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, model_id, ids):
        with self.connect() as db:
            result = {}
            ids = sorted(ids)
            for start in range(0, len(ids), 900):
                batch = ids[start : start + 900]
                placeholders = ",".join("?" for _ in batch)
                result.update(
                    {
                        i: json.loads(v)
                        for i, v in db.execute(
                            f"SELECT chunk_id,embedding FROM memory_vectors WHERE model_id=? AND chunk_id IN ({placeholders})",
                            (model_id, *batch),
                        )
                    }
                )
            return result

    def put(self, model_id, values):
        with self.connect() as db:
            db.executemany(
                "INSERT OR REPLACE INTO memory_vectors VALUES (?,?,?)",
                [(model_id, i, canonical_json(v)) for i, v in values.items()],
            )

    def nearest(self, model_id, query, vectors, limit):
        return sorted(
            (
                (sum(a * b for a, b in zip(query, v, strict=True)), i)
                for i, v in vectors.items()
            ),
            reverse=True,
        )[:limit]

    def delete(self, ids):
        with self.connect() as db:
            db.executemany(
                "DELETE FROM memory_vectors WHERE chunk_id=?", [(i,) for i in ids]
            )


class PostgresVectorIndex:
    def __init__(self, dsn):
        import psycopg

        self.psycopg = psycopg
        self.dsn = dsn
        with self.connect() as db:
            db.execute("CREATE EXTENSION IF NOT EXISTS vector")
            db.execute("""CREATE TABLE IF NOT EXISTS diary_memory_vectors(
                model_id TEXT NOT NULL,chunk_id TEXT NOT NULL,embedding vector NOT NULL,
                PRIMARY KEY(model_id,chunk_id))""")

    def connect(self):
        return self.psycopg.connect(
            self.dsn, connect_timeout=3, options="-c statement_timeout=3000"
        )

    def get(self, model_id, ids):
        if not ids:
            return {}
        with self.connect() as db:
            return {
                i: json.loads(v)
                for i, v in db.execute(
                    "SELECT chunk_id,embedding::text FROM diary_memory_vectors WHERE model_id=%s AND chunk_id=ANY(%s)",
                    (model_id, sorted(ids)),
                )
            }

    def put(self, model_id, values):
        with self.connect() as db, db.cursor() as cur:
            cur.executemany(
                """INSERT INTO diary_memory_vectors VALUES (%s,%s,%s::vector)
                ON CONFLICT(model_id,chunk_id) DO UPDATE SET embedding=excluded.embedding""",
                [(model_id, i, canonical_json(v)) for i, v in values.items()],
            )

    def nearest(self, model_id, query, vectors, limit):
        if not vectors:
            return []
        with self.connect() as db:
            return list(
                db.execute(
                    """SELECT 1-(embedding <=> %s::vector),chunk_id
                FROM diary_memory_vectors WHERE model_id=%s AND chunk_id=ANY(%s)
                ORDER BY embedding <=> %s::vector,chunk_id LIMIT %s""",
                    (
                        canonical_json(query),
                        model_id,
                        sorted(vectors),
                        canonical_json(query),
                        limit,
                    ),
                )
            )

    def delete(self, ids):
        with self.connect() as db:
            db.execute(
                "DELETE FROM diary_memory_vectors WHERE chunk_id=ANY(%s)",
                (sorted(ids),),
            )


class ConversationMemory:
    def __init__(self, store, embedder, index, *, min_similarity=0.84):
        self.store = store
        self.embedder = embedder
        self.index = index
        self.min_similarity = min_similarity
        self._lock = threading.Lock()

    @staticmethod
    def chunks(sources):
        # 임베딩은 토큰 창을 사용하되 모델에 전달할 사용자 근거는 통째로 보존한다.
        return {
            fingerprint([s["source_id"], s["masked_text"]]): dict(s) for s in sources
        }

    def retrieve(self, scope, registry_id, text, turns, permitted):
        if not registry_id:
            return [], "no_registry"
        query_text = retrieval_query(text, turns)
        if query_text is None:
            return [], "empty"
        if wrapping_up(text):
            return [], "paused"
        rules = memory_rules(turns, text)
        with self._lock:
            sources = self.store.memory_sources(scope, registry_id)
            permitted_sources = [s for s in sources if memory_allowed(s, rules)]
            if sources and not permitted_sources:
                return [], "paused"
            corrections = {
                r["session_id"]
                for r in sources
                if any(
                    w in r["masked_text"]
                    for w in ("정정", "아니라", "잘못 말", "실수로 말")
                )
            }
            current_refs = active_people(text, turns) or tokens_in(current_topic(text))
            # 복원할 수 없는 인물이 포함된 기억은 모델에 보내지 않는다.
            chunks = {
                i: c
                for i, c in self.chunks(permitted_sources).items()
                if tokens_in(c["masked_text"]) <= permitted
                and set(c.get("context_people", [])) <= permitted
                and (
                    c["session_id"] not in corrections
                    or c.get("memory_revision", 0) > 0
                )
                and related_entities(
                    current_refs,
                    set(c.get("context_people", [])) or tokens_in(c["masked_text"]),
                )
                and (
                    not current_refs
                    or not c.get("context_people")
                    or set(c["context_people"]) <= current_refs
                )
            }
            if not chunks:
                return [], "empty"
            model_id = self.embedder.identity
            vectors = self.index.get(model_id, set(chunks))
            missing = {}
            for i, chunk in chunks.items():
                if i not in vectors:
                    try:
                        missing[i] = unit_vector(
                            self.embedder.embed(chunk["masked_text"])
                        )
                    except PrivacyError as exc:
                        if exc.code != "embedding_input_too_long":
                            raise
                        # 긴 문장을 조용히 잘라 뜻을 바꾸지 않는다.
                        continue
            self.index.put(model_id, missing)
            vectors.update(missing)
            if not vectors:
                return [], "empty"
            # 최신 발언이 우선이며, 짧은 지시어는 최근 사용자 발언으로 보완한다.
            query = unit_vector(self.embedder.embed_query(query_text))
            if any(len(v) != len(query) for v in vectors.values()):
                raise PrivacyError("memory_embedding_contract_changed")
            dense = self.index.nearest(model_id, query, vectors, 20)
            query_terms = terms(query_text)
            # BM25의 한국어 분석기를 가정하지 않고 명시적으로 단어 겹침을 사용한다.
            lexical = sorted(
                (
                    (len(query_terms & terms(c["masked_text"])), i)
                    for i, c in chunks.items()
                    if i in vectors
                ),
                reverse=True,
            )
            lexical = [(score, i) for score, i in lexical if score]
            scores = {}
            for ranking in (dense, lexical[:20]):
                for rank, (_, i) in enumerate(ranking, 1):
                    scores[i] = scores.get(i, 0) + 1 / (60 + rank)
            similarity = dict((i, score) for score, i in dense)
            best_similarity = max(similarity.values(), default=-1)
            ranked = sorted(scores, key=lambda k: (-scores[k], k))
            neighbors = set()
            if ranked and re.search(r"지난|예전|그때|기억", text):
                anchor = chunks[ranked[0]]
                neighbors = {
                    i
                    for i in ranked
                    if chunks[i]["session_id"] == anchor["session_id"]
                    and abs(
                        chunks[i].get("turn_index", -10) - anchor.get("turn_index", 0)
                    )
                    == 1
                }
                # 직접 회상에서는 가장 관련된 발언의 인접 설명도 함께 보아 준비/조건을 잃지 않는다.
                ranked = [
                    ranked[0],
                    *[i for i in ranked if i in neighbors],
                    *[i for i in ranked[1:] if i not in neighbors],
                ]
            selected, seen, size = [], set(), 0
            for i in ranked:
                chunk = chunks[i]
                value = chunk["masked_text"]
                if similarity.get(i, -1) < self.min_similarity:
                    continue
                if (
                    i not in neighbors
                    and similarity.get(i, -1) < best_similarity - 0.03
                ):
                    continue
                # 과거에 모델에 전달했다는 이유로 재검색을 막지 않는다.
                # 사용자에게 같은 기억을 반복해서 말하지 않는 것은 응답 정책이다.
                if chunk["source_id"] in seen:
                    continue
                if size + len(value) > 6000:
                    continue
                selected.append(chunk)
                seen.add(chunk["source_id"])
                size += len(value)
                if len(selected) == 3:
                    break
            return selected, "provided" if selected else "empty"

    def index_session(self, scope, registry_id, session_id):
        """Precompute only this saved session; active sources remain unsearchable."""
        from .indexing import sync_vectors

        with self._lock:
            return sync_vectors(self, scope, registry_id, session_id)

    def exclude(self, scope, session_id):
        session, _ = self.store.snapshot(scope, session_id)
        chunks = self.chunks(
            [
                r
                for r in self.store.memory_sources(
                    scope, session["registry_id"], include_excluded=True
                )
                if r["session_id"] == session_id
            ]
        )
        result = self.store.exclude_memory(scope, session_id)
        self.index.delete(set(chunks))
        return result

    def delete_ids(self, ids):
        self.index.delete(ids)


def memory_context(records):
    return canonical_json(
        [
            {
                "source_id": r["source_id"],
                **({"source_kind": r["source_kind"]} if "source_kind" in r else {}),
                "recorded_at": r["recorded_at"],
                "masked_text": r["masked_text"],
                **(
                    {"context_people": r["context_people"]}
                    if r.get("context_people")
                    else {}
                ),
            }
            for r in records
        ]
    )


def configured_vector_index(settings):
    if settings.memory_postgres_dsn:
        return PostgresVectorIndex(settings.memory_postgres_dsn)
    if settings.memory_sqlite_binary:
        from .binary_cache import BinarySQLiteVectorIndex

        return BinarySQLiteVectorIndex(settings.database + ".vectors.binary.sqlite3")
    return SQLiteVectorIndex(settings.database + ".vectors.sqlite3")


class LazyConversationMemory:
    """검색 장애는 현재 대화로 전환하되 source 권한 검사는 우회하지 않는다."""

    def __init__(self, store, settings):
        self.store = store
        self.settings = settings
        self._memory = None
        self._lock = threading.Lock()

    def service(self):
        with self._lock:
            if self._memory is None:
                from privacy_memory.semantic import E5Embedder

                embedder = E5Embedder(
                    self.settings.memory_e5_directory,
                    windowed=True,
                    model_file=self.settings.memory_e5_file,
                )
                index = configured_vector_index(self.settings)
                self._memory = ConversationMemory(
                    self.store,
                    embedder,
                    index,
                    min_similarity=self.settings.memory_min_similarity,
                )
            return self._memory

    def retrieve(self, scope, registry_id, text, turns, permitted):
        if not registry_id:
            return [], "no_registry"
        if retrieval_query(text, turns) is None:
            return [], "empty"
        if wrapping_up(text):
            return [], "paused"
        if self._memory is None and not self.store.memory_sources(scope, registry_id):
            return [], "empty"
        try:
            return self.service().retrieve(scope, registry_id, text, turns, permitted)
        except (ImportError, OSError, PrivacyError, sqlite3.Error):
            return [], "unavailable"
        except Exception as exc:
            if type(exc).__module__.startswith("psycopg"):
                return [], "unavailable"
            raise

    def index_session(self, scope, registry_id, session_id):
        return self.service().index_session(scope, registry_id, session_id)

    def delete_ids(self, ids):
        index = configured_vector_index(self.settings)
        index.delete(ids)

    def exclude(self, scope, session_id):
        session, _ = self.store.snapshot(scope, session_id)
        ids = set(
            ConversationMemory.chunks(
                [
                    r
                    for r in self.store.memory_sources(
                        scope, session["registry_id"], include_excluded=True
                    )
                    if r["session_id"] == session_id
                ]
            )
        )
        result = self.store.exclude_memory(scope, session_id)
        try:
            index = configured_vector_index(self.settings)
            index.delete(ids)
        except Exception as exc:
            if not isinstance(exc, (ImportError, OSError, sqlite3.Error)) and not type(
                exc
            ).__module__.startswith("psycopg"):
                raise
            # 논리적 제외는 완료된다. 물리 색인 정리는 재구축 시 다시 수행해야 한다.
            result["index_cleanup_pending"] = True
        return result
