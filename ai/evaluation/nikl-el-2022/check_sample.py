"""Repeat the three case selections on a licensed local ZIP. Print only aggregate fingerprints."""

import argparse
import hashlib
import io
import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path

ARCHIVE = "6534de169b0edbf3d56ee4588ff655f3337cd74b031b314409ed78a6fead9c2a"
GENRES = {"MDEL": "online", "NLEL": "news", "SDEL": "spoken"}
ALIAS_QUOTAS = {"MDEL": 7, "NLEL": 6, "SDEL": 7}
DETECTION_MARKER = re.compile(
    r"(?<![A-Za-z_-])(?:name|company-name|tel-num|address|affiliation|social-security-num|account|card-num)\d*(?![A-Za-z_-])")
PC_MARKER = re.compile(r"(?i)(?:\b(?:name|address|affiliation|phone|email)\d+\b|&[a-z]+\d*&)")


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def detection_rank(*parts):
    return sha("|".join(("nikl-detection-20261210-v1", *parts)))


def documents(reader):
    decoder = json.JSONDecoder()
    buf = reader.read(262144).split('"document"', 1)[1].split("[", 1)[1]
    while True:
        buf = buf.lstrip(" \r\n\t,")
        if buf.startswith("]"):
            return
        try:
            item, end = decoder.raw_decode(buf)
        except json.JSONDecodeError:
            more = reader.read(262144)
            if not more:
                raise
            buf += more
            continue
        yield item
        buf = buf[end:]


def aligned(text, ent):
    a, b = ent["begin"], ent["end"]
    return 0 <= a < b <= len(text) and text[a:b] == ent["form"]


def candidates(doc, genre, detection, aliases, pc, registry):
    did = doc["id"]
    group = ("negative", "positive")[int(detection_rank("partition", did)[:2], 16) % 2]
    best = None
    seen, repeated = {}, set()
    for s in doc["sentence"]:
        sid, text = s["id"], s["form"]
        target = [e for e in s["NE"] if e["label"] == "PS_NAME" or e["label"].startswith("OGG_")]
        if (text.strip() and len(text) <= 2200 and not DETECTION_MARKER.search(text)
                and all(aligned(text, e) for e in target) and bool(target) == (group == "positive")):
            current = (detection_rank("sentence", sid), sid)
            if best is None or current < best:
                best = current
        names = [e for e in target if e["label"] == "PS_NAME" and aligned(text, e)]
        qualified = [e for e in names if str(e.get("kid", "")).isdigit() and int(e["kid"]) > 0 and 2 <= len(e["form"]) <= 50]
        for e in qualified:
            key = (e["kid"], e["form"])
            if key in seen and key not in repeated and len(text) <= 2200:
                prior_sid, prior_ne = seen[key]
                fields = [genre, did, prior_sid, prior_ne, sid, e["id"]]
                rank = sha("|".join(["pr83-recurrence-nikl-2022-v1", *map(str, fields[1:])]))
                aliases[genre].append((rank, key, fields))
                repeated.add(key)
        for e in qualified:
            seen.setdefault((e["kid"], e["form"]), (sid, e["id"]))
        for e in names:
            wid = str(e.get("wikiid"))
            if wid.isdecimal():
                docs = registry[e["form"]][wid]
                if did not in docs and len(docs) < 3:
                    docs.append(did)
        contacts = [e for e in s["NE"] if e["label"] in ("TMI_EMAIL", "QT_PHONE")]
        if len(target) + len(contacts) == 1 and len(names) == 1 and 12 <= len(text) <= 140 and not PC_MARKER.search(text):
            e = names[0]
            name, wid = e["form"], str(e.get("wikiid"))
            if re.fullmatch("[가-힣]{2,4}", name) and text.count(name) == 1 and wid.isdecimal():
                pc.append((sha("nikl-pr36-20261210-v1/" + sid), genre, did, sid, name, wid))
    if best:
        detection[genre, group].append((detection_rank("doc", did), [GENRES[genre], group, did, best[1]]))


def alias_selection(pool):
    selected, people, names, docs = [], set(), set(), set()
    for genre, quota in ALIAS_QUOTAS.items():
        count = 0
        for _, (kid, name), fields in sorted(pool[genre], key=lambda x: x[0]):
            if kid in people or name in names or fields[1] in docs:
                continue
            selected.append(fields)
            people.add(kid)
            names.add(name)
            docs.add(fields[1])
            count += 1
            if count == quota:
                break
    return selected


def hold_selection(candidates, registry):
    pools = defaultdict(list)
    for _, genre, did, sid, name, wid in sorted(candidates):
        profiles = {k: next((d for d in docs if d != did), None) for k, docs in registry[name].items()}
        if not profiles[wid]:
            continue
        other = sorted(k for k, d in profiles.items() if k != wid and d)
        group = "collision" if other else "control"
        source = [profiles[wid]] + ([profiles[other[0]]] if other else [])
        pools[genre, group].append((did, sid, name, source))
    pools = {k: iter(v) for k, v in pools.items()}
    result, seen_docs, seen_names = [], set(), set()
    for phase, quota in (("test", 12), ("pilot", 2)):
        for group in ("collision", "control"):
            count = 0
            while count < quota:
                previous = count
                for genre in GENRES:
                    if count == quota:
                        break
                    for did, sid, name, source in pools[genre, group]:
                        if did not in seen_docs and name not in seen_names:
                            seen_docs.add(did)
                            seen_names.add(name)
                            result.append([phase, genre, group, did, sid, source])
                            count += 1
                            break
                if count == previous:
                    raise ValueError("Insufficient eligible cases")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    with args.archive.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != ARCHIVE:
            raise ValueError("Unexpected archive SHA-256")
    detect, alias, pc = defaultdict(list), defaultdict(list), []
    registry = defaultdict(lambda: defaultdict(list))
    with zipfile.ZipFile(args.archive) as z:
        for member in sorted(n for n in z.namelist() if n.endswith(".json")):
            genre = Path(member).name[:4]
            with io.TextIOWrapper(z.open(member), encoding="utf-8-sig") as f:
                for doc in documents(f):
                    candidates(doc, genre, detect, alias, pc, registry)
    chosen = [r for pool in detect.values() for _, r in sorted(pool)[:100]]
    stages = [
        ("detection", sorted(chosen, key=lambda r: detection_rank("run", r[-1])),
         "0bf9a2f5b7fc4018f545a0b62e3bd003ca798d97a16ccddb0ef021a973af2478"),
        ("alias", alias_selection(alias), "b51aee614c09e4744a4233d02d843677cc31ae8584a7326de593522efd2ec50d"),
        ("early_hold_including_pilot", hold_selection(pc, registry),
         "e44f52d91c1570814a0debb0d1b28109d8be3cbf216098209686a77369f49fe5")]
    for label, sample, expected in stages:
        actual = sha(json.dumps(sample, separators=(",", ":"), sort_keys=True))
        if actual != expected:
            raise ValueError("Selection mismatch for " + label)
        print(label, len(sample), actual)


if __name__ == "__main__":
    main()
