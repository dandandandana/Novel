# Proposal Executor Core Change Ledger

## P0 - Concrete No-Tool Provider Decision

- Date: 2026-08-05
- Result: `PROVIDER_SELECTED_WITH_SERVER_STRICT_VALIDATION`
- Provider: DeepSeek OpenAI-compatible Chat Completions
- Mode: JSON Object; tools omitted
- Provider-native Schema: NO
- Server strict Semantic validation: REQUIRED
- Next phase: P1 AUTHORIZED
- P6 real provider smoke: NOT RUN AT P0; later bounded P6 is recorded below

## Changed Core/Application files

None. P0 changed workflow and audit documentation only. Pre-existing user
worktree changes were preserved.

| Path | Before SHA-256 | After SHA-256 | Symbols changed | Observable logic change | Focused verification |
|---|---|---|---|---|---|
| NOT APPLICABLE | NOT APPLICABLE | NOT APPLICABLE | NOT APPLICABLE | NO | P0-A repository discovery, P0-B synthetic provider probe and architecture decision review |

## Authority answers

| Question | Answer |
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

## P6.1 - Outline-only DeepSeek Completion

- Result: `PRODUCTION_PROPOSAL_SEMANTIC_BACKEND_PASS`
- Additional provider calls: exactly 1 Outline; 0 Knowledge
- Timeout authority: `SMOKE_HARNESS_ONLY`
- Outline formal path: `PROPOSAL_READY`
- Parser / invariants / Adapter: PASS
- Domain-aware evidence checker: 2 focused tests passed
- Retry / repair / fallback / publish / confirmation: NO
- Independent Luna read-only audit: PASS
- Production manifest and all 10 protected hashes: UNCHANGED

### Changed files

| Path | Change | Authority impact | Verification |
|---|---|---|---|
| `scripts/check_proposal_smoke_evidence.py` | Domain-aware smoke evidence checks | NONE; evidence-only | 2 focused tests |
| `tests/test_proposal_smoke_evidence.py` | Outline/Knowledge checker regression | NONE | 2 passed |
| `docs/proposal-executor-p6-1-outline-smoke.md` | P6.1 evidence | NONE | JSON/evidence review |

### Authority answers

| Question | Answer |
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

## P6 - Bounded Real DeepSeek Smoke

- Result: `P6_PARTIAL`
- Provider requests: exactly 2 (1 Outline, 1 Knowledge)
- Knowledge: PASS through formal HTTP, production composition, strict parser,
  invariants and Domain Adapter
- Outline: INCONCLUSIVE after local 3-second GUI HTTP client timeout; formal
  recovery reached `ANALYSIS_FAILED` with `active_call_id` cleared
- Retry/repair/publish/confirmation: NO
- Independent Luna read-only audit: `P6_PARTIAL`; safety boundaries PASS
- Production manifest: 814 entries; exact before/after digest unchanged
- Protected authority hashes: 10/10 unchanged

### Changed Core/Application files

None. P6 added evidence documentation only. Its isolated failing fixture was
retained for P6.1 diagnosis and cleaned after P6.1 acceptance.

### P6 authority answers

| Question | Answer |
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

## P1 - Domain Contracts and Strict Parsers

- Result: ACCEPTED
- P1 focused tests: 34 passed
- Existing related regression: 56 passed
- GUI typecheck: PASS
- Generated contracts check: PASS
- Brooks-Lint PR Review: 100/100, stable at 100

### Changed Core/Application files

