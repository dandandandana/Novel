async (page) => {
  const base = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }
  const doc = (id, level, title, coordinate, content) => ({
    document_id: id, document_key: `outline:${id}`, level, outline_id: level === 'series' ? 'main' : null,
    title, version: '1.0', status: 'active', updated_at: '2026-08-01', coordinate,
    content, document_sha256: id.padEnd(64, 'a'),
  })
  const formal = {
    schema_version: 'formal-outline-read-v0.1',
    target_scope: { kind: 'story', story_id: 'story-a', timeline_id: 'main' },
    outline_snapshot_token: 'formal-snapshot-browser', document_count: 4,
    hierarchy: {
      series: [doc('series-main', 'series', '雾港来信·全书总纲', {}, { summary: '十年前失踪的航线档案重新出现。', goals: ['确认来信来源', '维持米拉的隐瞒动机'] })],
      volumes: [{ document: doc('volume-4', 'volume', '第四卷·潮汐档案', { volume: 4 }, { summary: '旧港封存区重新开放。' }), chapters: [{
        document: doc('chapter-18', 'chapter', '第十八章·雨港回声', { volume: 4, chapter: 18 }, { summary: '米拉确认灯塔信号与封存档案一致。', must_happen: ['保留未公开航线证据'] }),
        scenes: [doc('scene-2', 'scene', '场景二·灯塔控制室', { volume: 4, chapter: 18, scene: 2 }, { summary: '信号在整点前重复。', required_result: '米拉取得编号记录' })],
      }] }],
      orphan_chapters: [], orphan_scenes: [],
    },
    actions: [{ command: 'create_outline_edit_proposal', label: '作为 Proposal 编辑', description: '创建应用层建议', danger_level: 'normal', enabled: true }],
  }
  const interaction = {
    schema_version: 'outline-import-v0.1', import_id: 'oi-browser-edit', target_scope: formal.target_scope,
    state: 'PROPOSAL_READY', source_kind: 'formal_outline', formal_outline_snapshot_token: formal.outline_snapshot_token,
    source_upload_id: 'upload-formal', source_upload_sha256: 'a'.repeat(64), proposal_sha256: 'b'.repeat(64),
    validation_sha256: null, plan_sha256: null, preview_sha256: null, verification_sha256: null,
    snapshot_token: 'interaction-browser', created_at: '2026-08-01', updated_at: '2026-08-01', last_error: null,
    production_effect: 'verified_unchanged', actions: [],
  }
  const formalProposal = {
    schema_version: 'outline-import-v0.1', import_id: interaction.import_id,
    source_upload_id: interaction.source_upload_id, source_upload_sha256: interaction.source_upload_sha256,
    documents: [{ proposal_document_id: 'formal-chapter-18', title: '第十八章·雨港回声', level: 'chapter',
      coordinate_intention: { volume: 4, chapter: 18 }, operation_intention: 'replace', version_intention: 'auto_increment',
      content: { outline: { summary: '米拉确认灯塔信号与封存档案一致。' } }, included: true }],
  }
  await page.context().unrouteAll()
  await page.context().route('**/api/**', async (route) => {
    const request = route.request()
    const path = request.url().replace(/^https?:\/\/[^/]+/, '').split('?')[0]
    let data
    if (path === '/api/books/story-a/home') data = { ...base, story: { title: '雾港来信' }, timelines: [{ timeline_id: 'main', name: '主时间线' }], published_summary: null }
    else if (path === '/api/books/story-a/timelines/main/chapters') data = { ...base, story_id: 'story-a', timeline_id: 'main', chapters: [{ volume: 4, chapter: 18, scenes: [2], canonical_status: 'none', working_status: 'outline_only', display_status: '大纲已就绪', active_task_id: null }] }
    else if (path === '/api/books/story-a/timelines/main/chapters/4/18') data = {
      ...base, story: { title: '雾港来信' }, timeline: { name: '主时间线' }, chapter: { volume: 4, chapter: 18, scene: 2 },
      canonical_status: 'none', working_status: 'outline_only', display_status: '大纲已就绪', active_task_id: null, selected_task_id: null, task_history: [],
      outline: { status: 'available' }, draft: {}, review: { available: false }, revision: { available: false }, approval: { available: false, awaiting: false },
      available_actions: [], snapshot_token: null, production_effect: { status: 'verified_unchanged', message: '正式资料未修改。', evidence: {} }, developer_available: false,
    }
    else if (path === '/api/outlines/formal') data = formal
    else if (path === '/api/outline-imports/from-formal' && request.method() === 'POST') {
      const body = request.postDataJSON()
      await page.evaluate(value => { window.__phase8bEditRequest = value }, body)
      return route.fulfill({ status: 201, json: interaction })
    }
    else if (path === '/api/outline-imports/oi-browser-edit') data = interaction
    else if (path === '/api/outline-imports/oi-browser-edit/proposal') data = formalProposal
    else return route.fulfill({ status: 404, json: { error: { code: 'NOT_FOUND', message: path } } })
    await route.fulfill({ status: 200, json: data })
  })
}
