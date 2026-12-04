// 기기에서 도움말을 제안한다. 이 결과는 저장하거나 전송하지 않는다.
const helpExpressions =
  /(?:죽고\s*싶(?:다|어|네|어요)|삶을\s*끝내고\s*싶|자살(?:하고\s*싶|할\s*(?:거|까|생각|계획))|나(?:를|에게)\s*해치고\s*싶|스스로(?:를)?\s*해치고\s*싶|자해(?:하고\s*싶|할\s*것\s*같))/u;
export function shouldOfferSupport(text: string): boolean {
  return helpExpressions.test(text.normalize('NFKC'));
}
