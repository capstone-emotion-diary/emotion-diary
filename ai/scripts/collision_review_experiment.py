"""Fingerprint the production collision guard for repeatable offline evaluations."""

from hashlib import sha256
from inspect import getsource

from privmask.collision_review import collision_holds


def policy_digest():
    return sha256(getsource(collision_holds).replace("\r\n", "\n").encode()).hexdigest()
