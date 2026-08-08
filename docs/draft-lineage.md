# Draft Lineage

Draft files and historical evidence are immutable. Runtime never overwrites an old draft or mutates an old audit/plan/approval to add a `stale` flag.

Each draft artifact records source artifact identities. The authoritative `active_draft` pointer selects exactly one registered, validated draft:

```text
rendered_draft (generator)
  -> revised_draft (reviser)
  -> author_edited_draft (author)
  -> full audit
```

An author submission creates `artifact_invalidation` evidence containing the author draft that caused the change and the prior lifecycle artifacts excluded from the active lineage. Audit reports, Revision Plans, authorizations, Re-Audits, and approval readiness remain readable historical evidence; active queries exclude their invalidated identities.

Developer diagnostics expose the active reference, artifact sources, producer metadata, and invalidation projections read-only. There is no operation to force an active draft, mark an Audit passed, or edit an artifact file.
