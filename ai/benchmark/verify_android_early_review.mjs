// Replay the production Android routing policy against measured device spans.
// Usage: node verify_android_early_review.mjs SUITE PC_ROWS DEVICE_ROWS TRIPLETS OUT
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { basename } from 'node:path';

import { BackgroundPipeline } from '../../app/modules/local-identity/pipeline.ts';
import { emptyMemory } from '../../app/modules/local-identity/pipeline-types.ts';

const [suitePath, pcPath, devicePath, tripletsPath, out] =
  process.argv.slice(2);
if (!out) throw new Error('expected SUITE PC_ROWS DEVICE_ROWS TRIPLETS OUT');
const read = (path) => JSON.parse(readFileSync(path, 'utf8'));
const sha = (value) => createHash('sha256').update(value).digest('hex');
const cases = read(suitePath);
const pc = read(pcPath).input;
const device = read(devicePath);
const measured = device.results.filter((r) => r.suite === 'original');
const benchmark = read(tripletsPath).quality.early;
const ids = (rows) => rows.map((r) => r.id);
assert.equal(cases.length, 120);
assert.equal(new Set(ids(cases)).size, cases.length);
assert.deepEqual(ids(pc), ids(cases));
assert.deepEqual(ids(measured), ids(cases));

const names = (spans) =>
  spans.filter(([type]) => type === 'PERSON' || type === 'ORGANIZATION');
const earlyIds = [],
  errors = {};
let judgeCalls = 0,
  exactRawSpanMatches = 0;
for (const [index, c] of cases.entries()) {
  const s26 = measured[index].spans;
  const raw = names(s26);
  assert.deepEqual(raw, names(pc[index].detector_spans), c.id);
  if (JSON.stringify(s26) === JSON.stringify(pc[index].detector_spans))
    exactRawSpanMatches++;

  let state = emptyMemory(),
    revision = 0,
    calls = 0,
    nextId = 0;
  const storage = {
    async read() {
      return { revision, state: structuredClone(state) };
    },
    async compareAndSwap(_, previous, updated) {
      if (previous !== revision) return false;
      state = updated;
      revision++;
      return true;
    },
    async vector() {
      return null;
    },
    async cacheVector() {},
  };
  const runtime = {
    modelIdentity: 'routing-audit',
    encoderIdentity: 'routing-audit',
    hash: async (value) => sha(value),
    uuid: () => 'e' + ++nextId,
    embed: async () => [1, 0],
    async detectEntities(text) {
      const points = Array.from(text);
      return raw.map(([type, start, end]) => ({
        type,
        start,
        end,
        surface: points.slice(start, end).join(''),
      }));
    },
    async decide(bundle) {
      calls++;
      return bundle.mentions.map((m) => ({
        mentionId: m.mention_id,
        action: 'unresolved',
        evidence: '',
      }));
    },
  };
  const pipeline = new BackgroundPipeline(storage, runtime);
  for (const e of c.registry)
    await pipeline.register('audit', e.type, e.canonical, e.label, e.aliases);
  try {
    const p = await pipeline.prepare('audit', c.id, 'audit', c.text);
    if (!calls && p.bundle.mentions.length) {
      assert.equal(p.bundle.mentions.length, 1);
      assert.deepEqual(p.plans, [
        {
          mentionId: p.bundle.mentions[0].mention_id,
          action: 'unresolved',
          evidence: '',
        },
      ]);
      earlyIds.push(c.id);
    }
  } catch (error) {
    if (error.message !== pc[index].error) throw error;
    errors[c.id] = error.message;
  }
  judgeCalls += calls;
}
assert.deepEqual(earlyIds, benchmark.early_skip_ids);
assert.deepEqual(errors, benchmark.error_ids);
assert.equal(judgeCalls, benchmark.judge_calls);
const inputs = [suitePath, pcPath, devicePath, tripletsPath].map((path) => ({
  file: basename(path),
  sha256: sha(readFileSync(path)),
}));
writeFileSync(
  out,
  JSON.stringify(
    {
      cases: cases.length,
      scope:
        'Android TypeScript routing replay on a Node host. S26 recorded NER spans, original fixture registries, synthetic embeddings and unresolved responses for requested judge calls. No on-device timing or model decision accuracy is measured by this replay.',
      detectorDevice: device.model,
      androidVersion: device.android,
      detectorSpanMatchesPC: {
        personAndOrganization: cases.length,
        includingContacts: exactRawSpanMatches,
      },
      earlyHoldIds: earlyIds,
      earlyHoldCount: earlyIds.length,
      judgeCalls,
      errors,
      inputs,
    },
    null,
    2,
  ) + '\n',
);
