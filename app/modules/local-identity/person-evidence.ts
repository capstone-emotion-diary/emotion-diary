import type { Candidate } from './types.ts';

const ordinary = new Set(
  '그 그때 이 저 어제 오늘 내일 그날 지난 지금 우리 같은 사람 인물 동일인 다시 알고 보니 정말 사실 바로 같이 함께 서로 그냥 이번 저번 처음 하고 그리고 였어 이야'.split(
    ' ',
  ),
);

function words(text: string, names: string[]) {
  let value = text.normalize('NFKC').toLowerCase();
  for (const name of names) value = value.split(name).join(' ');
  const words = new Set<string>();
  for (const token of value.match(/[\p{L}\p{N}]+/gu) ?? []) {
    const stem = token.replace(
      /(?:에게서는|한테서는|에게서|에게|한테|으로부터|으로|에서|이랑|하고|까지|부터|은|는|이|가|을|를|에|와|과|도|야)$/u,
      '',
    );
    if (
      !stem ||
      ordinary.has(stem) ||
      /^(?:했|하였|이었|였|됐|있었|없었|했었|이다|해요|거야|했어)|^(?:했|해|한|준|된|게|거|랑|의|서|야|야말로)$/u.test(
        stem,
      )
    )
      continue;
    words.add(stem);
  }
  return words;
}

// A name is shared by homonyms. Require separate non-name cues from the current statement.
export function profileCues(text: string, candidates: Candidate[]) {
  const names = [
    ...new Set(candidates.flatMap((c) => [c.canonical, ...(c.aliases ?? [])])),
  ]
    .map((n) => n.normalize('NFKC').toLowerCase())
    .filter(Boolean)
    .sort((a, b) => b.length - a.length);
  const current = words(text, names);
  const profiles = candidates.map((c) =>
    words([c.label, ...(c.contexts ?? [])].filter(Boolean).join(' '), names),
  );
  function contains(words: Set<string>, cue: string) {
    if (words.has(cue)) return true;
    return (
      (cue.length >= 2 || cue === '밥') &&
      [...words].some((word) => word.startsWith(cue) || word.endsWith(cue))
    );
  }
  return profiles.map((profile, index) =>
    [...profile].filter(
      (cue) =>
        contains(current, cue) &&
        !profiles.some((other, i) => i !== index && contains(other, cue)),
    ),
  );
}

export function ordinaryEncounter(evidence: string, surface: string) {
  const remaining = words(evidence, [surface.normalize('NFKC').toLowerCase()]);
  return [...remaining].every((word) =>
    /^(?:밥|식사|아침|점심|저녁|먹(?:었|고|는|어|자|다)|만(?:났|나)|봤|보았|연락|통화|안부|우연히)/u.test(
      word,
    ),
  );
}
