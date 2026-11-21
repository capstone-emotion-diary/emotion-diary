# 로컬 최종 변경 검토 메모 (#16 / #18)

## 포함된 동작

1. topic_overlap 선행 필터 제거, 기존 E5 + terms() 순위 결합 유지.
2. 일기 확정·세션 종료·기억 수정 시 선행 임베딩. 기억 기능과 registry가 설정된 경우에 적용하며 저장 실패와 인덱스 실패를 분리한다.
3. SQLite 기본 캐시를 보호 기능 포함 float64 이진으로 선택. CONVERSATION_MEMORY_SQLITE_BINARY=false로 JSON 사용 가능. PostgreSQL/pgvector는 변경하지 않는다.
4. 검증 후 오프라인 변환, JSON 원본 보존, 손상 벡터 재생성.
5. 서버 LLM의 과거 기록 선택적 활용 정책, 회귀 테스트·재현 벤치마크·결과 요약.

## 이번 기본값 변경 후 검증

- 관련 테스트: 69 passed, 1 skipped, 1 deselected, 하위 검증 2개 통과.
- 확장 검사: 214 passed, 5 skipped, 3 deselected, 1 xfailed, 하위 검증 38개 통과. HTTP 테스트 3개는 기존 Windows asyncio socketpair 대기 때문에 제외했다.
- 확장 검사 실패 1개: AndroidConversationTest.test_mask_diary_restart_recall_exclude_over_http에서 로컬 HTTP 서버가 시작되지 않아 server.started 검증 실패. HTTP 기동 환경의 미해결 사항이며 전체 테스트 통과로 보고하지 않는다. 이 테스트 파일은 수정하지 않았다.
- lint와 git diff --check 통과.
- 환경변수를 생략한 실제 Runtime 서비스 경로: 기본 이진 선택, 1천 건 데이터에서 검색·확정·저장·수정·삭제·제외·새 프로세스 재시작 통과. JSON 약 239ms → 이진 약 151ms. 실제 배포 LLM은 고정 테스트 응답으로 대체했고 HTTP/UI를 테스트한 것은 아니다.
- 보호 기능 포함 벤치마크 실행 스모크: 새 1천 건 JSON fixture 준비 및 이진 변환·검색 성공.

## 배포 시 필요한 작업

기존 JSON 벡터가 있는 경우 앱 작성 프로세스를 멈추고 docs/binary-cache.md의 검증 변환을 실행한 뒤 시작한다. 변환 없이 시작해도 원문은 유지되지만 새 이진 캐시를 원문에서 다시 생성하므로 첫 검색 비용이 발생한다. 자동 변환이나 파괴적 원본 교체를 실행하지 않는다.

## 범위·제한

실제 서버 LLM에서의 #16 품질 검증, HTTP 기동 문제, 실제 모바일 성능은 완료로 주장하지 않는다. ANN은 측정 근거로 보류했다. 캐시 전체 유실 자동 작업자와 여러 서버 프로세스 경쟁은 구현하지 않았다. 자세한 조건과 데이터는 docs/search-scale-benchmark.md에 있다.

변경 내용은 현재 로컬 작업 브랜치에만 있다. commit, push, PR 생성, merge 및 이슈 상태 변경은 수행하지 않았다. PR 제목 예시: Improve semantic memory retrieval with preindexing and binary SQLite cache. 실제 완료 조건 판단에 맞춰 이슈 연결 문구를 작성한다.

새 기록 추가 조건의 단계별 지연·메모리 측정도 완료했다. docs/append-stage-memory.md 및 ai/evaluation/append-stage-memory.json에 결과와 실행 방법을 포함했다. 해당 측정 항목은 더 이상 미완료가 아니다. HTTP 기동 검증 제한은 그대로 남아 있다.
