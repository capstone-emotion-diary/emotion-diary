"""Local experimental ONNX proposal scorer. The ordinary validator still controls issuing tokens."""

import numpy as np

from benchmark.student_identity_data import choices
from privmask.linking import reference_surface
from privmask.protocol import fingerprint

KINDS = ("existing", "previous", "new", "hold")


def grams(s, n=2):
    s = "".join(s.lower().split())
    return {s[i : i + n] for i in range(max(0, len(s) - n + 1))}


def overlap(s, t):
    a, b = grams(s), grams(t)
    return len(a & b) / max(1, len(b))


def make_features(bundle, i, opts):
    m, text = bundle["mentions"][i], bundle["text"]
    name = m["surface"]
    left, right = text[: m["start"]], text[m["end"] :]
    nearby = left[-22:] + " " + right[:22]
    candidates = m["candidates"]
    aliases = sum(c["alias_match"] for c in candidates)
    previous = [o for o in opts if o["kind"] == "previous"]
    prior_hits = sum(o["data"]["surface"] == name for o in previous)
    context = [
        len(candidates) / 5,
        min(aliases, 3) / 3,
        aliases == 1,
        aliases > 1,
        len(previous) / 8,
        prior_hits > 0,
        reference_surface(name),
        m["type"] == "ORGANIZATION",
        len(name) / 16,
        not candidates,
        m["alias_overflow"],
    ]
    rows = []
    for k, o in enumerate(opts):
        d, kind = o["data"], o["kind"]
        other = d.get("canonical", d.get("surface", ""))
        label, snippets = d.get("label", ""), " ".join(d.get("contexts", []))
        similarity = d.get("semantic_similarity", 0.0)
        evidence = [
            bool(name and other == name),
            bool(other and name in other),
            bool(other and other in name),
            overlap(name, other),
            overlap(other, name),
            d.get("alias_match", False),
            d.get("recent_in_session", False),
            d.get("status") == "confirmed",
            similarity,
            similarity
            - max((c["semantic_similarity"] for c in candidates), default=0.0)
            if kind == "existing"
            else 0.0,
            k / 5 if kind == "existing" else 0.0,
            k == 0 and kind == "existing",
            overlap(nearby, label),
            overlap(left[-16:], label),
            overlap(right[:16], label),
            overlap(text, label),
            overlap(nearby, snippets),
            overlap(text, snippets),
            1 / (1 + max(0, m["start"] - d["end"]) / 12) if kind == "previous" else 0.0,
        ]
        # Kind-specific context interactions let the head distinguish e.g. no registry
        # for the NEW option from no registry for an unresolved reference.
        flags = [kind == v for v in KINDS]
        rows.append(flags + evidence + [x * f for f in flags for x in context])
    return np.asarray(rows, dtype=np.float32)


def probabilities(logits):
    exp = np.exp(logits - logits.max())
    return exp / exp.sum()


class StudentOrQwenJudge:
    """Use the candidate scorer only when every mention independently clears the dev cutoff."""

    def __init__(self, session, model_sha, threshold, fallback):
        self.session, self.threshold, self.fallback = session, threshold, fallback
        self.identity = fingerprint(
            ["student-pilot-v1", model_sha, threshold, fallback.identity]
        )
        self.route = "not_called"

    def decide(self, bundle):
        decisions = []
        for i, m in enumerate(bundle["mentions"]):
            options = choices(bundle, i)
            features = make_features(bundle, i, options)
            pp = probabilities(self.session.run(None, {"features": features})[0])
            best = int(pp.argmax())
            opt = options[best]
            if (
                opt["kind"] == "hold"
                or not np.isfinite(pp[best])
                or pp[best] < self.threshold
            ):
                self.route = "qwen"
                return self.fallback.decide(bundle)
            if opt["kind"] == "existing":
                action, target = "link_existing", opt["key"]
            elif opt["kind"] == "previous":
                action, target = "link_mention", opt["data"]["mention_id"]
            else:
                action, target = "create_new", ""
            # The classifier works on a mention window. Supply that original slice
            # to the existing evidence validator, never fabricate an explanatory quote.
            quote = bundle["text"][max(0, m["start"] - 24) : m["end"] + 24]
            if len(quote) > 160:
                self.route = "qwen"
                return self.fallback.decide(bundle)
            decisions.append(
                dict(
                    mention_id=m["mention_id"],
                    action=action,
                    target=target,
                    evidence=quote,
                )
            )
        self.route = "student"
        return {"decisions": decisions}
