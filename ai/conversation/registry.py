"""Transactional preferences and version numbers for derived search data."""

import json

from .controls import MemoryRule, durable_rules


def put_preferences(db, scope, registry, sid, request_id, stamp, text):
    if not registry:
        return False
    rules = durable_rules(text)
    db.executemany(
        "INSERT INTO conversation_memory_preferences VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (
                scope,
                registry,
                sid,
                request_id,
                i,
                stamp,
                rule.allow,
                json.dumps(sorted(rule.persons)),
                json.dumps(sorted(rule.topics)),
            )
            for i, rule in enumerate(rules)
        ],
    )
    return bool(rules)


def initialize(db):
    exists = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='conversation_memory_preferences'"
    ).fetchone()
    db.execute("""CREATE TABLE IF NOT EXISTS conversation_memory_preferences(
        scope TEXT,registry_id TEXT,session_id TEXT,request_id TEXT,position INTEGER,created_at TEXT,
        allow INTEGER,persons TEXT,topics TEXT,PRIMARY KEY(scope,registry_id,session_id,request_id,position))""")
    db.execute("""CREATE TABLE IF NOT EXISTS memory_catalog_versions(
        scope TEXT,registry_id TEXT,version INTEGER,PRIMARY KEY(scope,registry_id))""")
    if not exists:
        rows = db.execute("""SELECT t.scope,c.registry_id,t.session_id,t.request_id,t.created_at,
            COALESCE(a.payload,t.user_payload) FROM conversation_turns t
            JOIN conversations c USING(scope,session_id)
            LEFT JOIN memory_amendments a ON a.scope=t.scope AND a.session_id=t.session_id AND a.source_request_id=t.request_id
            WHERE c.registry_id!='' AND c.memory_excluded=0 AND COALESCE(a.deleted,0)=0""")
        for scope, registry, sid, key, stamp, payload in rows:
            put_preferences(
                db, scope, registry, sid, key, stamp, json.loads(payload)["masked_text"]
            )


def advance(db, scope, registry):
    db.execute(
        """INSERT INTO memory_catalog_versions VALUES(?,?,1)
        ON CONFLICT(scope,registry_id) DO UPDATE SET version=version+1""",
        (scope, registry),
    )


def rules(db, scope, registry):
    return [
        (
            stamp,
            MemoryRule(
                bool(allow),
                frozenset(json.loads(persons)),
                frozenset(json.loads(topics)),
            ),
        )
        for stamp, allow, persons, topics in db.execute(
            """SELECT created_at,allow,persons,topics FROM conversation_memory_preferences
                WHERE scope=? AND registry_id=? ORDER BY created_at,session_id,request_id,position""",
            (scope, registry),
        )
    ]
