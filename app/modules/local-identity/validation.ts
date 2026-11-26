import type { LinkBundle, LinkPlan } from './types.ts';

function record(value: unknown): Record<string, unknown> {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) {
    throw new Error('invalid_link_object');
  }
  return value as Record<string, unknown>;
}

export function validateBundle(bundle: LinkBundle): void {
  const points = Array.from(bundle.text);
  if (
    points.length > 2200 ||
    bundle.mentions.length > 8 ||
    Array.from(JSON.stringify(bundle)).length > 10000
  ) {
    throw new Error('link_input_budget_exceeded');
  }
  let previousEnd = 0;
  const seen = new Set<string>();
  for (const m of bundle.mentions) {
    if (
      seen.has(m.mention_id) ||
      !m.mention_id ||
      !['PERSON', 'ORGANIZATION'].includes(m.type) ||
      !Number.isInteger(m.start) ||
      !Number.isInteger(m.end) ||
      m.start < previousEnd ||
      m.end <= m.start ||
      m.end > points.length ||
      points.slice(m.start, m.end).join('') !== m.surface ||
      m.candidates.length > 10 ||
      new Set(m.candidates.map((c) => c.entity_id)).size !==
        m.candidates.length ||
      m.candidates.some((c) => !c.entity_id || (c.type && c.type !== m.type))
    ) {
      throw new Error('invalid_link_bundle');
    }
    seen.add(m.mention_id);
    previousEnd = m.end;
  }
}

export function validateDecisions(
  value: unknown,
  bundle: LinkBundle,
): LinkPlan[] {
  validateBundle(bundle);
  const root = record(value);
  if (
    Object.keys(root).join() !== 'decisions' ||
    !Array.isArray(root.decisions)
  ) {
    throw new Error('invalid_link_decisions');
  }
  if (root.decisions.length !== bundle.mentions.length) {
    throw new Error('invalid_link_coverage');
  }
  const plans: LinkPlan[] = [];
  for (const [i, mention] of bundle.mentions.entries()) {
    const d = record(root.decisions[i]);
    if (
      Object.keys(d).sort().join() !== 'action,evidence,mention_id,target' ||
      Object.values(d).some((v) => typeof v !== 'string') ||
      d.mention_id !== mention.mention_id
    ) {
      throw new Error('invalid_link_decision');
    }
    const evidence = d.evidence as string;
    const target = d.target as string;
    if (Array.from(evidence).length > 160 || !bundle.text.includes(evidence)) {
      throw new Error('invalid_link_evidence');
    }
    let plan: LinkPlan = {
      mentionId: mention.mention_id,
      action: 'unresolved',
      evidence,
    };
    switch (d.action) {
      case 'link_existing':
        if (!mention.candidates.some((c) => c.entity_id === target)) {
          throw new Error('link_target_not_in_candidates');
        }
        plan = { ...plan, action: 'existing', entityId: target };
        break;
      case 'link_mention': {
        const previous = plans.findIndex((p) => p.mentionId === target);
        if (previous < 0 || bundle.mentions[previous].type !== mention.type) {
          throw new Error('invalid_link_antecedent');
        }
        plan = {
          ...plans[previous],
          mentionId: mention.mention_id,
          evidence,
        };
        break;
      }
      case 'create_new':
        if (target) throw new Error('invalid_new_link_target');
        if (
          !/^(그\s+사람|이\s+사람|걔|그녀|그분|우리\s+팀장|엄마)$/.test(
            mention.surface,
          )
        ) {
          plan = {
            ...plan,
            action: 'new',
            newGroup: mention.mention_id,
            canonical: mention.surface,
          };
        }
        break;
      case 'unresolved':
        if (target) throw new Error('invalid_link_action');
        break;
      default:
        throw new Error('invalid_link_action');
    }
    if (d.action === 'create_new' && plan.action === 'new') {
      const before = Array.from(bundle.text)
        .slice(Math.max(0, mention.start - 40), mention.start)
        .join('');
      const explicitNew =
        /(?:처음\s*(?:만난|소개받은)|새로\s*만난|새\s*(?:회사|기관)|다른\s*(?:사람(?:인)?\s*)?)\s*$/.test(
          before,
        );
      const possibleAlias = bundle.mentions
        .slice(0, i)
        .some(
          (previous, at) =>
            previous.type === mention.type &&
            Math.min(
              Array.from(previous.surface).length,
              Array.from(mention.surface).length,
            ) >= 2 &&
            (previous.surface.endsWith(mention.surface) ||
              mention.surface.endsWith(previous.surface)) &&
            plans[at].action === 'new',
        );
      if (possibleAlias && !explicitNew)
        plan = {
          mentionId: mention.mention_id,
          action: 'unresolved',
          evidence,
        };
    }
    if (plan.action === 'existing' || d.action === 'link_mention') {
      const before = Array.from(bundle.text)
        .slice(Math.max(0, mention.start - 40), mention.start)
        .join('');
      if (
        /(?:처음\s*(?:만난|소개받은)|새로\s*만난|새\s*(?:회사|기관)|다른\s*(?:사람(?:인)?\s*)?)\s*$/.test(
          before,
        )
      ) {
        plan = {
          mentionId: mention.mention_id,
          action: 'unresolved',
          evidence,
        };
      }
      if (
        d.action === 'link_existing' &&
        /^(그\s+사람|이\s+사람|걔|그녀|그분|우리\s+팀장|엄마)$/.test(
          mention.surface,
        )
      ) {
        const profile = mention.candidates.find((c) => c.entity_id === target)!;
        let anchored = [profile.canonical, ...(profile.aliases ?? [])].some(
          (name) =>
            name &&
            !/^(그\s+사람|이\s+사람|걔|그녀|그분|우리\s+팀장|엄마)$/.test(
              name,
            ) &&
            bundle.text.includes(name),
        );
        const role =
          mention.surface === '엄마'
            ? '엄마'
            : mention.surface.includes('팀장')
              ? '팀장'
              : null;
        const roleMatches = mention.candidates.filter(
          (c) => role && c.label?.includes(role),
        );
        let sessionAnchor =
          profile.recent_in_session &&
          mention.candidates.filter((c) => c.recent_in_session).length === 1 &&
          (profile.contexts ?? []).some((previous) =>
            [profile.canonical, ...(profile.aliases ?? [])].some(
              (name) =>
                name &&
                !/^(그\s+사람|이\s+사람|걔|그녀|그분|우리\s+팀장|엄마)$/.test(
                  name,
                ) &&
                previous.includes(name),
            ),
          );
        if (/누군지.{0,15}모르/.test(bundle.text))
          anchored = sessionAnchor = false;
        if (
          !anchored &&
          !sessionAnchor &&
          !(roleMatches.length === 1 && roleMatches[0].entity_id === target)
        )
          plan = {
            mentionId: mention.mention_id,
            action: 'unresolved',
            evidence,
          };
      }
    }
    if (!evidence || mention.alias_overflow) {
      plan = { mentionId: mention.mention_id, action: 'unresolved', evidence };
    }
    if (d.action === 'link_mention') plan.antecedentId = target;
    plans.push(plan);
  }
  return plans;
}

// Python의 코드 포인트 오프셋을 JS/Kotlin UTF-16 인덱스로 바꿀 때 사용한다.
export function codePointToUtf16(text: string, offset: number): number {
  const points = Array.from(text);
  if (!Number.isInteger(offset) || offset < 0 || offset > points.length) {
    throw new Error('invalid_code_point_offset');
  }
  return points.slice(0, offset).join('').length;
}
