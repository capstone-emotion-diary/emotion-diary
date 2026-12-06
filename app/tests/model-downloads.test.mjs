import assert from 'node:assert/strict';
import test from 'node:test';
import { requiredModel } from '../src/settings/modelDownloads.ts';

function states(identity, generalization) {
  return {
    identity: { status: identity, completedBytes: 0, totalBytes: 100 },
    generalization: {
      status: generalization,
      completedBytes: 0,
      totalBytes: 100,
    },
  };
}

test('기기 모델 상태를 확인하기 전에는 의존 기능을 열지 않는다', () => {
  assert.equal(requiredModel(undefined, 'identity'), 'identity');
  assert.equal(requiredModel(undefined, 'generalization'), 'generalization');
});

test('선택한 기능에 필요한 모델만 준비되면 사용할 수 있다', () => {
  for (const status of ['missing', 'downloading', 'error']) {
    const identityOnly = states('ready', status);
    assert.equal(requiredModel(identityOnly, 'identity'), undefined);
    assert.equal(
      requiredModel(identityOnly, 'identity', 'generalization'),
      'generalization',
    );
    const generalizationOnly = states(status, 'ready');
    assert.equal(
      requiredModel(generalizationOnly, 'generalization'),
      undefined,
    );
    assert.equal(
      requiredModel(generalizationOnly, 'identity', 'generalization'),
      'identity',
    );
  }
  assert.equal(
    requiredModel(states('ready', 'ready'), 'identity', 'generalization'),
    undefined,
  );
});
