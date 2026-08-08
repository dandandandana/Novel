import type {
  ApprovalView,
  ApproveDraftRequest,
  AuthorizeRevisionRequest,
  ChapterDirectoryView,
  ChapterWorkspaceView,
  CommandReceiptView,
  ContentView,
  EventPollView,
  EditorWorkspaceEnvelopeView,
  SaveEditorWorkspaceRequest,
  DiscardEditorWorkspaceRequest,
  ReviewView,
  RevisionView,
  RetryTaskRequest,
  StartChapterRequest,
  SubmitAuthorEditRequest,
  TaskCommandRequest,
  TaskSnapshotView,
  WritebackView,
} from '../generated/contracts'
import type { GuiTransport, TransportOptions } from '../transport/fetchTransport'
import { query } from '../transport/fetchTransport'

export class WritingClient {
  constructor(private readonly transport: GuiTransport) {}

  listChapters(storyId: string, timelineId: string, options?: TransportOptions): Promise<ChapterDirectoryView> {
    return this.transport.get(`/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/chapters`, options)
  }

  getWorkspace(
    storyId: string,
    timelineId: string,
    volume: number,
    chapter: number,
    selection: { scene?: number; selectedTaskId?: string } = {},
    options?: TransportOptions,
  ): Promise<ChapterWorkspaceView> {
    return this.transport.get(
      `/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/chapters/${volume}/${chapter}${query({ scene: selection.scene, selected_task_id: selection.selectedTaskId })}`,
      options,
    )
  }

  getCanonicalContent(
    storyId: string,
    timelineId: string,
    volume: number,
    chapter: number,
    options?: TransportOptions,
  ): Promise<ContentView> {
    return this.transport.get(
      `/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/chapters/${volume}/${chapter}/canonical-content`,
      options,
    )
  }

  getSnapshot(storyId: string, timelineId: string, taskId: string, options?: TransportOptions): Promise<TaskSnapshotView> {
    return this.taskView(storyId, timelineId, taskId, 'snapshot', options)
  }

  getReview(storyId: string, timelineId: string, taskId: string, options?: TransportOptions): Promise<ReviewView> {
    return this.taskView(storyId, timelineId, taskId, 'review', options)
  }

  getRevision(storyId: string, timelineId: string, taskId: string, options?: TransportOptions): Promise<RevisionView> {
    return this.taskView(storyId, timelineId, taskId, 'revision', options)
  }

  getApproval(storyId: string, timelineId: string, taskId: string, options?: TransportOptions): Promise<ApprovalView> {
    return this.taskView(storyId, timelineId, taskId, 'approval', options)
  }

  getWriteback(storyId: string, timelineId: string, taskId: string, options?: TransportOptions): Promise<WritebackView> {
    return this.taskView(storyId, timelineId, taskId, 'writeback', options)
  }

  getContent(storyId: string, timelineId: string, taskId: string, artifactId: string, options?: TransportOptions): Promise<ContentView> {
    return this.transport.get(`${this.taskRoot(storyId, timelineId, taskId)}/content/${encodeURIComponent(artifactId)}`, options)
  }

  pollEvents(storyId: string, timelineId: string, taskId: string, afterToken?: string, options?: TransportOptions): Promise<EventPollView> {
    return this.transport.get(`${this.taskRoot(storyId, timelineId, taskId)}/events${query({ after_token: afterToken })}`, options)
  }

  startChapter(request: StartChapterRequest, options?: TransportOptions): Promise<CommandReceiptView> {
    return this.command('start_chapter', request, options)
  }

  resumeTask(request: TaskCommandRequest, options?: TransportOptions): Promise<CommandReceiptView> {
    return this.command('resume_task', request, options)
  }

  cancelTask(request: TaskCommandRequest, options?: TransportOptions): Promise<CommandReceiptView> {
    return this.command('cancel_task', request, options)
  }

  retryTask(request: RetryTaskRequest, options?: TransportOptions): Promise<CommandReceiptView> {
    return this.command('retry_task', request, options)
  }

  authorizeRevision(request: AuthorizeRevisionRequest, options?: TransportOptions): Promise<CommandReceiptView> {
    return this.command('authorize_revision', request, options)
  }

  approveDraft(request: ApproveDraftRequest, options?: TransportOptions): Promise<CommandReceiptView> {
    return this.command('approve_draft', request, options)
  }

  submitAuthorEdit(request: SubmitAuthorEditRequest, options?: TransportOptions): Promise<CommandReceiptView> {
    return this.transport.post(
      `${this.taskRoot(request.story_id, request.timeline_id, request.task_id)}/author-edits`,
      {
        command_id: request.command_id,
        expected_snapshot_token: request.expected_snapshot_token,
        base_artifact_id: request.base_artifact_id,
        base_draft_sha256: request.base_draft_sha256,
        edited_content: request.edited_content,
      },
      options,
    )
  }

  getEditorWorkspace(storyId: string, timelineId: string, taskId: string, options?: TransportOptions): Promise<EditorWorkspaceEnvelopeView> {
    return this.taskView(storyId, timelineId, taskId, 'editor-workspace', options)
  }

  autosaveEditorWorkspace(storyId: string, timelineId: string, taskId: string, request: SaveEditorWorkspaceRequest, options?: TransportOptions): Promise<EditorWorkspaceEnvelopeView> {
    return this.transport.post(`${this.taskRoot(storyId, timelineId, taskId)}/editor-workspace/autosave`, request, options)
  }

  discardEditorWorkspace(storyId: string, timelineId: string, taskId: string, request: DiscardEditorWorkspaceRequest, options?: TransportOptions): Promise<EditorWorkspaceEnvelopeView> {
    return this.transport.post(`${this.taskRoot(storyId, timelineId, taskId)}/editor-workspace/discard`, request, options)
  }

  private taskRoot(storyId: string, timelineId: string, taskId: string): string {
    return `/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/tasks/${encodeURIComponent(taskId)}`
  }

  private taskView<T>(storyId: string, timelineId: string, taskId: string, view: string, options?: TransportOptions): Promise<T> {
    return this.transport.get(`${this.taskRoot(storyId, timelineId, taskId)}/${view}`, options)
  }

  private command(name: string, request: unknown, options?: TransportOptions): Promise<CommandReceiptView> {
    return this.transport.post(`/api/commands/${name}`, request, options)
  }
}
