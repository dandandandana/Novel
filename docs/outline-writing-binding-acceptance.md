# Phase 8C Acceptance

Status: complete.

Required deterministic gates:

- [x] Formal Outline-only chapter and scene appear in Writing navigation.
- [x] History-only and Runtime-only coordinates remain visible.
- [x] Workspace projects exact target documents, token, capability and disabled reason.
- [x] Start request requires only the expected Formal Outline token in addition to existing fields.
- [x] Stale/missing/incomplete targets fail before Runtime task or model execution.
- [x] Server-generated binding is persisted in `RuntimeTask.request` in stack order.
- [x] Planning validates target plus ID/key/version/SHA before Ruler execution.
- [x] Start command replay is idempotent and new commands still honor active-task exclusion.
- [x] Chapter selection never silently becomes scene selection.
- [x] Focused backend/frontend gates and full deterministic regression pass.
- [x] Production manifest is unchanged.
- [x] Final independent Luna re-audit returned `OUTLINE_TO_WRITING_BINDING_PASS` with no blocking finding.

Evidence:

- Backend: `620 passed in 542.10s`.
- Frontend: `30` files, `75` tests passed.
- Production: `814` entries; digest unchanged at `00eccd9c7bf573c58b7ce0495d6c25bfbe5a3c2c6401242eeca2eee2d022d662`.
- Protected files: Runtime state/service/planning/server hashes unchanged; only the authorized `outline.py` and `runtime_pipeline.py` changes occurred.
- Real model/provider calls: `0`.

Final result: OUTLINE_TO_WRITING_BINDING_PASS
