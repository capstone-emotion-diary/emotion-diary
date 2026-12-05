"""서버의 종료된 마스킹 대화와 확정 일기를 검색한다. 벡터는 재생성 가능한 색인이다."""

import json
import re
import sqlite3
import threading
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path

from privacy_memory.memory import unit_vector
from privmask.protocol import (
    TOKEN,
    PrivacyError,
    canonical_json,
    fingerprint,
    tokens_in,
)

from .context import (
    active_people,
    canonical_people,
    current_topic,
    person_aliases,
    retrieval_query,
    topic_overlap,
)
from .controls import (
    memory_allowed,
    memory_rules,
    narrative_text,
    rule_for,
    wrapping_up,
)
from .evidence import MEMORY_CHAR_BUDGET, asks_for_recall, correction_groups
from .indexing import saved_chunk_ids
from .store import ConversationStore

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


@dataclass
class SearchCatalog:
    version: int | None
    chunks: dict
    corrections: dict
    lexical_terms: dict
    view_key: tuple | None = None
    view: tuple | None = None


class ConversationMemory:
    def __init__(self, store, embedder, index, *, min_similarity=0.84):
        self.store = store
        self.embedder = embedder
        self.index = index
        self.min_similarity = min_similarity
        self._lock = threading.Lock()
        self._catalogs = OrderedDict()

    def _prepare_catalog(self, scope, registry_id, version):
        key = (scope, registry_id, self.embedder.identity)
        cached = self._catalogs.get(key)
        if version is not None and cached is not None and cached.version == version:
            self._catalogs.move_to_end(key)
            return cached
        sources = self.store.memory_sources(scope, registry_id)
        chunks = self.chunks(sources)
        catalog = SearchCatalog(
            version,
            chunks,
            correction_groups(sources),
            {i: terms(row["masked_text"]) for i, row in chunks.items()},
        )
        self._catalogs[key] = catalog
        self._catalogs.move_to_end(key)
        if len(self._catalogs) > 4:
            self._catalogs.popitem(last=False)
        return catalog

    def _eligible_vectors(self, catalog, rules, current_refs, permitted):
        key = tuple(rules), frozenset(current_refs), frozenset(permitted)
        if key == catalog.view_key:
            return catalog.view
        all_chunks = catalog.chunks
        allowed = {i: c for i, c in all_chunks.items() if memory_allowed(c, rules)}
        chunks = {}
        for i, chunk in allowed.items():
            refs = tokens_in(chunk["masked_text"])
            persons = set(chunk.get("context_people", []))
            if (
                (refs | persons | set(chunk.get("required_tokens", ()))) <= permitted
                and related_entities(current_refs, persons or refs)
                and (not current_refs or persons <= current_refs)
            ):
                chunks[i] = chunk
        model_id = self.embedder.identity
        vectors = self.index.get(model_id, set(chunks)) if chunks else {}
        missing = {}
        for i in chunks.keys() - vectors.keys():
            try:
                missing[i] = unit_vector(self.embedder.embed(chunks[i]["masked_text"]))
            except PrivacyError as exc:
                if exc.code != "embedding_input_too_long":
                    raise
        if missing:
            self.index.put(model_id, missing)
            vectors.update(missing)
        matrix = None
        if vectors and isinstance(self.index, SQLiteVectorIndex):
            try:
                import numpy as np
            except ImportError:
                pass
            else:
                if len({len(v) for v in vectors.values()}) != 1:
                    raise PrivacyError("memory_embedding_contract_changed")
                matrix = np.asarray(list(vectors.values()), dtype="float64")
        catalog.view_key = key
        catalog.view = (
            chunks,
            vectors,
            matrix,
            ("paused" if all_chunks and not allowed else "empty"),
        )
        return catalog.view

    @staticmethod
    def chunks(sources):
        # 임베딩은 토큰 창을 사용하되 모델에 전달할 사용자 근거는 통째로 보존한다.
        return {
            fingerprint([s["source_id"], s["masked_text"]]): dict(s)
            for s in sources
            if s.get("source_kind") != "confirmed_diary"
            or len(s["masked_text"]) <= MEMORY_CHAR_BUDGET
        }

    def retrieve(self, scope, registry_id, text, turns, permitted, person_groups=()):
        if not registry_id:
            return [], "no_registry"
        rule = rule_for(text)
        narrative = narrative_text(text) if rule and not rule.allow else text
        if not narrative:
            return [], "paused"
        query_text = retrieval_query(narrative, turns)
        if query_text is None:
            return [], "empty"
        if wrapping_up(text):
            return [], "paused"
        with self._lock:
            version, persisted = (
                self.store.catalog_state(scope, registry_id)
                if isinstance(self.store, ConversationStore)
                else (None, [])
            )
            catalog = self._prepare_catalog(scope, registry_id, version)
            groups, lexical_terms = catalog.corrections, catalog.lexical_terms
            rules = memory_rules(turns, text, persisted)
            current_refs = active_people(narrative, turns) or tokens_in(
                current_topic(narrative)
            )
            aliases = person_aliases(person_groups)
            for group in person_groups:
                if current_refs.intersection(group):
                    current_refs = current_refs.union(group)
                members = frozenset(group)
                rules = [
                    replace(rule, persons=rule.persons | members)
                    if rule.persons & members
                    else rule
                    for rule in rules
                ]
            # 복원할 수 없는 인물이 포함된 기억은 모델에 보내지 않는다.
            chunks, vectors, matrix, empty_status = self._eligible_vectors(
                catalog, rules, current_refs, permitted
            )
            if not vectors:
                return [], empty_status
            # 최신 발언이 우선이며, 짧은 지시어는 최근 사용자 발언으로 보완한다.
            query = unit_vector(self.embedder.embed_query(query_text))
        if len(next(iter(vectors.values()))) != len(query):
            raise PrivacyError("memory_embedding_contract_changed")
        if matrix is None:
            dense = self.index.nearest(self.embedder.identity, query, vectors, 20)
        else:
            import numpy as np

            distances = np.einsum("ij,j->i", matrix, query)
            dense = sorted(zip(distances.tolist(), vectors, strict=True), reverse=True)[
                :20
            ]
        query_terms = terms(query_text)
        # BM25의 한국어 분석기를 가정하지 않고 명시적으로 단어 겹침을 사용한다.
        lexical = sorted(
            ((len(query_terms & lexical_terms[i]), i) for i in vectors),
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
        recall = asks_for_recall(narrative)
        by_source = {chunks[i]["source_id"]: chunks[i] for i in vectors}

        def proactive_candidate(i):
            chunk = chunks[i]
            chain = groups.get(chunk["source_id"])
            if chain:
                latest = by_source.get(chain[-1])
                if not latest or not topic_overlap(
                    narrative, latest["masked_text"].rsplit("아니라", 1)[-1]
                ):
                    return False
            return similarity[i] >= max(self.min_similarity, 0.89) and (
                topic_overlap(narrative, chunk["masked_text"]) or similarity[i] >= 0.95
            )

        # Proactive references need stronger evidence than answering a recall request.
        # A distinctive paraphrase can still qualify without matching surface words.
        ranked = [
            i
            for i in ranked
            if similarity.get(i, -1) >= self.min_similarity
            and (recall or proactive_candidate(i))
        ]
        neighbors = set()
        if ranked and recall:
            anchor = chunks[ranked[0]]
            neighbors = {
                i
                for i in ranked
                if chunks[i]["session_id"] == anchor["session_id"]
                and topic_overlap(anchor["masked_text"], chunks[i]["masked_text"])
                and abs(chunks[i].get("turn_index", -10) - anchor.get("turn_index", 0))
                == 1
            }
            # 직접 회상에서는 가장 관련된 발언의 인접 설명도 함께 보아 준비/조건을 잃지 않는다.
            ranked = [
                ranked[0],
                *[i for i in ranked if i in neighbors],
                *[i for i in ranked[1:] if i not in neighbors],
            ]
        selected, seen, size, events = [], set(), 0, 0
        for i in ranked:
            chunk = chunks[i]
            if i not in neighbors and similarity.get(i, -1) < best_similarity - 0.03:
                continue
            # 과거에 모델에 전달했다는 이유로 재검색을 막지 않는다.
            # 사용자에게 같은 기억을 반복해서 말하지 않는 것은 응답 정책이다.
            if chunk["source_id"] in seen:
                continue
            keys = groups.get(chunk["source_id"], [chunk["source_id"]])
            if not keys or not all(k in by_source for k in keys):
                continue
            evidence = [by_source[k] for k in keys if k not in seen]
            length = sum(len(r["masked_text"]) for r in evidence)
            if size + length > MEMORY_CHAR_BUDGET:
                continue
            if (
                selected
                and i not in neighbors
                and not topic_overlap(query_text, chunk["masked_text"])
            ):
                continue
            selected.extend(evidence)
            seen.update(keys)
            size += length
            events += 1
            if not recall or events == 3:
                break
        if aliases:
            # Present a common identity to the responder without rewriting any stored evidence.
            selected = [
                {
                    **row,
                    "masked_text": canonical_people(row["masked_text"], aliases),
                    "context_people": sorted(
                        {aliases.get(t, t) for t in row.get("context_people", [])}
                    ),
                }
                for row in selected
            ]
        return selected, "provided" if selected else "empty"

    def index_session(self, scope, registry_id, session_id):
        """Precompute only this saved session; active sources remain unsearchable."""
        from .indexing import sync_vectors

        with self._lock:
            total = sync_vectors(self, scope, registry_id, session_id)
            if isinstance(self.store, ConversationStore):
                version, _ = self.store.catalog_state(scope, registry_id)
                self._prepare_catalog(scope, registry_id, version)
            return total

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
        self.delete_ids(
            set(chunks)
            | saved_chunk_ids(self.store, scope, session["registry_id"], session_id)
        )
        return result

    def delete_ids(self, ids):
        with self._lock:
            self._catalogs.clear()
            self.index.delete(ids)


def memory_context(records):
    return canonical_json(
        [
            {
                "source_id": r["source_id"],
                **({"source_kind": r["source_kind"]} if "source_kind" in r else {}),
                "recorded_at": r["recorded_at"],
                **({"turn_index": r["turn_index"]} if "turn_index" in r else {}),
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
                    device=self.settings.memory_e5_device,
                )
                index = configured_vector_index(self.settings)
                self._memory = ConversationMemory(
                    self.store,
                    embedder,
                    index,
                    min_similarity=self.settings.memory_min_similarity,
                )
            return self._memory

    def retrieve(self, scope, registry_id, text, turns, permitted, person_groups=()):
        if not registry_id:
            return [], "no_registry"
        if retrieval_query(text, turns) is None:
            return [], "empty"
        if wrapping_up(text):
            return [], "paused"
        if self._memory is None and not self.store.memory_sources(scope, registry_id):
            return [], "empty"
        try:
            return self.service().retrieve(
                scope, registry_id, text, turns, permitted, person_groups
            )
        except (ImportError, OSError, PrivacyError, sqlite3.Error):
            return [], "unavailable"
        except Exception as exc:
            if type(exc).__module__.startswith(("psycopg", "onnxruntime.")):
                return [], "unavailable"
            raise

    def index_session(self, scope, registry_id, session_id):
        return self.service().index_session(scope, registry_id, session_id)

    def delete_ids(self, ids):
        if self._memory is not None:
            return self._memory.delete_ids(ids)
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
            self.delete_ids(
                ids
                | saved_chunk_ids(self.store, scope, session["registry_id"], session_id)
            )
        except Exception as exc:
            if not isinstance(exc, (ImportError, OSError, sqlite3.Error)) and not type(
                exc
            ).__module__.startswith("psycopg"):
                raise
            # 논리적 제외는 완료된다. 물리 색인 정리는 재구축 시 다시 수행해야 한다.
            result["index_cleanup_pending"] = True
        return result