| Path | Before state | After SHA-256 | Symbols / hunks | Observable logic change | Focused tests |
|---|---|---|---|---|---|
| `novel_rag/proposal_execution/__init__.py` | ABSENT | `639fe839d39e79b051879b0b5ee623718a3f3fadaab5d9b486e0b7b3e93c9305` | exports P1 contracts | New internal package boundary | proposal contracts |
| `novel_rag/proposal_execution/contracts.py` | ABSENT | `59c3918999eb9be3929b88a17c64052c17df94961ca32e7e78e8482e998fdec8` | source/context/failure/diagnostics/size validator | New frozen execution contract | proposal contracts |
| `novel_rag/proposal_execution/semantic.py` | ABSENT | `9dafae446a3aa35d90f338f624b44734cb03413c44ab4859be1d62b05fbd177b` | two strict parsers and typed results | New fail-closed Semantic boundary | proposal contracts |
| `novel_rag/gui_middleware/wire_contracts.py` | PREEXISTING UNTRACKED; pre-P1 SHA not retained | `984712d6cfa2d338d89696b9a31890cc6c120881e1a6c4cdd69f4bdd8817c8c4` | strict editable DTOs, nested coercion, selector validation | Removes free Proposal wire mapping | proposal wire/contracts generation |
| `novel_rag/gui_middleware/transport_views.py` | PREEXISTING UNTRACKED; pre-P1 SHA not retained | `75fa93e57594d56a90361eeebecb9c0e6f968114fbab3b2cd092e6dc650f7b51` | typed editable views | Adds explicit GUI read models | proposal wire/contracts generation |
| `novel_rag/gui_api/server.py` | PREEXISTING DIRTY; pre-P1 SHA not retained | `306c6c0e9be357eaf246ace4781e026611fccf49f05bc9d5691f035dfe8888fe` | two Proposal update routes | Uses domain-specific strict requests | GUI regression |
| `novel_rag/outline_middleware/application_service.py` | PREEXISTING UNTRACKED; pre-P1 SHA not retained | `f474d5ca48993f173cc14f1d47b61baefccc63423424f2dcc98cea82e745fab6` | update snapshot/selector merge, normalize guards | Tightens editable update; no authority change | Outline regression |
| `novel_rag/outline_middleware/commands.py` | PREEXISTING UNTRACKED; pre-P1 SHA not retained | `b24fc8e811bcd494088235bc27e603410736c98c2365db7f54a6c65257eece80` | snapshot token forwarding | Strict update boundary | Outline regression |
| `novel_rag/knowledge/service.py` | PREEXISTING DIRTY; pre-P1 SHA not retained | `875bcbe57ece223b1bf66ac3168128f22ea1e78dcd13f56131681b7c470cc2f7` | update snapshot/selector merge and derived type | Preserves read-only fields and derives document type | Knowledge/GUI regression |
| `novel_rag/knowledge_middleware/commands.py` | PREEXISTING TRACKED; pre-P1 SHA not retained | `596acefb2860e6fe47fa86d4f8787fb15a0df3d5acff72c75d0cbc1599e183bb` | snapshot token forwarding | Strict update boundary | Knowledge regression |
| `gui/src/services/outline-client/index.ts` | PREEXISTING UNTRACKED; pre-P1 SHA not retained | `7b4b32611d0ae570c5abaae2a48ee23316797448316b7b3b41cb2e5c520eba9b` | strict request/view types | Removes free Proposal client contract | vue-tsc |
| `gui/src/services/knowledge-client/index.ts` | PREEXISTING UNTRACKED; pre-P1 SHA not retained | `b0096a6e9eae1fc8392345e92dcfc8cfa7bb7eac1d5a69243caac0b25c797cb7` | strict request/view types | Removes free Proposal client contract | vue-tsc |
| `gui/src/features/outline/OutlineImportView.vue` | PREEXISTING UNTRACKED; pre-P1 SHA not retained | `425ee312d39ce5653f7eeaaf69cd528a0f64c6949c12b2154ef1ba8f335e3297` | typed update payload | Sends snapshot-bound editable fields only | vue-tsc |
| `gui/src/features/knowledge-import/KnowledgeImportView.vue` | PREEXISTING UNTRACKED; pre-P1 SHA not retained | `ebeefcd54700463b24506441a388de0feb696d304b1ddea23445a55f909602ad` | typed update payload; remove client ID creation | Stops GUI from inventing server identity | vue-tsc |

### Audit limitation

Several relevant GUI/middleware files were already untracked or dirty before
P1. Their exact pre-P1 bytes were not retained by Git, so this ledger records
that fact instead of inventing a SHA. All after hashes are exact. Protected
authority hashes were captured before P1 and remained exact and unchanged.

## P2 - Concrete DeepSeek ProposalModelClient

- Result: ACCEPTED
- Focused tests: 16 passed
- Provider: DeepSeek Chat Completions, `deepseek-v4-flash`
- Structured mode: JSON Object; `tools` omitted
- Trust boundary: server strict Semantic parser
- Real provider smoke: NOT RUN

