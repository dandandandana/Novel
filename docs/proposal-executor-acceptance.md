# Proposal Executor Acceptance

## Current phase

P0 ACCEPTED: `PROVIDER_SELECTED_WITH_SERVER_STRICT_VALIDATION`

P1-P5 ACCEPTED: `PROPOSAL_DETERMINISTIC_FOUNDATION_PASS`.

P6 initially returned `P6_PARTIAL`. P6.1 completed the authorized Outline-only
gap. Current result: `PRODUCTION_PROPOSAL_SEMANTIC_BACKEND_PASS`.

## P0 assertions

| Assertion | Result |
|---|---|
| One concrete provider selected | YES |
| No tools declared or enabled | YES |
| DeepSeek JSON Object mode selected | YES |
| Provider-native Schema claimed | NO |
| Server strict Semantic validation required | YES |
| Anthropic-compatible endpoint selected | NO |
| Multi-provider registry/factory/fallback | NO |
| Production mutation | NO |

## P1 acceptance

| Assertion | Result |
|---|---|
| Frozen source/context/failure/diagnostics contracts | YES |
| Source text excluded from repr and safe diagnostics | YES |
| Deterministic UTF-8 input-size rejection | YES |
| Outline and Knowledge Semantic Results separated | YES |
| Empty/malformed/non-object output fails before Adapter | YES |
| Unknown root/nested fields rejected | YES |
| Required/enum/type/count/length constraints enforced | YES |
| Duplicate temporary key/missing parent/parent cycle rejected | YES |
| Model authority fields absent | YES |
| Strict domain update requests generated to TypeScript | YES |
| Internal Semantic contracts absent from TypeScript | YES |
| Free `ProposalCommandRequest.proposal` removed | YES |
| Immutable selector duplicate/unknown/missing checks | YES |
| Stale snapshot token required by GUI update contract | YES |
| Frontend clients use strict generated contracts | YES |
| P1 focused Python gate | 34 passed |
| Existing Outline/Knowledge/GUI regression | 56 passed |
| GUI TypeScript check | PASS |
| Brooks-Lint PR Review | 100/100; no remaining findings |

The changed-scope Brooks review initially exposed contract propagation between
the new backend wire shape and the existing frontend clients. The clients and
views were updated before phase acceptance; generated files were excluded from
manual review and verified by the generator check.

## P4 acceptance

| Assertion | Result |
|---|---|
| DeepSeek client centrally composed into both formal executors | YES |
| Missing/invalid server configuration fails closed | YES |
| API key absent from GUI/state/diagnostics | YES |
| Analyze/retry request requires snapshot token | YES |
| Provider call occurs outside long-lived interaction lock | YES |
| `active_call_id` CAS rejects late results | YES |
| Failure reaches `ANALYSIS_FAILED` with retry/cancel | YES |
| Knowledge lifecycle remains owned by `KnowledgeService` | YES |
| Registry/factory/fallback introduced | NO |
| Focused Python gate | 97 passed |
| GUI TypeScript check | PASS |
| Real provider smoke | NOT RUN |

## P5 acceptance

| Assertion | Result |
|---|---|
| Formal HTTP upload → analyze → editable Outline Proposal | YES |
| Formal HTTP upload → analyze → editable Knowledge Proposal | YES |
| Fake is used only at ProposalModelClient seam | YES |
| Real Executor, parser and Adapter are exercised | YES |
| Schema failure normalizes to `ANALYSIS_FAILED` | YES |
| Legacy lambda/per-command executor acceptance bypasses removed | YES |
| GUI analyze/retry sends snapshot token | YES |
| GUI displays safe provider configuration/readiness | YES |
| GUI accepts or transmits API key | NO |
| Proposal focused backend gate | 159 passed |
| Related GUI gate | 21 passed; TypeScript PASS |
| Independent read-only Luna audit | PASS after parent baseline resolution |
| Final deterministic repository regression | 595 passed |
| Production before/after manifest | UNCHANGED; 814 entries, exact digest match |
| Protected authority SHA baseline | UNCHANGED; 10/10 exact match |

## P6.1 acceptance

| Assertion | Result |
|---|---|
| Timeout classification | `SMOKE_HARNESS_ONLY` |
| Additional real-provider attempts | 1 Outline; 0 Knowledge |
| Formal Outline HTTP / production composition | PASS |
| Assistant JSON / strict parser / invariants / Adapter | PASS |
| Final state / active call | `PROPOSAL_READY` / CLEARED |
| Domain-aware evidence checker | 2 focused tests passed |
| Retry / repair / fallback | NO |
| Publish / confirmation / transaction | NO |
| Independent read-only Luna audit | PASS |
| Production manifest | UNCHANGED; 814 entries, exact digest match |
| Protected authority hashes | UNCHANGED; 10/10 |
| Disposable P5 test directories | CLEANED |
| P6 real provider smoke | NOT RUN IN P4/P5; later bounded P6 recorded below |

## P6 acceptance

| Assertion | Result |
|---|---|
| Exact real-provider attempts | 2: 1 Outline, 1 Knowledge |
| Knowledge formal path | PASS; strict parser, invariants and Adapter passed |
| Outline formal path | INCONCLUSIVE; local 3-second HTTP client timeout |
| Outline recovery | PASS; `ANALYSIS_FAILED`, `active_call_id` cleared, retry projected |
| Automatic retry or repair | NO |
| Tools declared | NO |
| JSON Object mode | YES |
| Secret/source/prompt leakage | NO |
| Publish/confirmation/transaction | NO |
| Independent read-only Luna audit | `P6_PARTIAL`; safety boundary PASS |
| Production before/after manifest | UNCHANGED; 814 entries, exact digest match |
| Protected authority SHA baseline | UNCHANGED; 10/10 exact match |
