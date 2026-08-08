async (page) => {
  const base = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }
  const sha = 'a'.repeat(64)
  await page.context().unrouteAll()
  await page.context().route('**/api/**', async (route) => {
    const req = route.request()
    const path = req.url().replace(/^https?:\/\/[^/]+/, '').split('?')[0]
    if (req.method() === 'POST') {
      const body = req.postDataJSON()
      await page.evaluate((value) => localStorage.setItem('phase5-request', JSON.stringify(value)), { path, body })
      return route.fulfill({ status: 202, json: { ...base, command_id: body.command_id, status: 'accepted', replayed: false, snapshot_token: 'snapshot-b', result: {} } })
    }
    let data
    if (path.endsWith('/home')) data = { ...base, story: { title: '雾港来信' }, timelines: [{ timeline_id: 'main', name: '主时间线' }], published_summary: null }
    else if (path.endsWith('/chapters')) data = { ...base, story_id: 'story-a', timeline_id: 'main', chapters: [{ volume: 1, chapter: 2, scenes: [1], canonical_status: 'none', working_status: 'revising', display_status: '审阅完成，等待作者处理', active_task_id: 'task-a' }] }
    else if (path.endsWith('/chapters/1/2')) data = {
      ...base, story: { title: '雾港来信' }, timeline: { name: '主时间线' }, chapter: { volume: 1, chapter: 2, scene: 1 },
      canonical_status: 'none', working_status: 'revising', display_status: '审阅完成，等待作者处理', active_task_id: 'task-a', selected_task_id: 'task-a',
      task_history: [{ task_id: 'task-a', status: 'STOP_BEFORE_REVISION', updated_at: '2026-08-01T10:00:00Z', is_active: true }],
      outline: { status: 'available' }, draft: { producer: 'generator' }, review: { available: true }, revision: { available: true }, approval: { available: false, awaiting: false },
      available_actions: [{ ...base, command: 'authorize_revision', enabled: true, label: '授权修订', description: '只执行明确选择的项目。', danger: 'confirm', required_fields: ['snapshot_token', 'draft_sha256', 'revision_plan_sha256', 'authorized_action_ids'], reason_code: null }],
      snapshot_token: 'snapshot-a', production_effect: { status: 'verified_unchanged', message: '正式资料尚未被本任务修改。', evidence: {} }, developer_available: false,
    }
    else if (path.endsWith('/snapshot')) data = { ...base, story_id: 'story-a', timeline_id: 'main', task_id: 'task-a', active_task_id: 'task-a', runtime_state: 'STOP_BEFORE_REVISION', checkpoint: null, artifacts: {}, active_draft: { artifact_id: 'draft-a', artifact_type: 'rendered_draft', sha256: sha, producer: 'generator' }, runtime_capabilities: [], runtime_progress: { phase: 'revision', label: '等待作者处理修订计划', description: '未经明确授权不会启动 Reviser。', busy: false, failed: false, known: true }, snapshot_token: 'snapshot-a', production_effect: {}, updated_at: '2026-08-01T10:00:00Z' }
    else if (path.endsWith('/content/draft-a')) data = { schema_version: 'gui-content-v1.0', task_id: 'task-a', artifact_id: 'draft-a', artifact_type: 'rendered_draft', sha256: sha, content: '潮声越过旧码头。\n\n林澈把最后一页稿纸压在铜灯下，窗外的雾正沿着石阶缓慢上升。\n\n审阅意见必须由她明确授权，Runtime 才会开始修订。' }
    else if (path.endsWith('/review')) data = { ...base, task_id: 'task-a', audit: { kind: 'full_audit', status: 'validated', result: 'fail', release_allowed: false, issue_count: 2, issues: [{ issue_id: 'i-1', title: '结尾节奏需要收紧', description: '保留场景动作，减少重复意象。', severity: '主要' }, { issue_id: 'i-2', title: '补足行动因果', description: '明确林澈为何在此刻拆信。', severity: '主要' }] }, content_ref: null }
    else if (path.endsWith('/revision')) data = { ...base, task_id: 'task-a', draft_sha256: sha, revision_plan_sha256: 'b'.repeat(64), actions: [{ action_id: 'r-1', title: '收紧结尾节奏', description: '删除重复意象，保留决定性的停顿。' }, { action_id: 'r-2', title: '补足行动因果', description: '用一句动作说明拆信的直接动机。' }], authorization: null }
    else if (path.endsWith('/approval')) data = { ...base, task_id: 'task-a', revised_draft_sha256: sha, draft_artifact_id: 'draft-a', draft_sha256: sha, producer: 'generator', approval_id: null, ready: false }
    else if (path.endsWith('/writeback')) data = { ...base, task_id: 'task-a', preview: null, state_delta: null, production_effect: { status: 'verified_unchanged', message: '正式资料尚未被本任务修改。', evidence: {} } }
    else if (path.endsWith('/editor-workspace')) data = { workspace: null }
    else return route.fulfill({ status: 404, json: { error: { code: 'NOT_FOUND', message: path } } })
    await route.fulfill({ status: 200, json: data })
  })
}