| Path | Before state / SHA-256 | After SHA-256 | Symbols / hunks | Observable logic change | Focused tests |
|---|---|---|---|---|---|
| `novel_rag/proposal_execution/__init__.py` | `639fe839d39e79b051879b0b5ee623718a3f3fadaab5d9b486e0b7b3e93c9305` | SUPERSEDED BY P3; current hash recorded below | exports model client boundary | Makes P2 client available to later composition | model client |
| `novel_rag/proposal_execution/model_client.py` | ABSENT | `53e7a0f6beed82590640406c08ad625fcabcb0e37ccba2cb10589ea0dc9e5dcb` | `DeepSeekProposalModelClient`, `RawModelResponse`, `FakeProposalModelClient` | Adds one no-tool transport, safe diagnostics, fail-closed readiness and structured technical failures | 18 model client tests |

### P2 authority answers

| Question | Answer |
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

## P3 - Domain Executors and Adapters

- Result: ACCEPTED
- Focused Proposal + existing lifecycle tests: 104 passed
- Brooks changed-scope review: 100/100
- Repair/retry: NO
- Production mutation: NO

| Path | Before state / SHA-256 | After SHA-256 | Symbols / hunks | Observable logic change | Focused tests |
|---|---|---|---|---|---|
| `novel_rag/proposal_execution/__init__.py` | P2 intermediate, superseded | `596f31539480eef6befe993b47730622284adbd54f82977fad89f9591132e0f4` | exports P3 executors/adapters | Makes strict domain paths importable | P3 suites |
| `novel_rag/proposal_execution/semantic.py` | `9dafae446a3aa35d90f338f624b44734cb03413c44ab4859be1d62b05fbd177b` | `5bf8950f906eb706bc1b8fc22e7e2b92ed7ae9b6e3f7d9b4c490227b7d6a1846` | exact schema versions; safe parser errors | Rejects unsupported versions and prevents model-controlled error leakage | contracts/P3 |
| `novel_rag/proposal_execution/outline_executor.py` | ABSENT | `7d774c874415f61747ddcd03ece0b88fa30e1766e97bf0a5449c5398b35b86bb` | Outline executor + adapter + schema | Strict raw result to editable Outline proposal | Outline P3 |
| `novel_rag/proposal_execution/knowledge_executor.py` | ABSENT | `f2ff846b5325047a434f3dba788fb2abe261ca82c6ed9343e5aad8c148c4ae02` | Knowledge request/executor/adapter/allowed-kind projection | Strict raw result to editable Knowledge proposal | Knowledge P3 |

### P3 authority answers

| Question | Answer |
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

## P4 - Lifecycle and Composition

- Result: ACCEPTED
- Focused Python gate: 97 passed
- GUI typecheck: PASS
- Brooks changed-scope review: 100/100
- Real provider smoke: NOT RUN
- Provider calls under interaction lock: NO

