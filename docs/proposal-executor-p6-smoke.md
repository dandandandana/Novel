# P6 DeepSeek Proposal Smoke

## Primary result

`P6_PARTIAL`

The Knowledge formal path completed successfully. The Outline formal request was
started, but the local GUI HTTP test client terminated after its inherited
3-second timeout before the provider result could be captured. Formal recovery
moved the Outline interaction to `ANALYSIS_FAILED`; no retry was issued.

## Provider and invocation boundary

| Item | Evidence |
|---|---|
| Endpoint family | DeepSeek OpenAI-compatible Chat Completions |
| Endpoint | `https://api.deepseek.com/chat/completions` |
| Logical profile | `balanced` |
| Resolved model | `deepseek-v4-flash` |
| Structured mode | `response_format={"type":"json_object"}` |
| Tools | Omitted |
| Real request count | 2 total: 1 Outline, 1 Knowledge |
| Automatic retry | NO |
| Automatic repair | NO |
| Provider fallback | NO |

Credentials were supplied only to the bounded child process through approved
server configuration. They were not accepted from a GUI payload or written to
the fixture, evidence, diagnostics, or this report.

## Outline result

| Item | Result |
|---|---|
| Formal upload and GUI HTTP analyze route | USED |
| Production Composition Root | USED |
| Real DeepSeek client invocation | STARTED |
| Import ID | `oi-a3d5a7f1b6534d58f537f968` |
| Attempt ID | `call-1ea1e984bc6f43a29f26c4121a366c3c` |
| Provider request ID / duration | UNAVAILABLE; local HTTP client terminated before capture |
| Assistant JSON / strict parser / invariants / Adapter | INCONCLUSIVE |
| Final interaction state after formal GET recovery | `ANALYSIS_FAILED` |
| Stable failure code | `ANALYSIS_INTERRUPTED` |
| `active_call_id` | CLEARED |
| Retry capability | PRESENT |
| Proposal written | NO |
| Paid retries | 0 |

This is a harness timeout, not evidence of a provider, parser, or Adapter
failure. It also does not prove the real Outline semantic result path.

## Knowledge result

| Item | Result |
|---|---|
| Formal upload and GUI HTTP analyze route | PASS |
| Production Composition Root | PASS |
| Real DeepSeek ProposalModelClient | PASS |
| Import ID | `ki-7f164ce95917c90d5e922ae5` |
| Attempt ID | `call-8c0543cd396443c9b284dfdde195b569` |
| Provider request ID | `3cae6504-8d87-401d-82b3-bdf7f0003cba` |
| Provider duration | 10,625 ms |
| Assistant content | NON-EMPTY; one JSON object |
| Strict Semantic parser | PASS |
| Semantic invariants | PASS |
| Domain Adapter | PASS; executed after validation |
| Server identity/defaults | PASS |
| Immutable provenance | PASS |
| Final interaction state | `PROPOSAL_READY` |
| `active_call_id` | CLEARED |
| Paid retries | 0 |

An initial generic evidence checker reported `adapter_passed=false` because it
incorrectly required Outline-only `operation_intention=add` and
`version_intention=auto_increment`. Parent inspection and the independent audit
confirmed that the Knowledge result is valid: `version_intention` is null and
no Outline operation field is part of the Knowledge contract.

## Safety and authority audit

| Assertion | Result |
|---|---|
| Source text logged in attempts or diagnostics | NO |
| Complete prompt logged | NO |
| API key logged or persisted | NO |
| Schema weakened, unknown fields accepted, or `setdefault` repair added | NO |
| Publish or confirmation executed | NO |
| Planner/Transaction publication executed | NO |
| Production mutation | NO |
| Production manifest | UNCHANGED; 814 entries |
| Before/after production digest | `00eccd9c7bf573c58b7ce0495d6c25bfbe5a3c2c6401242eeca2eee2d022d662` |
| Protected authority hashes | UNCHANGED; 10/10 match pre-P0 baseline |
| Writing Runtime changed | NO |
| Approval / State Delta / Writeback changed | NO |
| Outline Core / Knowledge Planner / Knowledge Transaction authority changed | NO |

## Independent audit and artifacts

The read-only `luna_worker` audit concluded `P6_PARTIAL`: production
composition and safety boundaries passed, Knowledge passed, and Outline remains
inconclusive because of the bounded local HTTP timeout. The worker performed no
writes and no network calls.

Disposable execution scripts were removed. The isolated failure fixture was
retained through the P6.1 audit and then cleaned after P6.1 supplied the missing
Outline success evidence.

## Remaining risk

The real Outline assistant response, strict parser, invariant validation, and
Domain Adapter have not been proven by P6. A complete production-backend pass
would require a separately authorized single Outline attempt with a GUI HTTP
client timeout longer than the configured provider timeout.

## P6.1 completion

The separately authorized P6.1 Outline-only smoke resolved this remaining gap.
See `docs/proposal-executor-p6-1-outline-smoke.md`. The combined final result is
`PRODUCTION_PROPOSAL_SEMANTIC_BACKEND_PASS`.
