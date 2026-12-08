import { ordinaryEncounter } from './person-evidence.ts';
import type { LinkBundle, LinkMention, LinkPlan } from './types.ts';

export const personReference =
  /^(그\s+사람|이\s+사람|걔|그녀|그분|우리\s+팀장|엄마)$/u;

export function explicitlyNew(text: string, start: number) {
  const before = Array.from(text)
    .slice(Math.max(0, start - 40), start)
    .join('');
  return /(?:처음\s*(?:만난|소개받은)|새로\s*만난|새\s*(?:회사|기관)|다른\s*(?:사람(?:인)?\s*)?)\s*$/.test(
    before,
  );
}

/** Old pending decisions and failed evidence checks allocate an independent ID. */
export function resolvePersonPlans(bundle: LinkBundle, plans: LinkPlan[]) {
  const resolved: LinkPlan[] = [];
  for (const [index, plan] of plans.entries()) {
    const mention = bundle.mentions[index];
    let choice = plan;
    if (mention.type === 'PERSON' && !plan.requiresAliasReview) {
      const antecedent =
        plan.antecedentId &&
        resolved.find((p) => p.mentionId === plan.antecedentId);
      if (antecedent && !explicitlyNew(bundle.text, mention.start)) {
        choice = {
          ...antecedent,
          mentionId: plan.mentionId,
          antecedentId: plan.antecedentId,
          evidence: plan.evidence,
        };
      } else if (plan.action === 'unresolved') {
        choice = {
          mentionId: plan.mentionId,
          action: 'new',
          newGroup: plan.mentionId,
          canonical: mention.surface,
          evidence: plan.evidence,
        };
      }
    }
    resolved.push(choice);
  }
  return resolved;
}

const instruction =
  '두 발언에서 이름이 가려진 사람이 한 구체적인 행동을 각각 짧게 쓰세요. 같은 사건의 같은 당사자면 일치, 다른 당사자이거나 알 수 없으면 다름으로 분류하세요.';
const comparisonGrammar =
  'root ::= "활동 1: " [^\\n]{1,32} "\\n활동 2: " [^\\n]{1,32} "\\n분류: " ("일치" | "다름")';

export function localEvidence(bundle: LinkBundle, m: LinkMention) {
  const index = bundle.mentions.indexOf(m);
  const chars = Array.from(bundle.text);
  const start = Math.max(bundle.mentions[index - 1]?.end ?? 0, m.start - 48);
  const end = Math.min(
    bundle.mentions[index + 1]?.start ?? chars.length,
    m.end + 64,
  );
  const left = chars
    .slice(start, m.start)
    .join('')
    .split(/[.!?。！？\n“”"]/u)
    .pop()!;
  const right = chars
    .slice(m.end, end)
    .join('')
    .split(/[.!?。！？\n“”"]/u)[0];
  return (left + m.surface + right).trim();
}

export async function verifyPersonChoices(
  bundle: LinkBundle,
  plans: LinkPlan[],
  judge: (system: string, prompt: string, grammar: string) => Promise<string>,
  previousTurn?: string,
) {
  for (const [index, plan] of plans.entries()) {
    const m = bundle.mentions[index];
    const reference = personReference.test(m.surface);
    if (
      m.type !== 'PERSON' ||
      plan.antecedentId ||
      (reference && plan.action !== 'existing')
    )
      continue;
    const candidates = m.candidates.filter(
      (c) => personReference.test(m.surface) || c.alias_match,
    );
    const evidence = localEvidence(bundle, m);
    const preceding =
      evidence === m.surface && previousTurn?.includes(m.surface)
        ? previousTurn
        : undefined;
    const makeNew = () => ({
      mentionId: plan.mentionId,
      action: 'new' as const,
      canonical: m.surface,
      newGroup: plan.mentionId,
      evidence,
    });
    if (
      m.alias_overflow ||
      !candidates.some((c) => c.label || c.contexts?.length) ||
      (reference && ordinaryEncounter(evidence, m.surface)) ||
      (evidence === m.surface && !preceding)
    ) {
      plans[index] = makeNew();
      continue;
    }
    const aliases = [
      ...new Set([
        m.surface,
        ...candidates.flatMap((c) => [c.canonical, ...(c.aliases ?? [])]),
      ]),
    ]
      .filter(Boolean)
      .sort((a, b) => b.length - a.length);
    const mask = (text: string) => {
      for (const alias of aliases) text = text.split(alias).join('○○');
      return text.replace(/</g, '＜');
    };
    const statement = mask(preceding ?? evidence);
    const agrees = async (first: string, second: string) => {
      const answer = await judge(
        instruction,
        '발언 1: ' + first + '\n발언 2: ' + second,
        comparisonGrammar,
      );
      return answer.trim().split('\n').at(-1) === '분류: 일치';
    };
    let chosen: string | undefined;
    // Names cannot distinguish homonyms. Ask for a grounded comparison of each
    // profile, accepting a unique match that survives swapping the excerpts.
    for (const candidate of candidates) {
      const observations = [candidate.label, ...(candidate.contexts ?? [])]
        .filter((value): value is string => !!value)
        .map(mask)
        .filter((value) => value.trim() !== '○○');
      const profile = [...new Set(observations)].join(' ');
      if (
        !profile ||
        !(await agrees(statement, profile)) ||
        !(await agrees(profile, statement))
      )
        continue;
      if (chosen || (reference && candidate.entity_id !== plan.entityId)) {
        chosen = undefined;
        break;
      }
      chosen = candidate.entity_id;
    }
    plans[index] = chosen
      ? {
          mentionId: m.mention_id,
          action: 'existing',
          entityId: chosen,
          contextVerified: true,
          evidence,
        }
      : makeNew();
  }
  return plans;
}
