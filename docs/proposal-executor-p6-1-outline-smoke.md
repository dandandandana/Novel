# P6.1 Outline-only DeepSeek Completion Smoke

## Primary result

`PRODUCTION_PROPOSAL_SEMANTIC_BACKEND_PASS`

The prior real Knowledge path remains accepted. P6.1 completed the missing real
Outline path with exactly one additional provider request and no Knowledge
invocation, retry, repair, publication, confirmation, or Production mutation.

## Timeout authority

Classification: `SMOKE_HARNESS_ONLY`.

The inherited 3-second timeout is
`tests/test_proposal_formal_path.py::_request`, where the deterministic local
test helper constructs `HTTPConnection(..., timeout=3)`. Production GUI
transport uses native `fetch` without that timeout. The P6.1 client used 75
seconds: the unchanged 60-second central Provider timeout, 5-second interaction
recovery grace, and a 10-second transport margin.

## Invocation evidence

| Item | Result |
|---|---|
| Formal Outline upload / analyze / proposal HTTP routes | PASS |
| Production Composition Root | PASS |
| Provider endpoint | `https://api.deepseek.com/chat/completions` |
| Logical profile / model | `balanced` / `deepseek-v4-flash` |
| Additional provider requests | 1 |
| Knowledge requests in P6.1 | 0 |
| `tools` field | OMITTED |
| Response mode | `{"type":"json_object"}` |
| Import ID | `oi-0ab07117a2a584bb52f8be56` |
| Command ID | `p6-1-outline-analyze` |
| Call ID | `call-61c0f2655ec1489682bdcebcdfd399e7` |
| Provider request ID | `c45161d7-c330-4d9e-af7d-5c0b7423229d` |
| Provider duration | 8,047 ms |
| HTTP analyze duration | 8,140 ms |
| Assistant content | NON-EMPTY; 928 characters; one JSON object |
| Assistant content SHA-256 | `ef9d0681b23d8e989eac7fbeaffad22fce994f79cc093f6a806267d2f279d62b` |
| Strict Outline parser | PASS |
| Semantic invariants | PASS |
| OutlineProposalAdapter | PASS; called after strict parsing |
| Domain-aware evidence checker | PASS; no findings |
| Final interaction state | `PROPOSAL_READY` |
| `active_call_id` | CLEARED |
| Attempt status / count | `SUCCEEDED` / 1 |
| Retry / repair count | 0 / 0 |

The server generated all four persisted Proposal document IDs with the
`outline-` prefix and supplied `operation_intention=add`,
`version_intention=auto_increment`, and `included=true`. The persisted upload
ID and SHA-256 match the immutable staged receipt.

## Evidence checker correction

`scripts/check_proposal_smoke_evidence.py` now checks the two editable Proposal
contracts separately. Outline checks its server defaults; Knowledge neither
requires nor accepts Outline-only operation/version defaults. The checker is
evidence-only and does not replace or weaken either strict Semantic parser.

Focused gate: `python -m pytest -q tests/test_proposal_smoke_evidence.py` →
2 passed.

## Safety and authority

| Assertion | Result |
|---|---|
| API key persisted or logged | NO |
| Proposal source text logged in interaction evidence | NO |
| Complete prompt logged | NO |
| Automatic retry, repair, or fallback | NO |
| Publish, confirmation, Planner, or transaction path | NO |
| Fixture formal data changed | NO |
| Production manifest | UNCHANGED; 814 entries |
| Production before/after digest | `00eccd9c7bf573c58b7ce0495d6c25bfbe5a3c2c6401242eeca2eee2d022d662` |
| Protected authority hashes | UNCHANGED; 10/10 |
| Writing Runtime / Approval / State Delta / Writeback | UNCHANGED |
| Outline Core / Knowledge Planner / Knowledge Transaction | UNCHANGED |

Protected before/after SHA-256 values:

| Path | SHA-256 |
|---|---|
| `novel_rag/runtime.py` | `969641a5adb154728cdfdd1ce4033f6075049e5236fd1c8368a223e36dfdac48` |
| `novel_rag/runtime_pipeline.py` | `1f95cfd5bb22807b1e61a80f8be6a9692b5058f7aa60dad4bbc6cd5b2a3a82c0` |
| `novel_rag/runtime_service.py` | `128da412ba54f1bd34b4b3907ea95675937866ce9bda8471dab4ed5f5fd25ff9` |
| `novel_rag/drafts.py` | `88cfbf669f90c6a16e20a9a8a3367cd7f473c18f63a15ddb02b40bc25625902e` |
| `novel_rag/writeback.py` | `4aff7074abac8cca865032bc0c48301aafaf8c9d2c71459d1e12b20337a7d74c` |
| `novel_rag/writeback_runtime.py` | `6b9881a0af08cb026addf6591e50765ad2be0687d32d4a7804df1a9eb651ec65` |
| `novel_rag/outline.py` | `26f1da9d341e7bb1eec1eebf12381a6d8ccdbe2cf40d737e15dde017e17d0b90` |
| `novel_rag/outline_middleware/planning.py` | `36902dc45bdf14eeab438c6402554a4594174fcc59e15a7502f68261bb877890` |
| `novel_rag/knowledge/planner.py` | `e67269dda5878ff8b516832d6d79cee817cc62335f621c26575700db084d8405` |
| `novel_rag/knowledge/transaction.py` | `07f49a9648360d8333ebbea73eae7da611808f3053fcbd65cbfe7204fe007e7e` |

These are the same protected bytes that P6 compared with the pre-P0 baseline.

## Independent audit

The read-only `luna_worker` audit returned PASS. It independently confirmed the
smoke-only timeout, one Outline request, zero Knowledge calls, formal routing,
production composition, strict parse-before-Adapter ordering, no retry/repair,
safe state completion, no leakage, and unchanged Production/protected hashes.
It performed no writes, network requests, tests, or model calls.
