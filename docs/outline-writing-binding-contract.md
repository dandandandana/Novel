# Phase 8C Outline-to-Writing Binding Contract

Authority path:

`Formal Outline query -> Writing projection -> StartChapterRequest(expected token) -> server outline_binding -> RuntimeTask.request -> Planning binding validation -> existing pipeline`

## Representations

1. Formal Outline projection is server-owned and reuses `OutlineQueries.get_formal_outline`. Writing never reads Outline files or computes the snapshot token.
2. `StartChapterRequest` carries coordinates plus required `expected_outline_snapshot_token`. The browser cannot submit document identity or `outline_binding`.
3. `outline_binding` is server-generated and contains the snapshot token, exact target, and ordered series/volume/chapter/optional-scene identities: level, document ID, document key, version and document SHA-256.

## Invariants

- A start command validates the expected token and complete target stack before Runtime task creation.
- `RuntimeTask.request` is the sole binding persistence location.
- Planning reloads the current authoritative stack and compares every bound identity before the first semantic/model call.
- Stale bindings fail with `OUTLINE_BINDING_STALE`; there is no automatic retry or rebind.
- Runtime states, stage ordering, Outline mutation, Approval and Writeback remain unchanged.

