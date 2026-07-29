# Reference Document Model v0.1

`reference` is a formal story document type stored under
`stories/<story_id>/reference/`. It is loaded, validated, chunked, and indexed by
the same Core pipeline as other story documents.

- status: `active` for the current version;
- searchable: yes;
- canon authority: no;
- authority precedence: Canon before Reference;
- isolation: exact story/timeline only;
- versioning: stable document key, explicit new-version intention, supersedes,
  and deprecated archive;
- drafts, proposals, and uploads: never stored in this slot.

Minimum metadata is the standard document contract plus `document_id`,
`document_key`, `entity`, and Knowledge content identity. The body may be
structured or use `knowledge.content` for normalized prose. Existing stories do
not require migration before their first Reference publish; the formal directory
is created transactionally when needed.

