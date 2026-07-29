# GUI Middleware Authority Matrix

| Concern | Authority | Middleware role |
|---|---|---|
| Story/timeline ownership | Registry and Core Service | Validate logical IDs and reject mismatches |
| Current active task | Runtime/Core task resolver | Present `active_task_id`; never infer by mtime |
| Runtime state | Runtime | Translate to user-facing working status |
| Legal commands | Runtime capability contract | Add labels/icons only |
| Artifact validity | Validator and Runtime artifact store | Present verified identities/references |
| Draft identity | Artifact SHA-256 | Carry exact hash on dangerous commands |
| Revision authorization | Revision authorization contract | Forward exact plan/draft/action binding |
| Draft approval | Exact approval contract | Forward exact revised-draft hash |
| Production effect | Writeback verification evidence | Produce safety text only from evidence |
| Production mutation | Canonical Writeback | Never write production files |
| GUI display status | Middleware presenter | Combine canonical and working status |
| Selected historical task | GUI session | Read-only selection; never changes active task |
| Bookshelf cache | No authority | Disposable registry-derived summary only |
| Event notification | Event bridge | Notify clients of possible changes |
| Event truth | No authority | Clients refetch authoritative snapshot |

