# Issue #16: lexical gate removal experiment

## Scope

Local branch: `fix/issue-16-semantic-candidates`. Based on the #17 fix; no push or PR.
The only retrieval behavior change removes the mandatory `topic_overlap` gate. Access, restoration, correction, exclusion, dense similarity threshold (0.84), relative score margin, lexical ranking and RRF are unchanged. `topic_overlap` itself remains available elsewhere.

## Candidate flow

User/registry source selection -> memory policies and entity/restoration eligibility -> cached E5 vectors (create missing vectors on request) -> dense top 20 and lexical top 20 -> existing reciprocal-rank fusion -> existing dense threshold/margin -> up to 3 records within 6,000 characters.
A record can now reach dense search without sharing surface words. A lexical-only candidate outside dense top 20 still fails the existing final dense-similarity check; this experiment does not redesign that behavior.

## Real E5 quality experiment

Model: intfloat/multilingual-e5-small, pinned local ONNX INT8 manifest; CPU, 2 threads. Fixed 20 handcrafted single-source/query cases: 12 positive and 8 negative. Includes synonyms, inflections, omitted people, unrelated topics and shared-word negatives. This is a diagnostic sample, not general accuracy or multi-source corpus recall.

| Mode | Positive hits | False positives |
|---|---:|---:|
| before | 5/12 | 1/8 |
| after | 10/12 | 3/8 |

The lunch/meal pair is recovered (similarity ~0.858). However, same-person presentation/car-repair (~0.873) and lunch/math-test (~0.882) pairs become false positives. A generic threshold increase would also reject valid synonym matches near 0.842-0.870. No threshold was tuned on these examples.

## Retrieval timings

Actual project E5 encoder and SQLiteVectorIndex; fixture source provider. Source database reads are excluded. The synthetic corpus has 10% presentation records and 90% other topics. Baseline uses the exact same #17-normalized text processing, differing only in the mandatory gate. No per-text embedding memoization is added. Model is loaded once and excluded from timings; each request includes query inference.

| Records | Mode | Empty vector cache (ms, 1 sample) | Cached median (ms, 10 samples) | Cached p95 (ms) | Cold document embeddings |
|---:|---|---:|---:|---:|---:|
| 10 | before | 16.6 | 6.7 | 8.0 | 1 |
| 10 | after | 52.8 | 6.1 | 7.3 | 10 |
| 100 | before | 65.6 | 18.6 | 19.9 | 10 |
| 100 | after | 390.4 | 16.8 | 17.7 | 100 |
| 1000 | before | 571.0 | 130.0 | 134.9 | 100 |
| 1000 | after | 3981.1 | 122.3 | 125.2 | 1000 |

Repeated queries generate zero document embeddings, but all sources are still processed before the gate and vector access has overhead. Warm timing differences do not establish a speed improvement. Cold indexing grows from 100 to 1,000 model calls at 1,000 records; ~4 seconds is an interactive latency concern. No mobile or server end-to-end performance claim is made; no acceptable latency target has been agreed.

## Reproduce

From `ai`, with numpy/onnxruntime/tokenizers installed and TEMP pointing at a writable location:
```text
python -B -m unittest discover -s tests -p test_conversation_semantic_candidates.py -v
python -B scripts/evaluate_semantic_candidates.py --repo C:\Capstone --model <verified-E5-directory> --out <result.json>
```

## Status against issue acceptance criteria

1. Surface-different records reach semantic candidates: targeted fixture test passes; real lunch/meal case recovered.
2. Candidate generation/fusion order: documented above.
3. Omitted people, synonyms, inflections and negative controls: evaluated; regressions found in false positives.
4. Access and policy conditions: targeted tests preserve unrestorable/different-person/exclusion/correction rules. Existing service integration suite result is recorded separately.
5. Fixture and actual E5 comparison: performed for retrieval quality and cold/warm timings, with limitations above.

**Not ready to declare #16 solved or recommend merging:** semantic admission improves but final topical precision regresses, and cold indexing needs latency mitigation. Next work should validate a topical relevance signal that is not dominated by shared masking tokens, plus pre-indexing/incremental indexing. Those are follow-up design choices, not implemented here.

## Regression results

- New semantic candidate tests: 9 passed (real SQLite vector index, controlled fixture vectors).
- Full local pytest suite: 185 passed, 5 skipped, 1 expected failure, 38 subtests passed; 1 failure in `test_cli_talk_then_restart_then_cross_session_recall` during temporary SQLite cleanup (`WinError 32`).
- Re-running that failing test with the pre-change mandatory gate restored **in memory only** reproduces the same cleanup failure. Source files were not reverted. This indicates the observed failure is not introduced by gate removal.
- `ruff check .`, `ruff format --check .` and `git diff --check` pass.
- No Bedrock calls, GitHub writes, commits, push or PR were made for this experiment.
