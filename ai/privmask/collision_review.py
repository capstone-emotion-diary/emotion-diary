"""확인된 동명이인과 지칭이 겹치면 사용자의 선택까지 토큰 발급을 보류한다."""

from collections import defaultdict

from .linking import ContextResolver
from .protocol import fingerprint
from .retrieval import alias_key


def collision_holds(registry, spans):
    """Inputs are confirmed profiles from this user and detector output before linking."""
    names = defaultdict(set)
    for entity in registry:
        if entity["type"] in ("PERSON", "ORGANIZATION"):
            for spelling in [entity["canonical"], *entity.get("aliases", [])]:
                names[(entity["type"], alias_key(spelling))].add(entity["key"])
    return {
        (span["start"], span["end"], span["type"])
        for span in spans
        if len(names.get((span["type"], alias_key(span["surface"])), ())) >= 2
    }


def confirmed_profiles(store, scope):
    rows = store.db.execute(
        """SELECT e.entity_id, e.type, e.canonical, a.surface
           FROM entities e LEFT JOIN aliases a
             ON e.scope=a.scope AND e.entity_id=a.entity_id AND a.source='user_confirmed'
           WHERE e.scope=? AND e.status='confirmed' AND e.type IN ('PERSON','ORGANIZATION')""",
        (scope,),
    )
    profiles = {}
    for row in rows:
        profile = profiles.setdefault(
            row["entity_id"],
            {
                "key": row["entity_id"],
                "type": row["type"],
                "canonical": row["canonical"],
                "aliases": [],
            },
        )
        if row["surface"] is not None:
            profile["aliases"].append(row["surface"])
    return profiles.values()


class CollisionReviewResolver(ContextResolver):
    def __init__(self, retriever, judge):
        super().__init__(retriever, judge)
        self.identity = fingerprint(
            ["confirmed-typed-collision-review-v1", self.identity]
        )

    def resolve(self, text, mentions, store, scope, session_id):
        plans, details = super().resolve(text, mentions, store, scope, session_id)
        if not plans:
            return plans, details
        direct = collision_holds(
            confirmed_profiles(store, scope), [m.to_dict() for m in mentions]
        )
        blocked = set()
        reviewed = {"collisions": [], "dependent": []}
        for mention in mentions:
            mid = mention.mention_id
            if mid not in plans:
                continue
            prior = plans[mid]
            antecedent = prior.get("antecedent_id")
            if (mention.start, mention.end, mention.type) in direct:
                reason, category = "confirmed_typed_alias_collision", "collisions"
            elif antecedent in blocked:
                # An explicit reference cannot use a target whose identity is now pending.
                reason, category = "pending_collision_antecedent", "dependent"
            else:
                continue
            reviewed[category].append(mid)
            blocked.add(mid)
            plans[mid] = {
                "action": None,
                "entity_id": None,
                "basis": reason,
                "evidence": prior.get("evidence", ""),
                "antecedent_id": antecedent,
            }
        details["collision_review"] = reviewed
        return plans, details
