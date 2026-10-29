"""NER·Privacy Filter·정규식을 합치는 결합 탐지기.

기존 탐지기와 같이 detect(text) -> Mention 목록을 돌려준다. 두 모델의 원시 구간을 직접 받아
여기서 병합하므로 단독 탐지기의 정렬 검증(align, explicit_mentions)에서 나는
overlapping_mentions·unreviewed_repeated_surface 오류로 일기 전체가 멈추지 않는다.
단독 NER·PF 탐지기의 동작은 바꾸지 않는다.

두 모델의 라벨 해석 차이:
- NER(ner.decode_bio_raw, BIO): B 없이 시작하는 I도 새 구간을 연다(관대한 해석).
  이어지는 I는 같은 범주이고 사이가 공백뿐일 때만 앞 구간에 붙는다. 오프셋은 토크나이저의
  코드포인트 오프셋이며 WordPiece라 조사가 같은 단어에 붙어 잡히는 일이 많다.
- PF(privacy_filter.decode_bioes, BIOES): 구간은 B·S에서만 시작하고 B 없는 I·E는 버린다
  (엄격한 해석, invalid_bioes_tags로 셈). 구간마다 토큰 확률의 최솟값을 점수로 남겨
  threshold를 적용할 수 있다. 바이트 BPE 오프셋이라 앞뒤 공백만 잘라내고 조사는 남는다.
- 결합에서는 두 결과를 같은 원문 오프셋 구간으로 보고, 후처리(조사·호칭 떼기)와 병합을
  같은 규칙으로 적용한다.
"""

import re
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

from .detection import EMAIL, EXT_PHONE, PHONE, Mention, rule_mentions
from .ner import MAPPED as NER_MAPPED
from .privacy_filter import ACTIVE as PF_ACTIVE
from .privacy_filter import CONTACTS as PF_CONTACTS
from .protocol import PrivacyError, fingerprint

CONFIG = Path(__file__).with_name("combined.toml")
STRATEGIES = (
    "union",
    "intersection",
    "category_routing",
    "union_ext_regex",
    "category_routing_ext_regex",
)
# 종류별 출처 선택(category_routing 설정)을 쓰는 전략과 확장 정규식을 켜는 전략
ROUTED = ("category_routing", "category_routing_ext_regex")
EXTENDED = ("union_ext_regex", "category_routing_ext_regex")
CONTACT_TYPES = ("PHONE", "EMAIL")
HANGUL = re.compile(r"[가-힣ㄱ-ㅎㅏ-ㅣ]")


def load_config(path=None):
    try:
        with Path(path or CONFIG).open("rb") as file:
            return tomllib.load(file)
    except (OSError, tomllib.TOMLDecodeError):
        raise PrivacyError("invalid_combined_config", stage="detection") from None


# ---------------------------------------------------------------- 후처리


def strip_josa(text, start, end, rules):
    """범위 끝의 조사를 한 번 뗀다. 규칙에 맞는 가장 긴 조사를 쓴다."""
    surface = text[start:end]
    options = []
    for rule in rules:
        for suffix in rule["suffixes"]:
            if not surface.endswith(suffix):
                continue
            remaining = len(surface) - len(suffix)
            if remaining < rule.get("min_remaining", 1):
                continue
            if rule.get("after_non_hangul") and HANGUL.match(text[end : end + 1]):
                continue
            options.append(len(suffix))
    if not options:
        return start, end
    new_end = end - max(options)
    while new_end > start and text[new_end - 1].isspace():
        new_end -= 1
    return start, new_end


def strip_honorific(text, start, end, config):
    """사람 범위 끝(과 띄어 쓴 앞)의 호칭을 뗀다. 호칭만 남으면 None."""
    titles = sorted(config["titles"], key=len, reverse=True)
    spaced_only = config.get("spaced_only", [])
    while start < end:
        surface = text[start:end]
        cut = next((len(t) for t in titles if surface.endswith(t)), None)
        if cut is None:
            cut = next(
                (
                    len(t)
                    for t in spaced_only
                    if surface.endswith(" " + t) or surface == t
                ),
                None,
            )
        if cut is None:
            break
        rest = surface[:-cut].rstrip()
        if not rest:
            return None
        end = start + len(rest)
    surface = text[start:end]
    for title in titles + spaced_only:
        # 앞에 띄어 쓴 호칭 조각(예: '님 ○○○')을 뗀다.
        if surface.startswith(title + " "):
            start += len(title) + 1
            while start < end and text[start].isspace():
                start += 1
            break
    return (start, end) if start < end else None


