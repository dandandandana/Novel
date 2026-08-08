# GUI v0.1 authority matrix

| Concern | Owner | GUI responsibility |
|---|---|---|
| Project initialization | Project Lifecycle Service | Submit intent, poll receipt, show verification/retry capability |
| Writing lifecycle / active draft | Writing Runtime | Render snapshot and server-projected actions |
| Audit / release gate | Runtime + validators | Show evidence summary; never calculate `release_allowed` |
| Revision authorization | Runtime | Send selected action IDs with exact draft, plan, and snapshot identities |
| Approval target | Runtime-generated approval request | Send only generated wire fields; never reconstruct evidence topology |
| Production prose | Canonical Writeback Transaction | Show pending/result/verification; never write files |
| Outline semantics/publication | Outline Core | Edit application Proposal and confirm exact Core plan |
| Knowledge semantics/publication | Knowledge Service | Edit application Proposal and confirm/approve exact plan |
| File intake | Shared Upload Intake | Upload bytes with logical scope and intent only |
| Interaction receipts/locks/stale state | Domain Application Service / Middleware | Preserve tokens, handle conflicts, refetch authoritative snapshots |
| Editor autosave | Editor Workspace Store | Recover text only; never imply audit, approval, index, or Production effect |
| Developer access | Server capability/configuration | Local preference may hide UI but cannot grant access |
| Composition | Composition Root | Instantiation, DI, configuration, transport binding, lifecycle assembly only |
| Appearance | UI preference layer | Change tokens for color, border, radius, shadow, paper treatment only |

No frontend workflow reducer, universal import transaction, cross-domain composition command, second Runtime, or second audited-draft pointer is permitted.

