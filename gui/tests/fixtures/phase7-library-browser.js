async (page) => {
  const documents = [
    { document_id: 'mira-v2', title: '米拉人物设定', type: 'canon', entity: 'character', status: 'canon', version: '2.0', updated_at: '2026-08-01', searchable: true, canon_authority: true, source: 'knowledge_import', scope: { story_id: 'story-a', timeline_id: 'main' }, supersedes: ['mira-v1'] },
    { document_id: 'mira-v1', title: '米拉人物设定', type: 'canon', entity: 'character', status: 'deprecated', version: '1.0', updated_at: '2026-07-02', searchable: false, canon_authority: true, source: 'knowledge_import', scope: { story_id: 'story-a', timeline_id: 'main' }, supersedes: [] },
    { document_id: 'harbor-ref', title: '旧港航线记录', type: 'reference', entity: 'world', status: 'active', version: '1.0', updated_at: '2026-07-30', searchable: true, canon_authority: false, source: 'knowledge_import', scope: { story_id: 'story-a', timeline_id: 'main' }, supersedes: [] },
    { document_id: 'style-ref', title: '港城雨夜描写样本', type: 'reference', entity: 'style', status: 'active', version: '1.2', updated_at: '2026-07-28', searchable: true, canon_authority: false, source: 'author_reference', scope: { story_id: 'story-a', timeline_id: 'main' }, supersedes: ['style-ref-v1'] },
  ]
  const content = {
    'mira-v2': '米拉是港务档案馆的夜班管理员。\n\n她熟悉旧港航线与封存卷宗，但不会主动泄露档案来源。',
    'mira-v1': '米拉的早期人物设定。',
    'harbor-ref': '旧港在冬季只开放北侧航道，灯塔信号每十五分钟重复一次。',
    'style-ref': '雨落在旧铁栏杆上，声音比远处的汽笛更近。',
  }
  await page.context().unrouteAll()
  await page.context().route('**/api/**', async (route) => {
    const path = route.request().url().replace(/^https?:\/\/[^/]+/, '').split('?')[0]
    if (path === '/api/books/story-a/home') return route.fulfill({ status: 200, json: {
      schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore',
      story: { title: '雾港来信', description: '一封迟到十年的信。' },
      timelines: [{ timeline_id: 'main', name: '主时间线' }], published_summary: null,
    } })
    if (path === '/api/knowledge/library') return route.fulfill({ status: 200, json: { documents } })
    const match = path.match(/^\/api\/knowledge\/documents\/(.+)$/)
    if (match) {
      const id = decodeURIComponent(match[1])
      const selected = documents.find((item) => item.document_id === id)
      if (!selected) return route.fulfill({ status: 404, json: { error: { message: '资料不存在' } } })
      const history = id.startsWith('mira') ? documents.filter((item) => item.document_id.startsWith('mira')) : [selected]
      return route.fulfill({ status: 200, json: {
        ...selected, content: content[id], version_history: history,
        retrieval_evidence: { indexed: selected.searchable, scope_verified: true, searchable: selected.searchable, status: selected.status },
      } })
    }
    return route.fulfill({ status: 404, json: { error: { message: path } } })
  })
}
