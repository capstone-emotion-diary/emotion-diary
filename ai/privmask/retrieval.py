"""첨부 alias-linker의 E5 검색·캐시를 기존 로컬 대상 메모리에 통합한다."""

import json
import math
import unicodedata

from .protocol import PrivacyError, fingerprint


def alias_key(value):
    # 조사·성이름을 추측해서 지우지 않는다. 원문 span은 별도로 유지한다.
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def unit_vector(vector):
    if (
        not isinstance(vector, list)
        or not 1 <= len(vector) <= 8192
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in vector)
    ):
        raise PrivacyError("invalid_link_embedding", stage="identity")
    norm = math.sqrt(sum(v * v for v in vector))
    if not norm or not math.isfinite(norm):
        raise PrivacyError("invalid_link_embedding", stage="identity")
    if abs(norm - 1.0) < 1e-12:
        return vector
    return [v / norm for v in vector]


class CandidateRetriever:
    """벡터 유사도 상위 N개와 확인된 이름 후보를 N개 예산 안에서 제공한다.

    embedder 계약: identity, embed(text), embed_query(text).
    Android에서도 같은 passage/query 접두사·pooling·정규화를 구현해야 한다.
    """

    def __init__(self, embedder, top_k=5):
        if type(top_k) is not int or not 1 <= top_k <= 10:
            raise PrivacyError("invalid_link_top_k", stage="identity")
        if not isinstance(embedder.identity, str) or not embedder.identity:
            raise PrivacyError("invalid_link_embedder", stage="identity")
        self.embedder = embedder
        self.top_k = top_k
        self.identity = fingerprint(
            {"encoder": embedder.identity, "top_k": top_k, "retrieval": "alias-e5-v1"}
        )

    def _vector(self, store, scope, text, query=False):
        key = fingerprint([scope, self.embedder.identity, query, text])
        row = store.db.execute(
            "SELECT vector FROM link_vectors WHERE scope=? AND cache_key=?",
            (scope, key),
        ).fetchone()
        if row:
            return unit_vector(json.loads(row[0]))
        method = self.embedder.embed_query if query else self.embedder.embed
        vector = unit_vector(method(text))
        # 파생 캐시만 저장한다. 엔터티/별칭/판정은 finalize에서만 변경한다.
        store.db.execute(
            "INSERT OR REPLACE INTO link_vectors VALUES (?,?,?)",
            (scope, key, json.dumps(vector)),
        )
        return vector

    def search(self, store, scope, mention, context, session_id):
        from .linking import reference_surface

        profiles = store.link_profiles(
            scope,
            mention.type,
            session_id,
            "" if reference_surface(mention.surface) else context,
        )
        if not profiles:
            return {"candidates": [], "alias_overflow": False}
        query = f"이름: {mention.surface}. 문맥: {context}"
        q = self._vector(store, scope, query, query=True)
        ranked = []
        for profile in profiles:
            # context는 관찰된 문장이다. 모델이 생성한 인물 설명을 사실로 저장하지 않는다.
            document = (
                f"이름: {profile['canonical']}. 설명: {profile['label'][:80]}"
                f". 별칭: {' / '.join(profile['aliases'][:4])}"
            )
            similarities = []
            for excerpt in profile["contexts"] or [""]:
                v = self._vector(store, scope, f"{document}. 관찰 문맥: {excerpt}")
                if len(q) != len(v):
                    raise PrivacyError(
                        "link_embedding_dimension_changed", stage="identity"
                    )
                similarities.append(sum(a * b for a, b in zip(q, v)))
            exact = alias_key(mention.surface) in {
                alias_key(profile["canonical"]),
                *(alias_key(a) for a in profile["aliases"]),
            }
            ranked.append(
                {
                    **profile,
                    "semantic_similarity": max(similarities),
                    "alias_match": exact,
                }
            )
        ranked.sort(key=lambda p: (-p["semantic_similarity"], p["entity_id"]))
        # 이름 일치도 즉시 확정하지 않는다. 동명 후보를 생략해 유일하다고 오인하지 않는다.
        exact = [p for p in ranked if p["alias_match"]]
        rest = [p for p in ranked if not p["alias_match"]]
        return {
            "candidates": (exact + rest)[: self.top_k],
            "alias_overflow": len(exact) > self.top_k,
        }
