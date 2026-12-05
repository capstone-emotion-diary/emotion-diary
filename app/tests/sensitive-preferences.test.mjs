import assert from 'node:assert/strict';
import test from 'node:test';
import { sensitivePreferences } from '../src/settings/sensitivePreferences.ts';

test('실패한 민감정보 변경은 이전 정책을 유지하고 연속 저장과 재로딩은 요청 순서를 따른다', async () => {
  const store = new Map();
  let fail = false;
  const settings = sensitivePreferences({
    getItem: async (key) => store.get(key) ?? null,
    setItem: async (key, value) => {
      if (fail) throw Error('full');
      store.set(key, value);
    },
  });
  await settings.save('one', 'health', 'notify');
  assert.equal(await settings.loadGeneralization('one'), false);
  await settings.saveGeneralization('one', true);
  assert.equal(await settings.loadGeneralization('one'), true);
  assert.equal(await settings.loadGeneralization('two'), false);
  fail = true;
  await assert.rejects(settings.saveGeneralization('one', false), /full/);
  assert.equal(await settings.loadGeneralization('one'), true);
  await assert.rejects(settings.save('one', 'health', 'mask'), /full/);
  assert.equal((await settings.load('one')).health, 'notify');
  fail = false;
  await settings.saveGeneralization('one', false);
  assert.equal(await settings.loadGeneralization('one'), false);
  const first = settings.save('one', 'health', 'meaning');
  const second = settings.save('one', 'religion', 'mask');
  const last = settings.save('one', 'health', 'mask');
  const reloaded = settings.load('one');
  await Promise.all([first, second, last]);
  assert.deepEqual(await reloaded, {
    health: 'mask',
    religion: 'mask',
    politics: 'meaning',
    other: 'mask',
  });
  assert.equal((await settings.load('two')).health, 'meaning');
  store.set('bad', 'not json');
  await assert.rejects(settings.load('bad'));
  assert.deepEqual(await settings.save('bad', 'other', 'meaning'), {
    health: 'mask',
    religion: 'mask',
    politics: 'mask',
    other: 'meaning',
  });
});
