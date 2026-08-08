# GUI v0.1 wire contract policy

1. Python contracts and transport signatures are authoritative. JSON Schema is generated from them; TypeScript contracts and domain clients are generated from that schema.
2. The frontend does not hand-maintain Runtime, Outline, Knowledge, or Project enums, capability matrices, approval fields, or transition tables.
3. Every mutation uses a domain-specific typed client, a unique `command_id`, and the exact current scope/token/hash fields required by its generated request schema.
4. Approval sends the existing fields `command_id`, `story_id`, `timeline_id`, `task_id`, `snapshot_token`, and `draft_sha256`. Runtime owns `approval_request`, audit/release evidence identity, and target validation.
5. Author edit sends `command_id`, logical scope/task, `expected_snapshot_token`, `base_artifact_id`, `base_draft_sha256`, and normalized `edited_content`.
6. Outline and Knowledge confirmations bind current snapshot token, approved plan hash, and the exact approved document identities/hashes exposed by their previews.
7. Responses preserve `schema_version`. Unknown versions, unknown states, missing required identities, or unknown dangerous actions disable mutation and surface a recoverable compatibility error.
8. Structured errors are announced accessibly and retain a developer reference without exposing paths, journals, prompts, or transaction internals in ordinary UI.
9. Event notifications are freshness hints. The client refetches the snapshot after sequence gaps, duplicate ambiguity, commands, or stale/conflict responses.
10. Raw physical paths and direct Production mutations are absent from all formal client contracts.

Generated sources must be reproducible and checked by tests. Markdown documents describe policy; they do not duplicate complete generated schemas.
