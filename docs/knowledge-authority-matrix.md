# Knowledge Authority Matrix

| Concern | Authority |
|---|---|
| Upload identity | Upload / Knowledge Service |
| Story and timeline validity | Registry / Core |
| Shared import permission | Knowledge Service |
| Semantic extraction and conflict suggestions | AI proposal only |
| User meaning | User-edited proposal |
| Document schema validity | Deterministic validator |
| document_key, version, supersedes | Knowledge Planner |
| Structural/version conflicts | Knowledge Planner / validator |
| Import lifecycle | Knowledge Service |
| Publication authorization | Exact user approval |
| Durable document mutation | Knowledge Publish Transaction |
| Index legality | Knowledge Service |
| Index mutation | Knowledge Index Service / existing Index Core |
| Retrievability and isolation | Index Verification |
| GUI presentation | Knowledge Middleware presenter |

The middleware may project labels, danger levels, and disabled reasons. It must not
own a second state machine, infer command legality, accept physical paths from a
normal client, or mutate formal documents/indexes directly.