# ---------------------------------------------------------------- 병합


@dataclass
class Candidate:
    type: str
    start: int
    end: int
    sources: set = field(default_factory=set)
    labels: set = field(default_factory=set)
    contact: bool = False  # 형식이 확정된 연락처(범위를 바꾸지 않음)


def josa_end(text, start, end, rules):
    return strip_josa(text, start, end, rules)[1]


def merge(text, candidates, priority, rules, strip, events):
    """겹치는 후보를 오류 없이 하나로 합친다.

    - 연락처는 범위를 그대로 두고, 겹치는 이름·기관 후보는 버린다.
    - 이름·기관이 겹치면 범위를 합치고 종류는 우선순위를 따른다. 합친 범위 끝에 조사가 있고
      어느 후보가 그 조사 앞에서 끝났으면 조사는 넣지 않는다.
    """
    contacts, others = [], []
    for item in sorted(candidates, key=lambda c: (c.start, -c.end)):
        (contacts if item.contact else others).append(item)
    kept_contacts = []
    for item in sorted(contacts, key=lambda c: (priority.index(c.type), c.start)):
        if any(item.start < k.end and k.start < item.end for k in kept_contacts):
            events.append({"event": "contact_overlap_dropped", "start": item.start})
            continue
        kept_contacts.append(item)
    free = []
    for item in others:
        if any(item.start < k.end and k.start < item.end for k in kept_contacts):
            events.append({"event": "inside_contact_dropped", "start": item.start})
            continue
        free.append(item)
    clusters, cluster_end = [], -1
    for item in sorted(free, key=lambda c: (c.start, c.end)):
        if clusters and item.start < cluster_end:
            clusters[-1].append(item)
            cluster_end = max(cluster_end, item.end)
        else:
            clusters.append([item])
            cluster_end = item.end
    merged = []
    for cluster in clusters:
        start = min(c.start for c in cluster)
        end = max(c.end for c in cluster)
        types = {c.type for c in cluster}
        kind = min(types, key=priority.index)
        if len(cluster) > 1:
            events.append(
                {"event": "merged", "start": start, "end": end, "types": sorted(types)}
            )
            # 합친 범위 끝에 조사가 다시 붙을 수 있으므로 조사를 뺀다.
            cut = josa_end(text, start, end, rules)
            if strip or any(c.end == cut for c in cluster):
                end = cut
        merged.append(
            Candidate(
                kind,
                start,
                end,
                set().union(*(c.sources for c in cluster)),
                set().union(*(c.labels for c in cluster)),
            )
        )
    return sorted(kept_contacts + merged, key=lambda c: (c.start, c.end))


# ---------------------------------------------------------------- 탐지기


