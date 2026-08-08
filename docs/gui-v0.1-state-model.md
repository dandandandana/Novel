# GUI v0.1 state model

| Layer | Examples | Mutation authority / lifetime |
|---|---|---|
| Server Authority State | Runtime/import snapshots, capabilities, active artifact, approval identity, verification, developer capability | Server only; refetch after commands/events |
| Recoverable Workspace State | autosave text, base artifact/hash, workspace revision, stale base | Editor Workspace Store; optimistic concurrency; no Runtime/Production effect |
| Ephemeral Editor Buffer | current input, cursor, selection, undo/redo, IME composition | Current renderer process; may disappear on refresh |
| UI Preference State | appearance, font size, editor width, density, panel widths, `developer_ui_visible` | Local persisted preference; presentation only |

Rules:

- A theme change cannot alter a snapshot, capability, route, action, layout semantics, or autosave.
- Autosave cannot call `submit_author_edit`.
- A Runtime active-draft change marks a workspace with another base stale; v0.1 offers discard, copy, or manual comparison, not automatic rebase.
- An old `workspace_revision` is rejected with `WORKSPACE_REVISION_CONFLICT`; last-write-wins is forbidden.
- Successful author submission keeps a receipt, archives/clears the matching autosave, and rebinds after the authoritative snapshot advances.
- Audit technical failure does not erase recoverable author text.
- Active Audited Draft is a derived eligibility concept, not a client state or persisted pointer.
- Navigation is recoverable orchestration only. The frontend does not decide legal domain transitions.

