# Proposal Executor Contract Map

## Frozen execution chain

```text
GUI API
→ Outline Application Service / Knowledge Service
→ Domain Proposal Executor
→ DeepSeek ProposalModelClient (no tools, JSON Object mode)
→ Raw Model Response
→ Strict server Semantic Result parser
→ Deterministic Domain Adapter
→ Strict Editable Proposal
→ Existing Validator / Planner / Core
```

Writing Runtime continues to use its existing `CodexStageExecutor` path and is
not part of Proposal model execution.

## Ownership

| Layer | Authority |
|---|---|
| ProposalModelClient | DeepSeek transport, timeout, response envelope and safe technical diagnostics |
| Strict Semantic parser | JSON syntax, exact fields/types/enums and semantic invariants |
| Domain Proposal Executor | Prompt, Semantic Schema selection, parser invocation and Adapter coordination |
| Domain Adapter | Deterministic Semantic Result to Editable Proposal conversion; server identity/provenance |
| Lifecycle owner | Short claim/finalize locks, attempt evidence, `active_call_id` CAS, retry/cancel capabilities |
| Outline Core | Formal validation, version resolution and publication; unchanged |
| Knowledge Planner/Transaction | Formal validation, version resolution, transaction and index; unchanged |

## Contract separation

```text
Internal only:
  OutlineSemanticResult
  KnowledgeSemanticResult

Frontend-visible:
  OutlineEditableProposalView
  UpdateOutlineProposalRequest
  KnowledgeEditableProposalView
  UpdateKnowledgeProposalRequest
```

Provider output cannot contain server-owned Proposal identity, inclusion,
formal key/version/supersedes or Production fields. No unrestricted Proposal
editing mapping is authorized.

## P1 implemented contracts

| Contract | Location | Status |
|---|---|---|
| ProposalSource / Context / Failure / Diagnostics | `novel_rag/proposal_execution/contracts.py` | IMPLEMENTED |
| OutlineSemanticResult strict parser | `novel_rag/proposal_execution/semantic.py` | IMPLEMENTED; internal only |
| KnowledgeSemanticResult strict parser | `novel_rag/proposal_execution/semantic.py` | IMPLEMENTED; internal only |
| UpdateOutlineProposalRequest | `novel_rag/gui_middleware/wire_contracts.py` | IMPLEMENTED; generated to GUI |
| UpdateKnowledgeProposalRequest | `novel_rag/gui_middleware/wire_contracts.py` | IMPLEMENTED; generated to GUI |
| Editable Proposal views | `novel_rag/gui_middleware/transport_views.py` | IMPLEMENTED; generated to GUI |
| Immutable selector and snapshot boundary | wire DTO + Application Service merge boundary | IMPLEMENTED |

The overall update preserves document order and requires the full existing
selector set. `included=false` is exclusion; omission is not deletion. No new
document ID may be invented by the GUI, and no add/remove/reorder command was
introduced.

## P2 concrete transport

`DeepSeekProposalModelClient.complete()` accepts a prompt, internal response
shape description, logical profile, timeout and call identity. It sends one
DeepSeek Chat Completions request with JSON Object mode and no `tools` field.
It returns only raw assistant content plus safe process diagnostics. P1 strict
parsers remain the trust boundary; the client performs no domain conversion,
repair, lifecycle mutation or Production write.

## P3 domain paths

```text
OutlineProposalExecutor
→ OutlineSemanticResult.parse
→ OutlineProposalAdapter
→ existing editable Outline proposal shape

KnowledgeProposalExecutor(KnowledgeProposalRequest)
→ KnowledgeSemanticResult.parse
→ scope-specific allowed-kind check
→ KnowledgeProposalAdapter
→ existing editable Knowledge proposal shape
```

Both adapters generate stable server-owned `proposal_document_id` values and
explicit editable defaults. Neither path invokes Planner/Core, publication,
transactions, indexing or any Production write.

## P4 lifecycle and composition

```text
HTTP analyze/retry request (command_id + target_scope + snapshot token)
→ lifecycle owner claims active_call_id under a short lock
→ strict ProposalSource + ProposalExecutionContext
→ domain executor outside the interaction lock
→ short-lock active_call_id CAS finalize
→ PROPOSAL_READY or ANALYSIS_FAILED
```

`cancel` revokes completion authority by changing interaction state and clearing
the active call. A late provider response is discarded by CAS even when the
underlying HTTP request cannot be physically aborted. Composition injects the
two fixed executors directly; it introduces no Proposal registry, runtime,
factory, fallback or business decision in the root.

Provider readiness is projected through `GET /api/proposal-provider`. The
projection contains only provider name, canonical endpoint, model/profile and
configured/reason status; the API key is never part of a wire contract.

## P5 proved formal path

```text
manually-authored Semantic JSON
→ FakeProposalModelClient (lowest seam)
→ real OutlineProposalExecutor / KnowledgeProposalExecutor
→ strict parser
→ deterministic adapter
→ real lifecycle owner
→ real GUI HTTP analyze route
→ strict Editable Proposal view
```

The GUI sends `expected_snapshot_token` for analyze and retry, exposes retry
only from server capability projection, and shows only safe provider readiness.
Server secrets remain environment-owned and cannot be configured through a GUI
payload.
# P6.1 verification note

P6.1 changed no Proposal contract. The new domain-aware smoke evidence checker
observes the existing Outline and Knowledge editable contracts separately and
does not replace either strict Semantic parser.
