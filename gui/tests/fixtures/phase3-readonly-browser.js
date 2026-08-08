async (page) => {
  await page.context().unrouteAll()
  await page.context().route('**/api/**', async (route) => {
    const path = route.request().url().replace(/^https?:\/\/[^/]+/, '').split('?')[0]
    const base = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }
    let data
    if (path === '/api/books/story-a/home') {
      data = { ...base, story: { title: '雾港来信' }, timelines: [{ timeline_id: 'main', name: '主时间线' }], published_summary: null }
    } else if (path === '/api/books/story-a/timelines/main/chapters') {
      data = {
        ...base,
        story_id: 'story-a',
        timeline_id: 'main',
        chapters: [
          { volume: 1, chapter: 2, scenes: [1, 2], canonical_status: 'none', working_status: 'awaiting_approval', display_status: '等待你的批准', active_task_id: 'task-a' },
          { volume: 1, chapter: 3, scenes: [], canonical_status: 'committed', working_status: 'idle', display_status: '已保存', active_task_id: null },
          { volume: 2, chapter: 7, scenes: [1], canonical_status: 'none', working_status: 'reviewing', display_status: '等待审阅', active_task_id: 'task-b' },
        ],
      }
    } else if (path === '/api/books/story-a/timelines/main/chapters/1/2') {
      data = {
        ...base,
        story: { title: '雾港来信' },
        timeline: { name: '主时间线' },
        chapter: { volume: 1, chapter: 2, scene: 1 },
        canonical_status: 'none',
        working_status: 'awaiting_approval',
        display_status: '等待你的批准',
        active_task_id: 'task-a',
        selected_task_id: 'task-a',
        task_history: [
          { task_id: 'task-old', status: 'FAILED', current_stage: 'audit', updated_at: '2026-07-31T09:00:00Z', is_active: false },
          { task_id: 'task-a', status: 'AWAITING_USER_APPROVAL', current_stage: null, updated_at: '2026-08-01T10:00:00Z', is_active: true },
        ],
        outline: { status: 'available' },
        draft: { producer: 'author', base_artifact_id: 'draft-old' },
        review: { available: true },
        revision: { available: true },
        approval: { available: false, awaiting: true },
        available_actions: [
          { ...base, command: 'approve_draft', enabled: true, label: '批准并保存', description: '批准当前精确稿件，并进入既有 Canonical Writeback。', danger: 'dangerous', required_fields: ['snapshot_token', 'draft_sha256'], reason_code: null },
          { ...base, command: 'future_force_write', enabled: true, label: '未来操作', description: '未知操作', danger: 'future', required_fields: [], reason_code: null },
        ],
        snapshot_token: 'snapshot-a',
        production_effect: { status: 'verified_unchanged', message: '正式资料没有被本任务修改。', evidence: {} },
        developer_available: false,
      }
    } else if (path.endsWith('/snapshot')) {
      data = {
        ...base,
        story_id: 'story-a', timeline_id: 'main', task_id: 'task-a', active_task_id: 'task-a', runtime_state: 'AWAITING_USER_APPROVAL', checkpoint: null,
        artifacts: {}, active_draft: { artifact_id: 'draft-a', artifact_type: 'author_edited_draft', sha256: 'a'.repeat(64), producer: 'author', base_artifact_id: 'draft-old' },
        runtime_capabilities: [], snapshot_token: 'snapshot-a', production_effect: {}, updated_at: '2026-08-01T10:00:00Z',
      }
    } else if (path.endsWith('/content/draft-a')) {
      data = {
        schema_version: 'gui-content-v1.0', task_id: 'task-a', artifact_id: 'draft-a', artifact_type: 'author_edited_draft', sha256: 'a'.repeat(64),
        content: '潮声越过旧码头。\n\n林澈把最后一页稿纸压在铜灯下，窗外的雾正沿着石阶缓慢上升。钟楼敲过十点，远处汽笛声切开夜色，又很快被海风吞没。\n\n她没有立刻落笔。审阅意见停在段落边缘，像一枚尚未拆封的信标。所有修改都已重新核对，而正式保存仍要等她亲手确认。\n\n门外传来两下克制的敲击。林澈合上参考册，目光回到当前候选稿。这里没有捷径，也没有替她决定的按钮。',
      }
    } else if (path.endsWith('/review')) {
      data = { ...base, task_id: 'task-a', audit: { status: 'validated', result: 'release_allowed', issue_count: 2, issues: [{ issue_id: 'i-1', title: '连续性已核对', description: '场景时间与上一章结尾一致。', severity: '通过' }, { issue_id: 'i-2', title: '结尾节奏', description: '最后两段已收紧，没有引入新的设定。', severity: '提示' }] }, content_ref: 'artifact:task-a:audit-a' }
    } else if (path.endsWith('/revision')) {
      data = { ...base, task_id: 'task-a', draft_sha256: 'a'.repeat(64), revision_plan_sha256: 'b'.repeat(64), actions: [{ action_id: 'r-1', title: '收紧结尾节奏', description: '删去重复意象，保留批准前的停顿。' }, { action_id: 'r-2', title: '校正时间提示', description: '将钟声与上一章时间锚点对齐。' }], authorization: null }
    } else if (path.endsWith('/approval')) {
      data = { ...base, task_id: 'task-a', revised_draft_sha256: 'a'.repeat(64), draft_artifact_id: 'draft-a', draft_sha256: 'a'.repeat(64), producer: 'author', approval_id: null, ready: true }
    } else {
      return route.fulfill({ status: 404, json: { error: { code: 'NOT_FOUND', message: 'Fixture route missing.' } } })
    }
    await route.fulfill({ status: 200, json: data })
  })
}
