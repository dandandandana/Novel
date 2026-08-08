# Project Lifecycle Contract v0.1

`create_project` accepts a logical `command_id` and project metadata: title, caller-provided `story_id`, description, initial timeline ID/name, language, and `inherit_shared`. It never accepts filesystem or database paths.

States are `CREATED`, `INITIALIZING`, `INITIALIZATION_FAILED`, `VERIFYING`, and `READY`. A durable receipt binds `command_id` to the normalized request hash. Reusing the command with the same request reconciles/returns the same initialization; a different request returns `COMMAND_ID_REUSE_CONFLICT`.

READY requires the global story registration, correctly owned initial timeline, complete known layout and registries, valid isolated story index, open-project query evidence, and bookshelf projection evidence. Failure preserves a structured code and retry capability. Retry inspects current evidence: registered scopes are preserved; only an unregistered partial scope proven by this receipt is safely rebuilt.

The public surface is create/get/retry only. Delete, rename, upload, Outline, Knowledge, generation, and Production mutation are excluded.
