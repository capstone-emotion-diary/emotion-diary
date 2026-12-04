import test from 'node:test';
import assert from 'node:assert/strict';
import { shouldOfferSupport } from '../src/conversation/safety.ts';
test('도움 요청 표현과 교육 안내를 구별한다', () => {
  assert.equal(shouldOfferSupport('요즘 스스로를 해치고 싶어.'), true);
  assert.equal(shouldOfferSupport('오늘 자해하고 싶어.'), true);
  assert.equal(shouldOfferSupport('자살예방 교육을 들었다.'), false);
  assert.equal(shouldOfferSupport('오늘 과제하기 싫다.'), false);
});