| Path | Before state / SHA-256 | After SHA-256 | Symbols / diff hunks | Observable logic change | Focused tests |
|---|---|---|---|---|---|
| `novel_rag/proposal_execution/__init__.py` | `596f31539480eef6befe993b47730622284adbd54f82977fad89f9591132e0f4` | `1ea337301f10490b21aa0d91ea9f7e2045e5cfd3b0c6f50e441aab0e4c98c4c0` | remove eager domain imports | Prevents package import cycle; execution behavior unchanged | composition/import gates |
| `novel_rag/proposal_execution/config.py` | ABSENT | `132682e49971228869954254992a1772433a261c16ec34944db61d1b4a94240c` | `ProposalProviderConfig`, `build_proposal_executors` | Central fail-closed DeepSeek configuration and direct composition | composition |
| `novel_rag/gui_api/server.py` | PREEXISTING DIRTY SHA NOT RETAINED | `43446e7e14cc60ea13a51b23d2229f93dd45815105c12f656aae163c3b724c3b` | analyze/retry routes; provider status route | Strict snapshot-bound HTTP commands and safe readiness projection | GUI API |
| `novel_rag/gui_middleware/application_service.py` | PREEXISTING DIRTY SHA NOT RETAINED | `d262dc524fce165127693a9b1979f241256fd730501476e3eee84e4da82e80b1` | constructor composition | Injects two fixed domain executors; no registry/orchestration | composition/GUI |
| `novel_rag/gui_middleware/wire_contracts.py` | PREEXISTING DIRTY SHA NOT RETAINED | `66a2f09aab171b297a1aa91cb3208ecf5d6be7362ffd41ab1b3bd3c8c7a45936` | `ProposalAnalysisRequest` | Requires command, scope and expected snapshot token | contract generation |
| `novel_rag/outline_middleware/application_service.py` | PREEXISTING UNTRACKED SHA NOT RETAINED | `b237fe86677210fd8fbcd4463e9244e8122df90e325d3c7fa2bcc3499a982894` | analyze claim/finalize, retry/cancel, CAS, capabilities | Short-lock lifecycle with late-result rejection and fail-closed readiness | Outline lifecycle/foundation |
| `novel_rag/outline_middleware/commands.py` | PREEXISTING UNTRACKED SHA NOT RETAINED | `976868903458a2968a6a7ec40ba0b9dd57c9dcd0b395b19f218121c829ec2f9f` | analyze/retry token forwarding | Command boundary carries stale-snapshot guard | Outline lifecycle |
| `novel_rag/outline_middleware/contracts.py` | PREEXISTING UNTRACKED SHA NOT RETAINED | `56a52a2cda731ab559655306573f89a88272616568614033e5d580310fcc9d29` | `ANALYSIS_FAILED` | Adds recoverable interaction state only | Outline lifecycle |
| `novel_rag/outline_middleware/presentation.py` | PREEXISTING UNTRACKED SHA NOT RETAINED | `f4c9c7352b0fbe280176a883964fbfe3125d27c0b36926e7c3ee4adf7ad92fc2` | capability/error projection | Presents retry/cancel/backend-unavailable state | GUI/Outline |
| `novel_rag/knowledge/service.py` | PREEXISTING DIRTY SHA NOT RETAINED | `a218e7194338965e9fca4e5842b8d63dce53b61184c6e3591cbce7109a3027cf` | constructor executor; analyze claim/finalize, retry/cancel, CAS | KnowledgeService retains lifecycle authority with no-lock provider execution | Knowledge lifecycle/foundation |
| `novel_rag/knowledge/contracts.py` | PREEXISTING DIRTY SHA NOT RETAINED | `59818e7520fffaa4700436a30a64155dd164aa5de752b6844933ddb6860234fe` | `ANALYSIS_FAILED` | Adds recoverable interaction state only | Knowledge lifecycle |
| `novel_rag/knowledge/__init__.py` | PREEXISTING DIRTY SHA NOT RETAINED | `1b3224c8da0a9915aa5e1bb6c710403524b1d5887726924aa99e1de1a1308d96` | lazy `KnowledgeService` export | Breaks import cycle; no lifecycle move | import/composition |
| `novel_rag/knowledge_middleware/commands.py` | PREEXISTING TRACKED SHA NOT RETAINED | `054e59bea1e7d1e062ff73e39092dc7bddd8ed0541c80dc076f5fb698e3dffda` | analyze/retry commands | Removes per-command executor and forwards snapshot token | Knowledge lifecycle |
| `novel_rag/knowledge_middleware/application_service.py` | PREEXISTING UNTRACKED SHA NOT RETAINED | `9897755fbd6981227d41f7be2cd46ceae93da09aafaf1e0cacd6984db846223c` | constructor forwarding | Composition dependency only | Knowledge/GUI |
| `novel_rag/knowledge_middleware/contracts.py` | PREEXISTING UNTRACKED SHA NOT RETAINED | `de49065d304c560904f186cd6fecee5c66d035c21d94dcb29771312604036c08` | state/capability projection | Exposes recoverable analysis state | Knowledge/GUI |

### P4 authority answers

| Question | Answer |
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

## P5 - Deterministic Formal Path and Final Audit

