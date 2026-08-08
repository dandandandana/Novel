# Active Draft Contract

`active_draft` is a Runtime-owned task field containing exact `artifact_id`, `artifact_type`, `sha256`, `producer`, optional `base_artifact_id`, and activation time.

Valid mappings are:

| Artifact type | Producer |
| --- | --- |
| `rendered_draft` | `generator` |
| `revised_draft` | `reviser` |
| `author_edited_draft` | `author` |

`resolve_active_draft()` reads this reference, resolves the exact registered artifact, rejects invalidated/missing/hash-mismatched records, verifies the immutable file, and returns its content. It never chooses by mtime, directory order, attempt number, lexicographic filename, or file-existence preference.

Only successful Runtime operations update the pointer: Generator rendering, authorized Reviser execution, and `submit_author_edit`. Commands bind the current snapshot and exact base identity. A changed pointer or hash returns `AUTHOR_EDIT_BASE_STALE`; Foundation v0.1 does not auto-rebase.

After an author artifact is committed, `pending_stage: audit` is durable. Crash recovery and Audit retry reuse that same artifact/SHA and do not recreate the author submission.
