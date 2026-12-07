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
    def __init__(
        self, retriever, judge, *, early_collision_review=False, review_people=True
    ):
        super().__init__(retriever, judge)
        self.early_collision_review = early_collision_review
        self.review_people = review_people
        # Existing request IDs replay the stored decision under the same policy.
        self.identity = fingerprint(
            ["confirmed-typed-collision-review-v1", self.identity]
            if review_people
            else ["organization-collision-review-v1", self.identity]
        )

    def _resolve_bundle(self, bundle, targets, candidates, store, scope):
        # Targets include registry hints and references. A second target may depend
        # on the judge's antecedent choice, so it always requires the normal path.
        reviewed_spans = [
            m for m in bundle["mentions"] if self.review_people or m["type"] != "PERSON"
        ]
        check_early = (
            self.early_collision_review
            and len(targets) == 1
            and (
                targets[0].source
                in {"combined", "local_ner_model", "model", "privacy_filter"}
            )
        )
        direct = None
        details = {}
        if check_early:
            direct = collision_holds(confirmed_profiles(store, scope), reviewed_spans)
        if direct:
            # The existing policy holds this target regardless of the judge's choice.
            # Keep model evidence empty. The actual span and review candidates persist.
            plans = {}
            details["early_collision_review"] = True
        else:
            plans, _ = super()._resolve_bundle(
                bundle, targets, candidates, store, scope
            )
        if direct is None:
            direct = collision_holds(confirmed_profiles(store, scope), reviewed_spans)
        blocked = set()
        reviewed = {"collisions": [], "dependent": []}
        for mention in targets:
            mid = mention.mention_id
            prior = plans.get(mid, {})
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