- Result: `PROPOSAL_DETERMINISTIC_FOUNDATION_PASS`
- Proposal/backend focused gate: 159 passed
- GUI focused gate: 21 passed; TypeScript PASS
- Independent Luna read-only audit: Proposal layer PASS; protected-file caveat resolved against pre-P0 SHA baseline
- Final deterministic repository regression: 595 passed
- Production manifest: 814 entries; before/after digest `00eccd9c7bf573c58b7ce0495d6c25bfbe5a3c2c6401242eeca2eee2d022d662`; UNCHANGED
- Brooks changed-scope review: 100/100
- P6 real provider smoke: NOT RUN AT P5; later bounded P6 is recorded above

| Path | Before state | After SHA-256 | Symbols / diff hunks | Observable logic change | Focused tests |
|---|---|---|---|---|---|
| `gui/src/services/outline-client/index.ts` | PREEXISTING UNTRACKED SHA NOT RETAINED | `3e2e4fa1705f17b8ca9dcf2b1571b3e2e8609eaa43a14f34f78a78234248ec3f` | typed analyze/retry; provider status GET | Sends required snapshot token and reads safe readiness | GUI 21/typecheck |
| `gui/src/services/knowledge-client/index.ts` | PREEXISTING UNTRACKED SHA NOT RETAINED | `62f3992fa4fe10d8cd91b33fbb5327d7a82cfc794fbf3b5c57cc6cb38b6c47e9` | typed analyze/retry | Sends required snapshot token | GUI 21/typecheck |
| `gui/src/features/outline/OutlineImportView.vue` | PREEXISTING UNTRACKED SHA NOT RETAINED | `4b070a2f2efe2f0cd1322a07a9e3a3d5f037f42312aa8d86b4d6f5110cd75c9e` | analyze/retry requests and capability button | Uses current snapshot CAS token | GUI 21/typecheck |
| `gui/src/features/knowledge-import/KnowledgeImportView.vue` | PREEXISTING UNTRACKED SHA NOT RETAINED | `07ff7bc1b5ccfefb74088c4d7e38aa9e79f3f0ee09a371a7977b3f7566067782` | analyze/retry requests and capability button | Uses current snapshot CAS token | GUI 21/typecheck |
| `gui/src/app/shell/AppearancePanel.vue` | PREEXISTING UNTRACKED SHA NOT RETAINED | `f2d8d9558917483c94c546f32b9c598952c4a69e9235e450071b0a445cf84eaa` | safe provider status section | Displays provider/readiness/endpoint/model/timeout; never accepts key | GUI 21/typecheck |
| `tests/test_proposal_formal_path.py` | ABSENT | `b6551e6e1427cfc19346cc3b35cd9dfde23eb6b2a9161c2eea6e17ad2feab95f` | two formal HTTP tests | Proves Fake client through real executors/adapters/lifecycle and safe schema failure | 2 passed |
| `tests/test_outline_middleware.py` | PREEXISTING TRACKED SHA NOT RETAINED | `4f2e3e9f40341f2efda46107826437c0b9a3e4cca1cf65fc66857c26bcedb4af` | executor fixture identity envelope | Keeps downstream Core tests compatible with strict lifecycle identity | focused/full |
| `tests/test_gui_phase11.py` | PREEXISTING TRACKED SHA NOT RETAINED | `17eedcaf76cd5649301352c97b2f7c577ff442ddde04bb0e7d43b591154664d9` | formal Outline executor fixture; snapshot token | Removes lambda bypass from old HTTP acceptance | full 595 |
| `tests/test_gui_phase12.py` | PREEXISTING TRACKED SHA NOT RETAINED | `90772ca0e75ca02136be57becc7569e29700fee16cff6d00888e75a39873da4c` | two formal executor fixtures; snapshot tokens | Removes per-command executor bypass from author journey | full 595 |
| `tests/test_gui_pre_architecture_closure.py` | PREEXISTING TRACKED SHA NOT RETAINED | `eb2b724ff56227188fb83af02a12cb72458dae928e05b716f17b849961ff6070` | two formal executor fixtures; snapshot tokens | Removes legacy callable executor bypass | full 595 |

The first full-suite command used a non-existent configured temporary directory;
Python fell back to the host temp directory and containment correctly rejected
it. A correctly contained run then exposed three legacy acceptance fixtures.
After test-only migration to the formal executor path, the final complete run
passed 595 tests. No containment or Core assertion was weakened.

### P5 authority answers

| Question | Answer |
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
