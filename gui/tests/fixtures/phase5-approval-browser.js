async (page) => {
  let approved = false
  const base = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }
  const sha = 'c'.repeat(64)
  await page.context().unrouteAll()
  await page.context().route('**/api/**', async (route) => {
    const req = route.request()
    const path = req.url().replace(/^https?:\/\/[^/]+/, '').split('?')[0]
    if (req.method() === 'POST') {
      const body = req.postDataJSON()
      await page.evaluate((value) => localStorage.setItem('phase5-request', JSON.stringify(value)), { path, body })
      approved = true
      return route.fulfill({ status: 202, json: { ...base, command_id: body.command_id, status: 'accepted', replayed: false, snapshot_token: 'snapshot-verified', result: {} } })
    }
    const progress = approved
      ? { phase: 'verification', label: '正文已正式保存并验证', description: 'Canonical Writeback 与索引验证已完成。', busy: false, failed: false, known: true }
      : { phase: 'approval', label: '正文已通过 Re-Audit，等待批准', description: '批准将精确绑定当前展示稿。', busy: false, failed: false, known: true }
    const effect = approved ? { status: 'commit_verified', message: '正式资料已保存并验证。', evidence: {} } : { status: 'verified_unchanged', message: '正式资料尚未被本任务修改。', evidence: {} }
    let data
    if (path.endsWith('/home')) data = { ...base, story: { title: '雾港来信' }, timelines: [{ timeline_id: 'main', name: '主时间线' }], published_summary: null }
    else if (path.endsWith('/chapters')) data = { ...base, story_id: 'story-a', timeline_id: 'main', chapters: [{ volume: 1, chapter: 2, scenes: [1], canonical_status: approved ? 'committed' : 'none', working_status: approved ? 'idle' : 'awaiting_approval', display_status: approved ? '正文已正式保存' : '正文已通过审阅，等待批准', active_task_id: 'task-a' }] }
    else if (path.endsWith('/chapters/1/2')) data = {
      ...base, story: { title: '雾港来信' }, timeline: { name: '主时间线' }, chapter: { volume: 1, chapter: 2, scene: 1 }, canonical_status: approved ? 'committed' : 'none', working_status: approved ? 'idle' : 'awaiting_approval', display_status: approved ? '正文已正式保存' : '正文已通过审阅，等待批准', active_task_id: 'task-a', selected_task_id: 'task-a',
      task_history: [{ task_id: 'task-a', status: approved ? 'WRITEBACK_COMMITTED' : 'AWAITING_USER_APPROVAL', updated_at: '2026-08-01T10:00:00Z', is_active: true }], outline: { status: 'available' }, draft: { producer: 'reviser' }, review: { available: true }, revision: { available: true }, approval: { available: true, awaiting: !approved },
      available_actions: approved ? [] : [{ ...base, command: 'approve_draft', enabled: true, label: '批准正文', description: '精确批准当前展示稿。', danger: 'dangerous', required_fields: ['snapshot_token', 'draft_sha256'], reason_code: null }], snapshot_token: approved ? 'snapshot-verified' : 'snapshot-approval', production_effect: effect, developer_available: false,
    }
    else if (path.endsWith('/snapshot')) data = { ...base, story_id: 'story-a', timeline_id: 'main', task_id: 'task-a', active_task_id: 'task-a', runtime_state: approved ? 'WRITEBACK_COMMITTED' : 'AWAITING_USER_APPROVAL', checkpoint: null, artifacts: {}, active_draft: { artifact_id: 'draft-c', artifact_type: 'revised_draft', sha256: sha, producer: 'reviser' }, runtime_capabilities: [], runtime_progress: progress, snapshot_token: approved ? 'snapshot-verified' : 'snapshot-approval', production_effect: effect, updated_at: '2026-08-01T10:00:00Z' }
    else if (path.endsWith('/content/draft-c')) data = { schema_version: 'gui-content-v1.0', task_id: 'task-a', artifact_id: 'draft-c', artifact_type: 'revised_draft', sha256: sha, content: '潮声越过旧码头。\n\n林澈拆开那封信，因为封蜡上的潮汐纹正与失踪案留下的标记一致。\n\n她把证据压在铜灯下，等待最后批准。' }
    else if (path.endsWith('/review')) data = { ...base, task_id: 'task-a', audit: { kind: 're_audit', status: 'validated', result: 'pass', release_allowed: true, issue_count: 0, issues: [] }, content_ref: null }
    else if (path.endsWith('/revision')) data = { ...base, task_id: 'task-a', draft_sha256: sha, revision_plan_sha256: 'd'.repeat(64), actions: [{ action_id: 'r-1', title: '收紧结尾节奏', description: '已完成。' }], authorization: { content_ref: 'artifact:task-a:auth-a' } }
    else if (path.endsWith('/approval')) data = { ...base, task_id: 'task-a', revised_draft_sha256: sha, draft_artifact_id: 'draft-c', draft_sha256: sha, producer: 'reviser', approval_id: approved ? 'approval-a' : null, ready: !approved }
    else if (path.endsWith('/writeback')) data = { ...base, task_id: 'task-a', preview: approved ? { content_ref: 'artifact:task-a:preview-a' } : null, state_delta: approved ? { content_ref: 'artifact:task-a:delta-a' } : null, production_effect: effect }
    else if (path.endsWith('/editor-workspace')) data = { workspace: null }
    else return route.fulfill({ status: 404, json: { error: { code: 'NOT_FOUND', message: path } } })
    await route.fulfill({ status: 200, json: data })
  })
}
