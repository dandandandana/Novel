# Author Draft Producer

Runtime recognizes three draft producers: Generator, Reviser, and Author. Producer records provenance; it never changes publication safety.

`submit_author_edit` is available only when the Runtime capability says it is available. The initial legal boundaries are `STOP_BEFORE_REVISION` and `AWAITING_USER_APPROVAL`. The request binds a snapshot token and the exact active artifact ID/SHA. Runtime normalizes the submitted text, computes SHA-256 server-side, creates an immutable `author_edited_draft`, diff, and invalidation evidence, then sends that active draft through Full Audit.

Full Audit branches on `release_allowed`. A failing report still requires a validated Revision Plan and stops before revision. A passing report creates an approval request directly; no empty or fake Revision Plan is created.

Approval binds the audited active artifact ID, type, producer-independent SHA, and release evidence. State Delta and Writeback consume the exact approved content. Canonical Writeback transaction ordering, CAS, journal, rollback, index-last, and verification are unchanged.

Editor autosave is deliberately separate. `EditorWorkspaceDraftStore` is disposable, non-Runtime, non-indexed, unaudited, unapproved, and has no production effect. Only explicit `submit_author_edit` crosses the Runtime boundary.
