# Shared Upload Intake Core Discovery

Date: 2026-07-30. Repository: `D:\Novel`.

Codebase recon found only three commits (2026-07-27 to 2026-07-30), one contributor, no bug-fix or emergency commits, and no meaningful historical risk overlap. Current contracts and tests are therefore the primary authority.

| # | Question | Finding | Class |
|---:|---|---|---|
| 1 | Current Knowledge upload implementation | `knowledge/service.py::create_upload` delegates bytes to `knowledge/quarantine.py::create_upload`. | EXISTING |
| 2 | Upload ID authority | Quarantine creates `up-<uuid4>`. | EXISTING |
| 3 | Upload SHA authority | Server computes SHA-256 over raw uploaded bytes. | EXISTING |
| 4 | UploadReceipt | Knowledge receipt contains import/upload IDs, filename, media type, size, SHA, time and duplicate flag. | PARTIAL |
| 5 | Quarantine path | `stories/<story>/runtime/knowledge-imports/<import>/uploads` or shared runtime equivalent. | EXISTING |
| 6 | Story-local quarantine | Yes. | EXISTING |
| 7 | Shared quarantine | `shared/runtime/knowledge-imports/<import>/uploads`, gated by existing Knowledge shared capability. | EXISTING |
| 8 | Immutability | No mutation API exists, but files are ordinary writable files. | PARTIAL |
| 9 | Physical path exposure | Knowledge middleware snapshots hide paths; internal code opens paths directly. | PARTIAL |
| 10 | Filename sanitation | Rejects separators/control characters and requires basename; Windows device/drive/UNC normalization is incomplete. | PARTIAL |
| 11 | Size limit | 4 MiB (`MAX_UPLOAD_BYTES`). | EXISTING |
| 12 | Media/extension allowlist | Markdown, TXT, YAML/YML with matching media types. | EXISTING |
| 13 | Format detection | Caller-declared media type plus filename extension; no content sniffing. | EXISTING |
| 14 | Encoding | Strict UTF-8; Knowledge also parses YAML during upload. | PARTIAL |
| 15 | Memory/streaming | Entire content is supplied as bytes and written in one operation. | MISSING |
| 16 | Partial failure | No receipt until final write, but content/receipt are not one atomic object and temp cleanup is narrow. | PARTIAL |
| 17 | Overwrite safety | UUID filenames reduce collision but writes are not exclusive/immutable. | PARTIAL |
| 18 | command_id | Knowledge service supports it. | EXISTING |
| 19 | Retry idempotency | Deterministic Knowledge import root and request hash; no cross-process command lock. | PARTIAL |
| 20 | Story validation | Existing `knowledge.scope.resolve_scope` checks registered stories. | EXISTING |
| 21 | Timeline ownership | Existing scope resolver reads the story timeline registry. | EXISTING |
| 22 | Formal loader exclusion | Document iterators enumerate only formal data/system directories, never runtime. | EXISTING |
| 23 | Index exclusion | Index builds consume only formal document iterators. | EXISTING |
| 24 | Extractability | File receipt/quarantine can become a shared primitive while Knowledge retains its lifecycle. | EXISTING |
| 25 | Compatibility requirements | Knowledge snapshot, legacy error codes, Proposal/Planner/Approval/Publish and raw-byte source hash must remain stable. | EXISTING |
| 26 | GUI multipart helper | None; GUI API accepts bounded JSON only. | MISSING |
| 27 | CLI local paths | No Knowledge upload CLI currently exists. | NOT_APPLICABLE |
| 28 | Knowledge-specific tests | `tests/test_knowledge_foundation.py` covers quarantine, errors, scope, idempotency, publish and index exclusion. | EXISTING |
| 29 | Upload-time Production indexes | None are touched. | EXISTING |
| 30 | Cleanup/discard | Knowledge cancel exists for import lifecycle; generic upload discard/retention does not. | MISSING |

## Authority and hashing decision

The shared service will preserve the existing raw-byte SHA-256 policy, 4 MiB limit, strict UTF-8 policy, declared media/extension matching, and story/shared runtime placement. It will validate logical scope through existing Registry values and Project Lifecycle readiness evidence without mutating either authority. YAML parsing remains a Knowledge-specific precondition, not Intake behavior.

## Stop-condition decision

No stop condition is triggered. Knowledge publication, Outline Core, Project Lifecycle, Registry and Index semantics need no redesign or mutation. Existing uploads require no destructive migration; new Knowledge uploads can delegate to the shared service through a compatibility adapter.

## Working-tree preservation baseline

The initial dirty tree contains the Author Draft Producer and Project Lifecycle work recorded by `git status --short` on 2026-07-30. This goal will not reset, stash, clean or overwrite it. Overlapping files are limited to the GUI composition/API and Knowledge upload boundary, and will be patched narrowly.
