async (page) => {
  let workspace = null
  await page.context().unrouteAll()
  await page.context().route('**/api/**', async (route) => {
    const request = route.request()
    const path = request.url().replace(/^https?:\/\/[^/]+/, '').split('?')[0]
    const base = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }
    let data
    if (request.method() === 'POST' && path.endsWith('/editor-workspace/autosave')) {
      const body = request.postDataJSON()
      workspace = {
        schema_version: 'editor-workspace-draft-v1.0', story_id: 'story-a', timeline_id: 'main', task_id: 'task-a',
        base_artifact_id: body.base_artifact_id, base_sha256: body.base_sha256,
        workspace_revision: (workspace?.workspace_revision || 0) + 1,
        editor_content: body.editor_content, updated_at: new Date().toISOString(), stale_base: false,
        submitted: false, submission_receipt: null, runtime_artifact: false, audited: false,
        approved: false, indexed: false, production_effect: false,
      }
      return route.fulfill({ status: 200, json: { workspace } })
    }
    if (request.method() === 'POST' && path.endsWith('/author-edits')) {
      workspace = { ...workspace, submitted: true, submission_receipt: { command_id: 'phase4-submit' } }
      return route.fulfill({ status: 202, json: { command_receipt: { command_id: 'phase4-submit', dispatch_state: 'resolved' }, deduplicated: false } })
    }
    if (path === '/api/books/story-a/home') {
      data = { ...base, story: { title: '雾港来信' }, timelines: [{ timeline_id: 'main', name: '主时间线' }], published_summary: null }
    } else if (path === '/api/books/story-a/timelines/main/chapters') {
      data = { ...base, story_id: 'story-a', timeline_id: 'main', chapters: [{ volume: 1, chapter: 2, scenes: [1, 2], canonical_status: 'none', working_status: 'stopped', display_status: '审阅完成，等待作者处理', active_task_id: 'task-a' }] }
    } else if (path === '/api/books/story-a/timelines/main/chapters/1/2') {
      data = {
        ...base, story: { title: '雾港来信' }, timeline: { name: '主时间线' }, chapter: { volume: 1, chapter: 2, scene: 1 },
        canonical_status: 'none', working_status: 'stopped', display_status: '审阅完成，等待作者处理', active_task_id: 'task-a', selected_task_id: 'task-a',
        task_history: [{ task_id: 'task-a', status: 'STOP_BEFORE_REVISION', updated_at: '2026-08-01T10:00:00Z', is_active: true }],
        outline: { status: 'available' }, draft: { producer: 'generator' }, review: { available: true }, revision: { available: true }, approval: { available: false, awaiting: false },
        available_actions: [{ ...base, command: 'submit_author_edit', enabled: true, label: '提交作者修改', description: '将作者稿提交给 Runtime 并执行 Full Audit。', danger: 'confirm', required_fields: ['expected_snapshot_token', 'base_artifact_id', 'base_draft_sha256', 'edited_content'], reason_code: null }],
        snapshot_token: 'snapshot-a', production_effect: { status: 'verified_unchanged', message: '正式资料未被本地编辑修改。', evidence: {} }, developer_available: false,
      }
    } else if (path.endsWith('/snapshot')) {
      data = { ...base, story_id: 'story-a', timeline_id: 'main', task_id: 'task-a', active_task_id: 'task-a', runtime_state: 'STOP_BEFORE_REVISION', checkpoint: null, artifacts: {}, active_draft: { artifact_id: 'draft-a', artifact_type: 'rendered_draft', sha256: 'a'.repeat(64), producer: 'generator' }, runtime_capabilities: [], snapshot_token: 'snapshot-a', production_effect: {}, updated_at: '2026-08-01T10:00:00Z' }
    } else if (path.endsWith('/content/draft-a')) {
      data = { schema_version: 'gui-content-v1.0', task_id: 'task-a', artifact_id: 'draft-a', artifact_type: 'rendered_draft', sha256: 'a'.repeat(64), content: '潮声越过旧码头。\n\n林澈把最后一页稿纸压在铜灯下，窗外的雾正沿着石阶缓慢上升。钟楼敲过十点，远处汽笛声切开夜色，又很快被海风吞没。\n\n她没有立刻落笔。审阅意见停在段落边缘，像一枚尚未拆封的信标。所有修改都必须由她明确提交，自动保存不会越过 Runtime 边界。' }
    } else if (path.endsWith('/review')) {
      data = { ...base, task_id: 'task-a', audit: { status: 'validated', result: 'release_blocked', issue_count: 1, issues: [{ issue_id: 'i-1', title: '结尾节奏需要收紧', description: '保留场景动作，减少重复意象。', severity: '提示' }] }, content_ref: null }
    } else if (path.endsWith('/revision')) {
      data = { ...base, task_id: 'task-a', draft_sha256: 'a'.repeat(64), revision_plan_sha256: 'b'.repeat(64), actions: [{ action_id: 'r-1', title: '收紧结尾节奏', description: '删除重复意象，保留决定性的停顿。' }], authorization: null }
    } else if (path.endsWith('/approval')) {
      data = { ...base, task_id: 'task-a', revised_draft_sha256: null, draft_artifact_id: 'draft-a', draft_sha256: 'a'.repeat(64), producer: 'generator', approval_id: null, ready: false }
    } else if (path.endsWith('/editor-workspace')) {
      data = { workspace }
    } else {
      return route.fulfill({ status: 404, json: { error: { code: 'NOT_FOUND', message: 'Fixture route missing.' } } })
    }
    await route.fulfill({ status: 200, json: data })
  })
}
