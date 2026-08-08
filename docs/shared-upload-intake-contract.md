# Shared Upload Intake Contract v0.1

Shared Upload Intake is a horizontal byte-receipt service. It accepts a server-side stream or bounded bytes, a logical `command_id`, declared `upload_intent` (`outline_import` or `knowledge_import`), and an existing logical scope. It never parses domain semantics, publishes documents, mutates Registry, or touches indexes.

The canonical receipt contains `upload_id`, `command_id`, target scope, intent, safe/display filenames, media type, raw-byte size and SHA-256, received time, and `storage_state=RECEIVED`. No physical path is public.

Storage is scope-local runtime quarantine. A command is atomically promoted as one immutable directory only after bounded streaming, hashing, encoding/media validation, receipt persistence and close/fsync. Same command + same normalized request/content reconciles; a different request or content returns `COMMAND_ID_REUSE_CONFLICT`. Different commands remain distinct even for identical bytes.

`resolve_upload` verifies upload identity, expected scope, expected intent, optional expected SHA, and the stored bytes' current SHA before returning an immutable in-memory handle. Consumers never provide or open server paths.

Knowledge keeps its existing import identity, snapshot, Proposal, Planner, approval, transaction and verification semantics. Its upload command delegates byte receipt to Shared Intake and presents a backward-compatible Knowledge receipt. YAML structural parsing remains Knowledge-owned.
