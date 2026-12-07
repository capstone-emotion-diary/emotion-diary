import assert from 'node:assert/strict';
import test from 'node:test';
import { generalizationPreferences } from '../src/settings/generalizationPreferences.ts';

test('문장 추상화 설정은 기존 값을 읽고 요청 순서와 계정 범위를 유지한다', async () => {
  const store = new Map([
    ['generalization/emotion-diary/settings/v1/account', 'on'],
  ]);
  let fail = false;
  const settings = generalizationPreferences({
    getItem: async (key) => store.get(key) ?? null,
    setItem: async (key, value) => {
      if (fail) throw Error('full');
      store.set(key, value);
    },
  });
  const account = 'emotion-diary/settings/v1/account';
  assert.equal(await settings.load(account), true);
  assert.equal(await settings.load('other'), false);
  fail = true;
  await assert.rejects(settings.save(account, false), /full/);
  assert.equal(await settings.load(account), true);
  fail = false;
  const writes = [settings.save(account, false), settings.save(account, true)];
  const loaded = settings.load(account);
  await Promise.all(writes);
  assert.equal(await loaded, true);
  store.set('generalization/bad', 'broken');
  await assert.rejects(settings.load('bad'), /invalid_generalization_setting/);
});
