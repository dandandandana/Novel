# Proposal Executor Authority Audit

## Current decision

`PROVIDER_SELECTED_WITH_SERVER_STRICT_VALIDATION`

DeepSeek JSON Object mode is accepted only with mandatory server-owned strict
Semantic parsing before Domain Adapter execution. Provider-native Schema
guarantee is explicitly `NO`.

## P0 authority answers

| Authority | Answer |
|---|---|
| Provider-native Schema guarantee | NO |
| Server strict Schema validation | REQUIRED; implementation gated by P1 |
| No-tool execution | YES; request omits `tools` |
| Fail-closed before Domain Adapter | REQUIRED; implementation gated by P1/P3 |
| Writing Runtime changed | NO |
| CodexStageExecutor changed | NO |
| Approval changed | NO |
| State Delta changed | NO |
| Canonical Writeback changed | NO |
| Outline Core authority changed | NO |
| Knowledge Planner authority changed | NO |
| Knowledge Transaction authority changed | NO |
| Production write paths changed | NO |
| GUI direct mutation authority added | NO |
| Composition Root business orchestration added | NO |
| Provider fallback added | NO |

The protected authority files retain their pre-P0 contents, including unrelated
pre-existing worktree changes. P0 changed documentation only.

## P1 authority answers

| Authority | Answer |
|---|---|
| Writing Runtime changed | NO |
| CodexStageExecutor changed | NO |
| Approval contract changed | NO |
| State Delta changed | NO |
| Canonical Writeback changed | NO |
| Outline Core authority changed | NO |
| Knowledge Planner authority changed | NO |
| Knowledge Transaction authority changed | NO |
| Production write paths changed | NO |
| GUI direct mutation authority added | NO |
| Composition Root business orchestration added | NO |
| Proposal interaction contracts changed | YES; strict server-owned P1 boundary only |
| Wire contract changed | YES; free Proposal mapping replaced by two domain update DTOs |
| Capability changed | NO |
| Permission changed | NO |

Protected authority SHA-256 values were rechecked after P1 and match the P0
baseline. P1 did not modify any protected path.

## P2 authority answers

| Authority | Answer |
|---|---|
| Writing Runtime changed | NO |
| Approval contract changed | NO |
| State Delta changed | NO |
| Canonical Writeback changed | NO |
| Outline Core authority changed | NO |
| Knowledge Planner authority changed | NO |
| Knowledge Transaction authority changed | NO |
| Production write paths changed | NO |
| GUI direct mutation authority added | NO |
| Composition Root business orchestration added | NO |
| Provider transport added | YES; DeepSeek only |
| Provider fallback added | NO |
| Tool capability declared | NO; field omitted |
| Provider-native Schema claimed | NO |
| Server strict parser remains authoritative | YES |
| Secret exposed to GUI/state/diagnostics | NO |
| Real paid smoke run | NO |

## P3 authority answers

| Authority | Answer |
|---|---|
| Writing Runtime changed | NO |
| Approval contract changed | NO |
| State Delta changed | NO |
| Canonical Writeback changed | NO |
| Outline Core authority changed | NO |
| Knowledge Planner authority changed | NO |
| Knowledge Transaction authority changed | NO |
| Production write paths changed | NO |
| GUI direct mutation authority added | NO |
| Composition Root business orchestration added | NO |
| Semantic Result reaches Adapter without strict parse | NO |
| Model supplies Proposal identity/defaults | NO |
| Automatic repair or paid retry | NO |
| Scope-specific Knowledge kind authority enforced | YES; server projection of existing constants |

## P4 authority answers

| Authority | Answer |
|---|---|
| Writing Runtime changed | NO |
| Approval contract changed | NO |
| State Delta changed | NO |
| Canonical Writeback changed | NO |
| Outline Core authority changed | NO |
| Knowledge Planner authority changed | NO |
| Knowledge Transaction authority changed | NO |
| Production write paths changed | NO |
| GUI direct mutation authority added | NO |
| Composition Root business orchestration added | NO |
| Analyze capability changed | YES; fail-closed when provider is unavailable |
| Interaction state changed | YES; `ANALYZING` / `ANALYSIS_FAILED` with retry and cancel |
| Provider call under long-lived interaction lock | NO |
| Late result may overwrite a newer state | NO; `active_call_id` CAS rejects it |
| API key exposed to GUI, receipt, snapshot or diagnostics | NO |
| Per-command executor injection retained | NO |
| Registry, factory or fallback added | NO |
| Real paid smoke run | NO |

P4 changes interaction availability and recovery only. Formal Outline and
Knowledge validation, versioning, transaction and publication authorities are
unchanged.

## P5 final authority audit

| Authority | Answer |
|---|---|
| Writing Runtime changed | NO |
| Approval contract changed | NO |
| State Delta changed | NO |
| Canonical Writeback changed | NO |
| Outline Core authority changed | NO |
| Knowledge Planner authority changed | NO |
| Knowledge Transaction authority changed | NO |
| Production write paths changed | NO |
| GUI direct mutation authority added | NO |
| Composition Root business orchestration added | NO |
| Internal Semantic contract exposed to GUI | NO |
| Formal P5 path bypasses Executor/Adapter | NO |
| API key accepted, stored or returned by GUI | NO |
| Independent audit blocking finding remains | NO |
| Protected authority hashes changed from pre-P0 baseline | NO; all 10 exact hashes match |
| Production manifest changed | NO; 814 entries and exact digest unchanged |
| Real paid provider smoke run | NO |

The independent worker observed Git diffs in protected files. The parent did
not infer safety from Git cleanliness: it compared every protected file with
the exact SHA-256 captured before P0. All matched, proving those diffs were
pre-existing and untouched by P0-P5.

## P6 authority audit

| Authority | Answer |
|---|---|
| Writing Runtime changed | NO |
| Approval contract changed | NO |
| State Delta changed | NO |
| Canonical Writeback changed | NO |
| Outline Core authority changed | NO |
| Knowledge Planner authority changed | NO |
| Knowledge Transaction authority changed | NO |
| Production write paths changed | NO |
| GUI direct mutation authority added | NO |
| Composition Root business orchestration added | NO |
| Real paid provider smoke run | YES; exactly 1 Outline and 1 Knowledge attempt |
| Automatic retry or repair | NO |
| Publish, confirmation or transaction path run | NO |
| API key/source/complete prompt persisted in evidence | NO |
| Protected authority hashes changed | NO; 10/10 match pre-P0 baseline |
| Production manifest changed | NO; 814 entries and exact digest unchanged |

P6 is `P6_PARTIAL`: Knowledge completed the formal real-provider path; Outline
was interrupted by the local HTTP test client timeout and safely recovered to
`ANALYSIS_FAILED`. This smoke changed no authority.

## P6.1 authority audit

| Authority | Answer |
|---|---|
| Writing Runtime changed | NO |
| Approval contract changed | NO |
| State Delta changed | NO |
| Canonical Writeback changed | NO |
| Outline Core authority changed | NO |
| Knowledge Planner authority changed | NO |
| Knowledge Transaction authority changed | NO |
| Production write paths changed | NO |
| GUI direct mutation authority added | NO |
| Composition Root business orchestration added | NO |
| Additional provider calls | YES; exactly 1 Outline |
| Knowledge called again | NO |
| Automatic retry, repair, or fallback | NO |
| Publish, confirmation, or transaction path run | NO |
| API key/source/complete prompt persisted | NO |
| Protected authority hashes changed | NO; 10/10 unchanged |
| Production manifest changed | NO; exact digest unchanged |

P6.1 changed only the evidence checker and audit documentation. It changed no
production execution or authority contract.
