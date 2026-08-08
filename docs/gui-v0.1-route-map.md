# GUI v0.1 route map

| Route | Screen | Required logical context |
|---|---|---|
| `/` | Redirect | none; redirects to `/books` |
| `/books` | Bookshelf | none |
| `/projects/:storyId` | Project Home | `storyId` |
| `/projects/:storyId/:timelineId/write` | Author Workspace | story + timeline; chapter/scene selection is workspace state |
| `/projects/:storyId/:timelineId/library` | Knowledge Library | story + timeline |
| `/projects/:storyId/:timelineId/import` | Add Material | story + timeline |
| `/projects/:storyId/:timelineId/import/knowledge/:importId` | Knowledge Proposal | story + timeline + import |
| `/projects/:storyId/:timelineId/import/outline/:importId` | Outline Proposal | story + timeline + import |
| `/projects/:storyId/:timelineId/developer` | Developer Mode | story + timeline; server capability required |

Routes contain logical IDs only. No route contains a filesystem path, database identity, artifact path, Runtime stage transition, or appearance-specific component tree. Unknown/missing context renders a safe not-found or selection state; it never falls back to another story or a hard-coded timeline.

