import type {
  ApprovalView,
  ChapterWorkspaceView,
  ContentView,
  ReviewView,
  RevisionView,
  TaskSnapshotView,
  WritebackView,
} from '../../../services/generated/contracts'
import type { WritingClient } from '../../../services/writing-client'
import type { WritingCoordinate, WritingWorkspaceResources } from '../model/writingWorkspacePresenter'

const record = (value: unknown): Record<string, unknown> => value && typeof value === 'object' && !Array.isArray(value)
  ? value as Record<string, unknown>
  : {}

export interface WritingScope {
  storyId: string
  timelineId: string
}

export async function loadReadOnlyWritingWorkspace(
  client: WritingClient,
  scope: WritingScope,
  coordinate: WritingCoordinate,
  selectedTaskId?: string,
): Promise<WritingWorkspaceResources> {
  const workspace = await client.getWorkspace(
    scope.storyId,
    scope.timelineId,
    coordinate.volume,
    coordinate.chapter,
    { scene: coordinate.scene, selectedTaskId },
  )
  const taskId = workspace.selected_task_id
  const canonicalRecord = record(workspace.canonical)
  if (!taskId) {
    const canonicalContent = typeof canonicalRecord.content_ref === 'string' && canonicalRecord.content_ref
      ? await client.getCanonicalContent(scope.storyId, scope.timelineId, coordinate.volume, coordinate.chapter)
      : null
    return { workspace: workspace as ChapterWorkspaceView, snapshot: null, content: null, canonicalContent, review: null, revision: null, approval: null, writeback: null }
  }

  const snapshot = await client.getSnapshot(scope.storyId, scope.timelineId, taskId)
  const activeDraft = record(snapshot.active_draft)
  const artifactId = typeof activeDraft.artifact_id === 'string' ? activeDraft.artifact_id : null
  const reviewAvailable = workspace.review.available === true
  const revisionAvailable = workspace.revision.available === true
  const [content, review, revision, approval, writeback] = await Promise.all([
    artifactId ? client.getContent(scope.storyId, scope.timelineId, taskId, artifactId) : Promise.resolve<ContentView | null>(null),
    reviewAvailable ? client.getReview(scope.storyId, scope.timelineId, taskId) : Promise.resolve<ReviewView | null>(null),
    revisionAvailable ? client.getRevision(scope.storyId, scope.timelineId, taskId) : Promise.resolve<RevisionView | null>(null),
    client.getApproval(scope.storyId, scope.timelineId, taskId),
    client.getWriteback(scope.storyId, scope.timelineId, taskId),
  ])
  return {
    workspace: workspace as ChapterWorkspaceView,
    snapshot: snapshot as TaskSnapshotView,
    content,
    canonicalContent: null,
    review,
    revision,
    approval: approval as ApprovalView,
    writeback: writeback as WritebackView,
  }
}
