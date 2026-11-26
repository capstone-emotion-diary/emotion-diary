"""Keep explicit, user-relative relationship assertions in local identity memory."""

import json
import re
import unicodedata

from .linking import reference_surface
from .relation_text import (
    canonical_relation,
    contains_relation,
    extract_relation,
    without_relation,
)


def _unique_named_target(db, scope, entity_id, surface):
    # Never use model-predicted aliases to authorize a profile write. In particular,
    # "예린" may be a unique registered alias yet match a second person's given name.
    surface = unicodedata.normalize("NFKC", surface).lower()
    forms = {surface}
    if re.fullmatch(r"[가-힣]{2,4}이", surface):
        forms.add(surface[:-1])
    rows = db.execute(
        """SELECT e.entity_id,e.canonical,a.surface FROM entities e
        LEFT JOIN aliases a ON a.scope=e.scope AND a.entity_id=e.entity_id
                           AND a.source='user_confirmed'
        WHERE e.scope=? AND e.type='PERSON'""",
        (scope,),
    )
    found = False
    for row in rows:
        canonical = unicodedata.normalize("NFKC", row["canonical"]).lower()
        alias = unicodedata.normalize("NFKC", row["surface"] or "").lower()
        if (
            canonical in forms
            or alias in forms
            or (re.fullmatch(r"[가-힣]{3}", canonical) and canonical[1:] in forms)
        ):
            if row["entity_id"] != entity_id:
                return False
            found = True
    return found


def _label(base, facts):
    # The untouched registration label is kept in the profile. Re-render it on
    # every change so restoring a relation does not lose other manual details.
    active = [fact["relation"] for fact in facts if fact["active"]]
    result = list(active)
    for part in re.split(r"[,;/·|\n]|\s+겸\s+", base):
        for fact in facts:
            if not fact["active"]:
                part = without_relation(part, fact["relation"])
        part = part.strip()
        if part and canonical_relation(part) not in active and part not in result:
            result.append(part)
    return " · ".join(result)


def _exclude(db, scope, request_id, mention_id):
    db.execute(
        "INSERT OR IGNORE INTO retired_link_observations VALUES (?,?,?)",
        (scope, request_id, mention_id),
    )


def record_relation(store, scope, entity, mention, text, request_id, manual, context):
    """Apply one finalized PERSON mention in the caller's transaction.

    context is None on routes which did not create a link observation. Old
    requests, snapshots, and original observations are never rewritten.
    """
    if mention["type"] != "PERSON":
        return False
    db = store.db
    eid = entity["entity_id"]
    mid = mention["mention_id"]
    row = db.execute(
        "SELECT base_label,facts FROM entity_relation_profiles WHERE scope=? AND entity_id=?",
        (scope, eid),
    ).fetchone()
    change = (
        None
        if reference_surface(mention["surface"])
        else extract_relation(text, mention["start"], mention["end"])
    )
    if not change and row is None:
        return False
    facts = json.loads(row["facts"]) if row else []
    changed = False
    if (
        change
        and not manual
        and not _unique_named_target(db, scope, eid, mention["surface"])
    ):
        if context is not None:
            _exclude(db, scope, request_id, mid)
        return False
    if change:
        old, new = change
        by_name = {fact["relation"]: fact for fact in facts}
        for name, active in ((old, False), (new, True)):
            if not name:
                continue
            previous = by_name.get(name)
            if previous and previous["active"] == active:
                continue
            if previous:
                facts.remove(previous)
            facts.insert(
                0,
                {
                    "relation": name,
                    "active": active,
                    "request_id": request_id,
                    "mention_id": mid,
                },
            )
            changed = True
        if changed:
            base = row["base_label"] if row else entity["label"]
            db.execute(
                """INSERT INTO entity_relation_profiles VALUES (?,?,?,?)
                ON CONFLICT(scope,entity_id) DO UPDATE SET facts=excluded.facts""",
                (scope, eid, base, json.dumps(facts, ensure_ascii=False)),
            )
            entity["label"] = _label(base, facts)
            db.execute(
                "UPDATE entities SET label=? WHERE scope=? AND entity_id=?",
                (entity["label"], scope, eid),
            )
        if old:
            # Do this once per retirement. Reads retain their previous vector
            # budget, and old excerpts stay retired even if the role returns.
            if changed:
                rows = db.execute(
                    """SELECT o.request_id,o.mention_id,o.context FROM link_observations o
                    LEFT JOIN retired_link_observations r USING(scope,request_id,mention_id)
                    WHERE o.scope=? AND o.entity_id=? AND r.mention_id IS NULL""",
                    (scope, eid),
                )
                retired = [
                    (scope, r["request_id"], r["mention_id"])
                    for r in rows
                    if contains_relation(r["context"], old)
                ]
                db.executemany(
                    "INSERT OR IGNORE INTO retired_link_observations VALUES (?,?,?)",
                    retired,
                )
            if context is not None:
                _exclude(db, scope, request_id, mid)
    if context and any(
        not fact["active"] and contains_relation(context, fact["relation"])
        for fact in facts
    ):
        _exclude(db, scope, request_id, mid)
    return changed
