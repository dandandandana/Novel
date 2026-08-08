# Knowledge Publish Transaction v0.1

Knowledge publication is separate from chapter Writeback while reusing its
safety principles.

1. Recompute and validate the resolved plan and document hashes.
2. Validate exact user approval.
3. Check target and version-map dependency hashes.
4. Stage normalized documents and a target-scope SQLite index.
5. Journal each operation and persist a backup before mutation.
6. Write document/archive operations, then version-map, then the target index.
7. Verify target hashes, retrieval, story identity, and runtime/quarantine
   exclusion.
8. Mark `VERIFIED`; on failure restore operations in reverse order and verify
   their original hashes.

Story publication opens and replaces only `index/stories/<story_id>.db`. Shared
publication uses only `index/shared.db`. A single import never calls the global
all-story rebuild.

Persisted transaction IDs derive from exact plan and approval identities.
Replaying a committed transaction reconciles its journal instead of publishing a
second version. Safety text uses `commit_verified`, `rollback_verified`,
`verified_unchanged`, `pending_verification`, or `unknown` based on evidence.

