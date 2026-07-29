# Knowledge Middleware v0.1

`novel_rag.knowledge_middleware` is a GUI/client adapter around
`KnowledgeService`. It contains a composition root, logical scope guard, command
delegates, read-only queries, and presenters.

The middleware may add labels, descriptions, danger level, and developer-only
diagnostics. It consumes the capabilities projected by the Core snapshot and
does not maintain a state-to-command legality table.

Normal views expose titles, types, entity, status, version, authority,
searchability, source, and logical scope. They hide physical paths, SQLite IDs,
chunks, and embedding/index internals. Developer document detail may include
read-only source and metadata diagnostics. No diagnostic command can force
publish, skip validation, mark verification passed, edit a production path, or
force an index.

