"""트랜잭션으로 관리하는 로컬 대응표와 개인정보 치환 흐름."""

import json
import re
import sqlite3
import uuid
from collections import Counter
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from .detection import Mention, ReviewedDetector, normalize, rule_mentions
from .protocol import (
    MARKER,
    POLICY_VERSION,
    PREFIX,
    SCHEMA_VERSION,
    TOKEN,
    TYPES,
    PrivacyError,
    canonical_json,
    fingerprint,
    refs_for,
    tokens_in,
    valid_id,
    validate_payload,
)

EXPANDED_ALIAS = "confirmed_alias_expansion"


class LocalStore:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS revisions(scope TEXT PRIMARY KEY, revision INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS counters(scope TEXT, type TEXT, value INTEGER NOT NULL,
            PRIMARY KEY(scope,type));
        CREATE TABLE IF NOT EXISTS entities(
            scope TEXT NOT NULL, entity_id TEXT NOT NULL, type TEXT NOT NULL,
            canonical TEXT NOT NULL, normalized_key TEXT, token TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('provisional','confirmed')), label TEXT NOT NULL,
            PRIMARY KEY(scope,entity_id), UNIQUE(scope,token),
            CHECK(type NOT IN ('PHONE','EMAIL') OR normalized_key IS NOT NULL));
        CREATE UNIQUE INDEX IF NOT EXISTS value_identity ON entities(scope,type,normalized_key)
            WHERE type IN ('PHONE','EMAIL');
        CREATE TABLE IF NOT EXISTS aliases(
            scope TEXT NOT NULL, entity_id TEXT NOT NULL, surface TEXT NOT NULL,
            source TEXT NOT NULL, PRIMARY KEY(scope,entity_id,surface),
            FOREIGN KEY(scope,entity_id) REFERENCES entities(scope,entity_id));
        CREATE TABLE IF NOT EXISTS requests(
            scope TEXT NOT NULL, request_id TEXT NOT NULL, input_key TEXT NOT NULL,
            original TEXT NOT NULL, prepared TEXT NOT NULL, snapshot TEXT,
            payload TEXT, confirmation_key TEXT, confirmation_json TEXT, PRIMARY KEY(scope,request_id));
        CREATE TABLE IF NOT EXISTS link_observations(
            scope TEXT NOT NULL, request_id TEXT NOT NULL, mention_id TEXT NOT NULL,
            entity_id TEXT NOT NULL, session_id TEXT NOT NULL, surface TEXT NOT NULL,
            context TEXT NOT NULL, decision TEXT NOT NULL,
            PRIMARY KEY(scope,request_id,mention_id),
            FOREIGN KEY(scope,entity_id) REFERENCES entities(scope,entity_id));
        CREATE INDEX IF NOT EXISTS link_entity_history
            ON link_observations(scope,entity_id);
        CREATE TABLE IF NOT EXISTS link_vectors(
            scope TEXT NOT NULL, cache_key TEXT NOT NULL, vector TEXT NOT NULL,
            PRIMARY KEY(scope,cache_key));
        """)
        if "confirmation_json" not in {
            row["name"] for row in self.db.execute("PRAGMA table_info(requests)")
        }:
            self.db.execute("ALTER TABLE requests ADD COLUMN confirmation_json TEXT")

        if self.db.execute("PRAGMA user_version").fetchone()[0] == 0:
            self._upgrade_observations()

    def _upgrade_observations(self):
        from .observations import observation_context

        with self.transaction():
            if self.db.execute("PRAGMA user_version").fetchone()[0] != 0:
                return
            self.db.execute("UPDATE link_observations SET context=''")
            rows = self.db.execute("""SELECT r.scope,r.request_id,r.original,r.snapshot
                FROM requests r WHERE r.snapshot IS NOT NULL AND EXISTS (
                SELECT 1 FROM link_observations o WHERE o.scope=r.scope AND o.request_id=r.request_id)""")
            for row in rows:
                for mention in json.loads(row["snapshot"]):
                    excerpt = observation_context(
                        row["original"], mention["start"], mention["end"]
                    )
                    self.db.execute(
                        """UPDATE link_observations SET context=?
                        WHERE scope=? AND request_id=? AND mention_id=?""",
                        (
                            excerpt,
                            row["scope"],
                            row["request_id"],
                            mention["mention_id"],
                        ),
                    )
            self.db.execute("PRAGMA user_version=1")

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def revision(self, scope):
        row = self.db.execute(
            "SELECT revision FROM revisions WHERE scope=?", (scope,)
        ).fetchone()
        return row[0] if row else 0

    def bump(self, scope):
        self.db.execute(
            "INSERT INTO revisions VALUES (?,1) ON CONFLICT(scope) DO UPDATE SET revision=revision+1",
            (scope,),
        )

    def entity(self, scope, entity_id=None, token=None):
        key, value = (
            ("entity_id", entity_id) if entity_id is not None else ("token", token)
        )
        row = self.db.execute(
            f"SELECT * FROM entities WHERE scope=? AND {key}=?", (scope, value)
        ).fetchone()
        return dict(row) if row else None

    def candidates(self, scope, kind, surface):
        key = normalize(kind, surface)
        if kind in ("PHONE", "EMAIL"):
            rows = self.db.execute(
                "SELECT e.* FROM entities e WHERE scope=? AND type=? AND normalized_key=?",
                (scope, kind, key),
            )
        else:
            rows = self.db.execute(
                """SELECT e.*, a.source AS alias_source FROM entities e
                JOIN aliases a ON a.scope=e.scope AND a.entity_id=e.entity_id
                WHERE e.scope=? AND e.type=? AND a.surface=? ORDER BY e.entity_id""",
                (scope, kind, key),
            )
        return [dict(r) for r in rows]

    def alias(self, scope, entity_id, surface, source):
        self.db.execute(
            """INSERT INTO aliases VALUES (?,?,?,?)
            ON CONFLICT(scope,entity_id,surface) DO UPDATE SET source=
            CASE WHEN excluded.source='user_confirmed' THEN excluded.source ELSE aliases.source END""",
            (scope, entity_id, surface, source),
        )

    def create(self, scope, kind, canonical, status="provisional", label=""):
        key = normalize(kind, canonical)
        if kind in ("PHONE", "EMAIL"):
            existing = self.candidates(scope, kind, canonical)
            if existing:
                return existing[0]
            status = "confirmed"
        self.db.execute(
            "INSERT INTO counters VALUES (?,?,1) ON CONFLICT(scope,type) DO UPDATE SET value=value+1",
            (scope, kind),
        )
        number = self.db.execute(
            "SELECT value FROM counters WHERE scope=? AND type=?", (scope, kind)
        ).fetchone()[0]
        entity_id = uuid.uuid4().hex
        token = f"[{PREFIX[kind]}_{number:03d}]"
        self.db.execute(
            "INSERT INTO entities VALUES (?,?,?,?,?,?,?,?)",
            (
                scope,
                entity_id,
                kind,
                canonical,
                key if kind in ("PHONE", "EMAIL") else None,
                token,
                status,
                label,
            ),
        )
        self.alias(
            scope,
            entity_id,
            canonical,
            "user_confirmed" if status == "confirmed" else "provisional",
        )
        self.bump(scope)
        return self.entity(scope, entity_id)

    def register(self, scope, kind, canonical, label="", aliases=()):
        valid_id(scope)
        if not isinstance(label, str) or not isinstance(aliases, (list, tuple)):
            raise PrivacyError("invalid_registration")
        with self.transaction():
            result = self.create(scope, kind, canonical, "confirmed", label)
            for surface in aliases:
                self.alias(
                    scope,
                    result["entity_id"],
                    normalize(kind, surface),
                    "user_confirmed",
                )
            self.bump(scope)
            return result

    def list_entities(self, scope):
        return [
            dict(r)
            for r in self.db.execute(
                "SELECT * FROM entities WHERE scope=? ORDER BY type,token", (scope,)
            )
        ]

    def link_profiles(self, scope, kind, session_id, query=""):
        from .observations import relevant_contexts

        profiles = []
        for entity in self.list_entities(scope):
            if entity["type"] != kind:
                continue
            aliases = [
                r[0]
                for r in self.db.execute(
                    "SELECT surface FROM aliases WHERE scope=? AND entity_id=? ORDER BY surface",
                    (scope, entity["entity_id"]),
                )
            ]
            history_query = """SELECT context,session_id FROM link_observations
                WHERE scope=? AND entity_id=? ORDER BY rowid DESC"""
            if not query:
                history_query += " LIMIT 2"
            observations = self.db.execute(
                history_query, (scope, entity["entity_id"])
            ).fetchall()
            profiles.append(
                {
                    "entity_id": entity["entity_id"],
                    "type": kind,
                    "token": entity["token"],
                    "canonical": entity["canonical"],
                    "label": entity["label"],
                    "status": entity["status"],
                    "aliases": aliases,
                    "contexts": relevant_contexts(
                        (r["context"] for r in observations),
                        query,
                    ),
                    "recent_in_session": any(
                        r["session_id"] == session_id for r in observations[:2]
                    ),
                }
            )
        return profiles


class MaskingEngine:
    def __init__(self, store, scope="demo"):
        valid_id(scope)
        self.store = store
        self.scope = scope

    def _request(self, request_id):
        return self.store.db.execute(
            "SELECT * FROM requests WHERE scope=? AND request_id=?",
            (self.scope, request_id),
        ).fetchone()

    def _reviewed_alias_holds(self, original_id, text, mentions):
        original = self._request(original_id)
        if original is None:
            # A standalone ReviewedDetector can carry externally supplied, verified spans.
            return {}
        held = {
            (m["type"], m["start"], m["end"]): (
                "confirmed_alias_boundary" if m.get("protected_alias") else m["basis"]
            )
            for m in json.loads(original["prepared"])["mentions"]
            if m.get("protected_alias")
            or m["basis"] in {"confirmed_alias_boundary", "pending_alias_antecedent"}
        }
        if held and (
            original["original"] != text
            or not held.keys() <= {(m.type, m.start, m.end) for m in mentions}
        ):
            raise PrivacyError("required_mask_released", stage="alignment")
        return held

    def _known_alias_review(self, text, mentions):
        combined = list(mentions)
        aliases = self.store.db.execute(
            """SELECT DISTINCT e.type,a.surface FROM entities e
            JOIN aliases a ON a.scope=e.scope AND a.entity_id=e.entity_id
            WHERE e.scope=? AND e.status='confirmed' AND a.source='user_confirmed'
            AND e.type IN ('PERSON','ORGANIZATION')
            ORDER BY length(a.surface) DESC,a.surface,e.type""",
            (self.scope,),
        )
        for row in aliases:
            for match in re.finditer(re.escape(row["surface"]), text):
                start, end = match.span()
                overlaps = [m for m in combined if start < m.end and m.start < end]
                if overlaps:
                    if len(overlaps) == 1:
                        hit = overlaps[0]
                        if (
                            hit.source != EXPANDED_ALIAS
                            and hit.start <= start
                            and end <= hit.end
                        ):
                            continue
                        # Only extend a detector span. Distinct registry hints must not merge.
                        if (
                            start <= hit.start
                            and hit.end <= end
                            and hit.type == row["type"]
                            and hit in mentions
                        ):
                            combined[combined.index(hit)] = Mention(
                                "", hit.type, match.group(), start, end, EXPANDED_ALIAS
                            )
                            continue
                    raise PrivacyError(
                        "alias_overlap_requires_review", stage="alignment"
                    )
                combined.append(
                    Mention(
                        "", row["type"], row["surface"], start, end, "registry_hint"
                    )
                )
        return [
            replace(mention, mention_id=f"m{index + 1}")
            for index, mention in enumerate(
                sorted(combined, key=lambda m: (m.start, m.end))
            )
        ]

    def prepare(
        self,
        request_id,
        text,
        detector,
        mode="strict",
        *,
        resolver=None,
        session_id="default",
    ):
        valid_id(request_id)
        if not isinstance(text, str) or not text or len(text) > 20000:
            raise PrivacyError("invalid_text")
        if MARKER.search(text):
            raise PrivacyError("token_collision")
        if mode not in ("strict", "unique_alias"):
            raise PrivacyError("invalid_resolution_mode")
        key_data = {
            "text": text,
            "mode": mode,
            "detector_source": detector.source,
            "model": getattr(detector, "model", None),
            "policy": POLICY_VERSION,
            "review_candidates": getattr(detector, "candidates", None),
            "strategy": getattr(detector, "strategy", None),
            "prompt_version": getattr(detector, "prompt_version", None),
            "review_of_request_id": getattr(detector, "review_of_request_id", None),
        }
        if resolver is not None:
            key_data.update(resolver=resolver.identity, session_id=session_id)
        key = fingerprint(key_data)
        row = self._request(request_id)
        if row:
            if row["input_key"] != key:
                raise PrivacyError("request_id_conflict")
            return json.loads(row["prepared"])
        try:
            mentions = detector.detect(text)
        except PrivacyError as exc:
            if exc.stage is None:
                exc.stage = (
                    "alignment"
                    if exc.code
                    in {
                        "ambiguous_occurrence",
                        "invalid_occurrence",
                        "overlapping_mentions",
                        "surface_not_in_source",
                        "unreviewed_repeated_surface",
                    }
                    else "detection"
                )
            raise
        # 추론 중 쓰기 잠금을 잡지 않는다. 확정 전 대상 메모리 버전을 재검사한다.
        registry_revision = self.store.revision(self.scope)
        review_of = getattr(detector, "review_of_request_id", None)
        reviewed_holds = (
            self._reviewed_alias_holds(review_of, text, mentions) if review_of else {}
        )
        mentions = self._known_alias_review(text, mentions)
        context_plans, resolution = {}, None
        if resolver is not None:
            from .linking import add_references

            mentions = add_references(text, mentions)
            context_plans, resolution = resolver.resolve(
                text, mentions, self.store, self.scope, session_id
            )
        counts = Counter((m.type, m.surface) for m in mentions)
        with self.store.transaction():
            if self.store.revision(self.scope) != registry_revision:
                raise PrivacyError(
                    "stale_registry_prepare_new_request", stage="identity"
                )
            row = self._request(request_id)
            if row:
                if row["input_key"] != key:
                    raise PrivacyError("request_id_conflict")
                return json.loads(row["prepared"])
            plans, pending = [], []
            held_alias_mentions = set()
            for mention in mentions:
                item = mention.to_dict()
                candidates = self.store.candidates(
                    self.scope, mention.type, mention.surface
                )
                value_type = mention.type in ("PHONE", "EMAIL")
                action, entity_id, basis = None, None, "confirmation_required"
                decision = context_plans.get(mention.mention_id)
                held_basis = reviewed_holds.get(
                    (mention.type, mention.start, mention.end)
                )
                protected = bool(held_basis or mention.source == EXPANDED_ALIAS)
                if protected:
                    item["protected_alias"] = True
                if protected and not (
                    mention.type == "PERSON" and decision and decision.get("action")
                ):
                    held_alias_mentions.add(mention.mention_id)
                    basis = held_basis or "confirmed_alias_boundary"
                elif decision and decision.get("antecedent_id") in held_alias_mentions:
                    held_alias_mentions.add(mention.mention_id)
                    basis = "pending_alias_antecedent"
                    candidates = resolution["candidates"][mention.mention_id][
                        "candidates"
                    ]
                elif decision:
                    action, entity_id, basis = (
                        decision["action"],
                        decision.get("entity_id"),
                        decision["basis"],
                    )
                    item.update(decision)
                    candidates = resolution["candidates"][mention.mention_id][
                        "candidates"
                    ]
                elif mention.source == "registry_hint":
                    basis = "known_alias_not_detected"
                elif value_type:
                    action = "select_existing" if candidates else "create_new"
                    entity_id = candidates[0]["entity_id"] if candidates else None
                    basis = "normalized_value" if candidates else "new_value"
                elif not candidates and counts[(mention.type, mention.surface)] == 1:
                    action, basis = "create_new", "new_provisional"
                elif (
                    mode == "unique_alias"
                    and len(candidates) == 1
                    and candidates[0]["status"] == "confirmed"
                    and candidates[0]["alias_source"] == "user_confirmed"
                ):
                    action, entity_id, basis = (
                        "select_existing",
                        candidates[0]["entity_id"],
                        "unique_alias_heuristic",
                    )
                item.update(action=action, entity_id=entity_id, basis=basis)
                plans.append(item)
                if action is None:
                    pending.append(
                        {
                            "mention_id": mention.mention_id,
                            "surface": mention.surface,
                            "type": mention.type,
                            "reason": "known_alias_not_detected"
                            if mention.source == "registry_hint"
                            else "identity_unconfirmed",
                            "can_mark_not_entity": mention.source == "registry_hint",
                            "candidates": [
                                {
                                    k: c[k]
                                    for k in (
                                        "entity_id",
                                        "canonical",
                                        "token",
                                        "label",
                                        "status",
                                    )
                                    if k in c
                                }
                                for c in candidates
                            ],
                        }
                    )
            prepared = {
                "request_id": request_id,
                "status": "needs_confirmation" if pending else "ready",
                "registry_revision": self.store.revision(self.scope),
                "resolution_mode": mode,
                "detection_source": detector.source,
                "mentions": plans,
                "pending": pending,
            }
            if resolution is not None:
                prepared["resolution"] = resolution
            if hasattr(detector, "review_of_request_id"):
                prepared["review_of_request_id"] = detector.review_of_request_id
            prepared["local_fingerprint"] = fingerprint(prepared)
            self.store.db.execute(
                "INSERT INTO requests(scope,request_id,input_key,original,prepared) VALUES (?,?,?,?,?)",
                (self.scope, request_id, key, text, canonical_json(prepared)),
            )
            return prepared

    def review(self, original_request_id, new_request_id, candidates):
        valid_id(original_request_id)
        valid_id(new_request_id)
        if original_request_id == new_request_id:
            raise PrivacyError("review_requires_new_request_id", stage="detection")
        original = self._request(original_request_id)
        if not original or original["payload"]:
            raise PrivacyError("review_requires_unfinalized_request", stage="detection")
        return self.prepare(
            new_request_id,
            original["original"],
            ReviewedDetector(candidates, original_request_id),
            json.loads(original["prepared"])["resolution_mode"],
        )

    def finalize(self, request_id, confirmation=None):
        with self.store.transaction():
            row = self._request(request_id)
            if not row:
                raise PrivacyError("unknown_request")
            if row["payload"]:
                if (
                    confirmation is not None
                    and fingerprint(confirmation) != row["confirmation_key"]
                ):
                    raise PrivacyError("confirmation_conflict")
                return validate_payload(json.loads(row["payload"]))
            prepared = json.loads(row["prepared"])
            if prepared["registry_revision"] != self.store.revision(self.scope):
                raise PrivacyError("stale_registry_prepare_new_request")
            decisions = {}
            if confirmation is not None:
                if (
                    not isinstance(confirmation, dict)
                    or set(confirmation)
                    != {"request_id", "local_fingerprint", "decisions"}
                    or confirmation["request_id"] != request_id
                    or confirmation["local_fingerprint"]
                    != prepared["local_fingerprint"]
                    or not isinstance(confirmation["decisions"], list)
                ):
                    raise PrivacyError("invalid_confirmation")
                for decision in confirmation["decisions"]:
                    if not isinstance(decision, dict):
                        raise PrivacyError("invalid_decision")
                    mid = decision.get("mention_id")
                    if not isinstance(mid, str) or mid in decisions:
                        raise PrivacyError("duplicate_decision")
                    decisions[mid] = decision
            needed = {p["mention_id"] for p in prepared["pending"]}
            if set(decisions) != needed:
                raise PrivacyError("confirmation_required")
            resolved, groups = [], {}
            for mention in prepared["mentions"]:
                manual = mention["mention_id"] in decisions
                decision = decisions.get(mention["mention_id"], mention)
                action = decision.get("action")
                if manual:
                    allowed = (
                        {"mention_id", "action", "entity_id"}
                        if action == "select_existing"
                        else (
                            {"mention_id", "action"}
                            if action == "not_entity"
                            else {
                                "mention_id",
                                "action",
                                "canonical",
                                "label",
                                "new_group",
                            }
                        )
                    )
                    if set(decision) - allowed:
                        raise PrivacyError("invalid_decision_fields")
                if action == "not_entity":
                    if not manual or mention["source"] != "registry_hint":
                        raise PrivacyError(
                            "not_entity_requires_registry_hint", stage="identity"
                        )
                    continue
                if action == "select_existing":
                    entity = self.store.entity(self.scope, decision.get("entity_id"))
                    if not entity or entity["type"] != mention["type"]:
                        raise PrivacyError("invalid_selected_entity")
                    if manual:
                        self.store.db.execute(
                            "UPDATE entities SET status='confirmed' WHERE scope=? AND entity_id=?",
                            (self.scope, entity["entity_id"]),
                        )
                        self.store.bump(self.scope)
                elif action == "create_new":
                    canonical = decision.get("canonical", mention["surface"])
                    label = decision.get("label", "")
                    group = decision.get("new_group")
                    if not isinstance(label, str) or (
                        group is not None and (not isinstance(group, str) or not group)
                    ):
                        raise PrivacyError("invalid_new_entity")
                    if group is not None and group in groups:
                        entity = groups[group]
                        if (
                            entity["type"] != mention["type"]
                            or entity["canonical"] != canonical
                        ):
                            raise PrivacyError("conflicting_new_group")
                    else:
                        entity = self.store.create(
                            self.scope,
                            mention["type"],
                            canonical,
                            "confirmed" if manual else "provisional",
                            label,
                        )
                        if group is not None:
                            groups[group] = entity
                else:
                    raise PrivacyError("invalid_resolution_action")
                from .linking import reference_surface
                from .observations import observation_context

                if not reference_surface(mention["surface"]):
                    self.store.alias(
                        self.scope,
                        entity["entity_id"],
                        normalize(mention["type"], mention["surface"]),
                        "user_confirmed"
                        if manual
                        else (
                            "model_predicted"
                            if "resolution" in prepared
                            else "provisional"
                        ),
                    )
                if manual:
                    self.store.bump(self.scope)
                resolved.append(
                    {
                        **mention,
                        "entity_id": entity["entity_id"],
                        "token": entity["token"],
                        "canonical": entity["canonical"],
                        "label": entity["label"],
                        "basis": "user_confirmed" if manual else mention["basis"],
                    }
                )
                if "resolution" in prepared:
                    from .detection import Mention

                    span = Mention.from_dict(mention)
                    self.store.db.execute(
                        "INSERT INTO link_observations VALUES (?,?,?,?,?,?,?,?)",
                        (
                            self.scope,
                            request_id,
                            span.mention_id,
                            entity["entity_id"],
                            prepared["resolution"]["session_id"],
                            span.surface,
                            observation_context(row["original"], span.start, span.end),
                            canonical_json(
                                {
                                    "decision": decision,
                                    "manual": manual,
                                    "resolver": prepared["resolution"]["resolver"],
                                }
                            ),
                        ),
                    )
            if "resolution" in prepared:
                # 기존 대상의 관찰 문맥 변화도 다음 prepare의 후보에 영향을 준다.
                self.store.bump(self.scope)
            text = row["original"]
            for mention in reversed(resolved):
                if text[mention["start"] : mention["end"]] != mention["surface"]:
                    raise PrivacyError("span_mismatch")
                text = (
                    text[: mention["start"]] + mention["token"] + text[mention["end"] :]
                )
            payload = {
                "schema_version": SCHEMA_VERSION,
                "policy_version": POLICY_VERSION,
                "request_id": request_id,
                "masked_text": text,
                "entity_refs": refs_for(text),
                "active_types": list(TYPES),
            }
            validate_payload(payload)
            self.store.db.execute(
                "UPDATE requests SET payload=?,snapshot=?,confirmation_key=?,confirmation_json=? WHERE scope=? AND request_id=?",
                (
                    canonical_json(payload),
                    canonical_json(resolved),
                    fingerprint(confirmation) if confirmation is not None else None,
                    canonical_json(confirmation) if confirmation is not None else None,
                    self.scope,
                    request_id,
                ),
            )
            return payload

    def payload(self, request_id):
        row = self._request(request_id)
        if not row or not row["payload"]:
            raise PrivacyError("request_not_finalized")
        return validate_payload(json.loads(row["payload"]))

    def roundtrip(self, request_id):
        row = self._request(request_id)
        if not row or not row["snapshot"]:
            raise PrivacyError("request_not_finalized")
        mentions = iter(json.loads(row["snapshot"]))

        def replace(match):
            mention = next(mentions)
            if match.group() != mention["token"]:
                raise PrivacyError("roundtrip_token_order")
            return mention["surface"]

        original = TOKEN.sub(replace, json.loads(row["payload"])["masked_text"])
        if original != row["original"]:
            raise PrivacyError("roundtrip_mismatch")
        return original

    def restore(self, request_id, response):
        payload = self.payload(request_id)
        required = {
            "request_id",
            "response_source",
            "masked_response",
            "retrieved_record_ids",
            "retrieved_entity_refs",
        }
        if (
            not isinstance(response, dict)
            or set(response) != required
            or response["request_id"] != request_id
        ):
            raise PrivacyError("invalid_response_fields")
        if response["response_source"] != "model":
            raise PrivacyError("invalid_response_source")
        record_ids, refs = (
            response["retrieved_record_ids"],
            response["retrieved_entity_refs"],
        )
        if (
            not isinstance(record_ids, list)
            or len(record_ids) > 10
            or any(not isinstance(r, str) or not r for r in record_ids)
            or len(set(record_ids)) != len(record_ids)
            or not isinstance(refs, list)
            or (not record_ids and refs)
        ):
            raise PrivacyError("invalid_retrieval_metadata")
        ref_tokens = set()
        for ref in refs:
            if not isinstance(ref, dict) or set(ref) != {"type", "token"}:
                raise PrivacyError("invalid_retrieved_refs")
            token = ref["token"]
            if (
                not isinstance(token, str)
                or not TOKEN.fullmatch(token)
                or refs_for(token) != [ref]
            ):
                raise PrivacyError("invalid_retrieved_refs")
            if token in ref_tokens:
                raise PrivacyError("invalid_retrieved_refs")
            ref_tokens.add(token)
        allowed = tokens_in(payload["masked_text"]) | ref_tokens
        text = response["masked_response"]
        if not isinstance(text, str) or len(text) > 20000:
            raise PrivacyError("invalid_response_text")
        if rule_mentions(text, extended=True):
            raise PrivacyError("generated_unmasked_contact", stage="generation")
        actual = tokens_in(text)
        if actual - allowed:
            raise PrivacyError("response_token_not_allowed")
        snapshot = json.loads(self._request(request_id)["snapshot"])
        frozen = {m["token"]: m for m in snapshot}
        mapping = {}
        for token in sorted(actual):
            entity = frozen.get(token) or self.store.entity(self.scope, token=token)
            if not entity:
                raise PrivacyError("response_token_not_registered")
            mapping[token] = entity
        restored = TOKEN.sub(lambda m: mapping[m.group()]["canonical"], text)
        return {
            "request_id": request_id,
            "status": "restored",
            "restored_text": restored,
            "grammar_correction": "not_applied",
            "response_source": response["response_source"],
            "local_entity_display": [
                {
                    "token": t,
                    "entity_id": e["entity_id"],
                    "canonical": e["canonical"],
                    "label": e["label"],
                }
                for t, e in mapping.items()
            ],
        }
