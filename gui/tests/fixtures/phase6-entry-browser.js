async (page) => {
  const base = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }
  const summary = {
    stale: false, updated_at: '2026-08-01 18:30',
    writing_summary: { label: '第 4 卷 · 第 18 章', detail: '正文已通过审阅，等待批准。' },
    outline_status: { label: '正式大纲可用', detail: '已发布至第 4 卷。', ready: true },
    knowledge_status: { label: '42 份正式资料', detail: 'Canon 18 · Reference 24', ready: true },
    pending_work: { review: 2, approval: 1, detail: '有 3 项需要作者处理。' },
    recent_formal_writeback: { label: '第 17 章', detail: '今天 17:42 已保存并验证。', verified: true },
  }
  await page.context().unrouteAll()
  await page.context().route('**/api/**', async (route) => {
    const req = route.request()
    const path = req.url().replace(/^https?:\/\/[^/]+/, '').split('?')[0]
    if (req.method() === 'POST' && path === '/api/projects') {
      const body = req.postDataJSON()
      await page.evaluate((value) => localStorage.setItem('phase6-create-request', JSON.stringify(value)), body)
      return route.fulfill({ status: 202, json: {
        schema_version: 'project-middleware-v0.1', initialization_id: 'init-new', command_id: body.command_id,
        story_id: 'story-created', timeline_id: 'main', title: body.project.title, description: body.project.description,
        state: 'READY', current_step: 'verified', failure: null, verification: { registry: true, timeline: true, layout: true, index: true },
        capabilities: { retry_project_initialization: false }, retry_allowed: false, user_message: '项目已创建，可以打开。',
      } })
    }
    if (req.method() === 'POST' && path.endsWith('/retry')) return route.fulfill({ status: 202, json: {
      schema_version: 'project-middleware-v0.1', initialization_id: 'init-b', command_id: 'retry-b', story_id: 'story-b', timeline_id: 'main', title: '白塔手记', description: '', state: 'READY', current_step: 'verified', failure: null, verification: { all: true }, capabilities: { retry_project_initialization: false }, retry_allowed: false, user_message: '项目已创建，可以打开。',
    } })
    let data
    if (path === '/api/books') data = { ...base, generated_at: '2026-08-01T18:30:00Z', books: [
      { story_id: 'story-a', title: '雾港来信', description: '一封迟到十年的信，重新打开港城失踪案。', ready_to_open: true, initialization: { initialization_id: 'init-a', user_message: '项目已创建，可以打开。', failure: null }, published_summary: summary, summary_stale: false },
      { story_id: 'story-b', title: '白塔手记', description: '塔下保存着旧王朝最后一批航海记录。', ready_to_open: false, initialization: { initialization_id: 'init-b', failure: { message: '独立索引验证尚未完成。', recoverable: true } }, published_summary: null, summary_stale: true },
      { story_id: 'story-c', title: '雪线以南', description: '一支测绘队在冬季封山前失去联络。', ready_to_open: false, initialization: { initialization_id: 'init-c', failure: null }, published_summary: null, summary_stale: true },
    ] }
    else if (/^\/api\/books\/[^/]+\/home$/.test(path)) data = { ...base, story: { title: path.includes('story-created') ? '新作品' : '雾港来信', description: '一封迟到十年的信，重新打开港城失踪案。' }, timelines: [{ timeline_id: 'main', name: '主时间线' }, { timeline_id: 'branch-b', name: '支线 B' }], published_summary: summary }
    else return route.fulfill({ status: 404, json: { error: { code: 'NOT_FOUND', message: path } } })
    await route.fulfill({ status: 200, json: data })
  })
}