class CombinedDetector:
    source = "combined"

    def __init__(
        self,
        ner=None,
        pf=None,
        strategy=None,
        pf_threshold=None,
        strip_josa=None,
        strip_honorific=None,
        ner_window=None,
        keep_all_labels=False,
        config=None,
    ):
        self.config = config if isinstance(config, dict) else load_config(config)
        defaults = self.config["defaults"]
        self.strategy = strategy or defaults["strategy"]
        if self.strategy not in STRATEGIES:
            raise PrivacyError("invalid_combined_strategy", stage="detection")
        self.pf_threshold = (
            defaults["pf_threshold"] if pf_threshold is None else pf_threshold
        )
        if not 0.0 <= self.pf_threshold <= 1.0:
            raise PrivacyError("invalid_privacy_filter_threshold")
        self.strip_josa = defaults["strip_josa"] if strip_josa is None else strip_josa
        self.strip_honorific = (
            defaults["strip_honorific"] if strip_honorific is None else strip_honorific
        )
        self.ner_window = defaults["ner_window"] if ner_window is None else ner_window
        self.keep_all_labels = keep_all_labels
        self.routing = {k: list(v) for k, v in self.config["category_routing"].items()}
        needs = self.uses()
        if ("ner" in needs and ner is None) or ("pf" in needs and pf is None):
            raise PrivacyError("combined_model_missing", stage="detection")
        self.ner, self.pf = ner, pf
        self.priority = list(self.config["priority"]["order"])
        self.rules = self.config["josa"]["rules"]
        ext = self.config["ext_regex"]
        self.account = re.compile(ext["account"])
        self.account_min_digits = ext["account_min_digits"]
        self.rrn = re.compile(ext["rrn"])
        parts = [getattr(m, "model", None) for m in (ner, pf) if m is not None]
        self.model = "+".join(p or "unknown" for p in parts) or "regex"
        self.prompt_version = (
            f"combined-v1;strategy={self.strategy};pf_threshold={self.pf_threshold};"
            f"josa={'on' if self.strip_josa else 'off'};"
            f"honorific={'on' if self.strip_honorific else 'off'};"
            f"ner_window={'on' if self.ner_window else 'off'}"
        )
        self.identity = fingerprint(
            {
                "model": self.model,
                "parts": [getattr(m, "identity", None) for m in (ner, pf) if m],
                "prompt_version": self.prompt_version,
            }
        )
        self.trace = []
        self.metadata = {}
        self.discarded_mentions = []

    @staticmethod
    def needed_models(strategy, routing):
        if strategy in ROUTED:
            return {"ner", "pf"} & {s for sources in routing.values() for s in sources}
        return {"ner", "pf"}

    def uses(self):
        return self.needed_models(self.strategy, self.routing)

    @classmethod
    def from_dirs(
        cls, ner_directory=None, pf_directory=None, quantized=False, **options
    ):
        """필요한 모델만 한 번 불러온다."""
        from .ner import NERDetector
        from .privacy_filter import PrivacyFilterDetector

        config = options.get("config")
        config = config if isinstance(config, dict) else load_config(config)
        strategy = options.get("strategy") or config["defaults"]["strategy"]
        needs = cls.needed_models(strategy, config["category_routing"])
        if "ner" in needs and not ner_directory:
            raise PrivacyError("combined_requires_ner_dir", stage="detection")
        if "pf" in needs and not pf_directory:
            raise PrivacyError("combined_requires_pf_dir", stage="detection")
        ner = NERDetector(ner_directory, quantized) if "ner" in needs else None
        pf = PrivacyFilterDetector.from_dir(pf_directory) if "pf" in needs else None
        return cls(ner, pf, **{**options, "config": config})

    # ------------------------------------------------------------ 후보 수집

    def _ner(self, text):
        persons, discarded = [], []
        for category, start, end in self.ner.raw_spans(text, window=self.ner_window):
            kind = NER_MAPPED.get(category)
            if kind:
                persons.append(Candidate(kind, start, end, {"ner"}, {category}))
            else:
                discarded.append((category, start, end))
        return persons, discarded

    def _pf(self, text):
        names, contacts, discarded = [], [], []
        below = 0
        for kind, start, end, score in self.pf._spans(text):
            if kind in PF_ACTIVE or kind in PF_CONTACTS:
                if score < self.pf_threshold:
                    below += 1
                    continue
            if kind in PF_ACTIVE:
                names.append(Candidate(PF_ACTIVE[kind], start, end, {"pf"}, {kind}))
            elif kind in PF_CONTACTS:
                contacts.append((PF_CONTACTS[kind], start, end, kind))
            else:
                discarded.append((kind, start, end))
        self.metadata["pf_below_threshold"] = below
        return names, contacts, discarded

    def _contacts(self, text, pf_contacts, extended):
        found = [
            Candidate(kind, start, end, {"regex"}, {"rule"}, contact=True)
            for kind, start, end, _ in rule_mentions(text)
        ]
        if extended:
            for match in EXT_PHONE.finditer(text):
                start, end = match.span()
                if any(start < c.end and c.start < end for c in found):
                    continue
                found.append(
                    Candidate(
                        "PHONE", *match.span(), {"ext_regex"}, {"ext_phone"}, True
                    )
                )
        formats = {"PHONE": (PHONE, EXT_PHONE) if extended else (PHONE,)}
        formats["EMAIL"] = (EMAIL,)
        for kind, start, end, label in pf_contacts:
            if any(start < c.end and c.start < end for c in found):
                continue
            value = text[start:end]
            if not any(p.fullmatch(value) for p in formats[kind]):
                # 지원 형식이 아니면 토큰으로 바꿀 수 없으므로 원문이 넘어가지 않게 멈춘다.
                self.trace.append(
                    {
                        "event": "unsupported_contact_format",
                        "type": kind,
                        "start": start,
                    }
                )
                raise PrivacyError(
                    "privacy_filter_unsupported_contact", stage="detection"
                )
            found.append(Candidate(kind, start, end, {"pf"}, {label}, contact=True))
        return found

    def _reference(self, text, contacts):
        """ext 전용 계좌·주민번호. 마스킹 대상 밖이라 평가용 참고 구간으로만 남긴다."""
        spans = []
        for label, pattern in (
            ("regex_rrn", self.rrn),
            ("regex_account", self.account),
        ):
            for match in pattern.finditer(text):
                start, end = match.span()
                digits = sum(c.isdigit() for c in match.group())
                if label == "regex_account" and digits < self.account_min_digits:
                    continue
                if any(start < c.end and c.start < end for c in contacts):
                    continue
                if any(start < e and s < end for _, s, e in spans):
                    continue
                spans.append((label, start, end))
        return spans

    def _postprocess(self, text, item, events):
        start, end = item.start, item.end
        if self.strip_josa:
            start, end = strip_josa(text, start, end, self.rules)
        if self.strip_honorific and item.type == "PERSON":
            stripped = strip_honorific(text, start, end, self.config["honorific"])
            if stripped is None:
                events.append({"event": "title_only_dropped", "start": item.start})
                return None
            start, end = stripped
            if self.strip_josa:
                start, end = strip_josa(text, start, end, self.rules)
        if start >= end:
            return None
        return replace(item, start=start, end=end)

    # ------------------------------------------------------------ 탐지

    def detect(self, text):
        self.trace = []
        self.metadata = {}
        self.discarded_mentions = []
        needs = self.uses()
        ner_items, ner_other = self._ner(text) if "ner" in needs else ([], [])
        pf_names, pf_contacts, pf_other = (
            self._pf(text) if "pf" in needs else ([], [], [])
        )
        routing = self.strategy in ROUTED
        extended = self.strategy in EXTENDED
        use_pf_contacts = not routing or "pf" in sum(
            (self.routing.get(t, []) for t in CONTACT_TYPES), []
        )
        contacts = self._contacts(
            text, pf_contacts if use_pf_contacts else [], extended
        )
        if routing:
            # 종류별로 설정한 출처의 후보만 쓴다. 연락처 정규식은 항상 유지한다.
            names = [
                c
                for c in ner_items + pf_names
                if ("ner" in c.sources and "ner" in self.routing.get(c.type, []))
                or ("pf" in c.sources and "pf" in self.routing.get(c.type, []))
            ]
        elif self.strategy == "intersection":
            ner_people = [c for c in ner_items if c.type == "PERSON"]
            names = [c for c in ner_items if c.type != "PERSON"]
            for person in ner_people:
                hits = [
                    p for p in pf_names if p.start < person.end and person.start < p.end
                ]
                if hits:
                    names.append(person)
                    names.extend(hits)
        else:
            names = ner_items + pf_names
        events = []
        processed = []
        for item in names:
            result = self._postprocess(text, item, events)
            if result is not None:
                processed.append(result)
        merged = merge(
            text,
            processed + contacts,
            self.priority,
            self.rules,
            self.strip_josa,
            events,
        )
        mentions = []
        for index, item in enumerate(merged, 1):
            regex_only = item.sources <= {"regex"}
            mentions.append(
                Mention(
                    f"m{index}",
                    item.type,
                    text[item.start : item.end],
                    item.start,
                    item.end,
                    "rule" if regex_only else self.source,
                    None if regex_only else "+".join(sorted(item.labels)),
                )
            )
        last_end = 0
        for mention in mentions:
            # 병합 결과는 겹치지 않아야 한다. 어긋나면 원문이 넘어가지 않게 멈춘다.
            if mention.start < last_end:
                raise PrivacyError("overlapping_mentions", stage="alignment")
            last_end = mention.end
        self.trace.append({"events": events})
        self.metadata.update(
            {
                "strategy": self.strategy,
                "merged_clusters": sum(e["event"] == "merged" for e in events),
                "dropped": sum(e["event"].endswith("dropped") for e in events),
            }
        )
        if self.keep_all_labels:
            reference = ner_other + pf_other
            if extended:
                reference += self._reference(text, contacts)
            self.discarded_mentions = [
                Mention(f"x{i}", "OTHER", text[s:e], s, e, self.source, label)
                for i, (label, s, e) in enumerate(
                    sorted(reference, key=lambda r: (r[1], r[2])), 1
                )
            ]
        return mentions
