async (page) => {
  const hash = (letter) => letter.repeat(64)
  const snapshot = {
    schema_version: 'outline-middleware-v0.1',
    import_id: 'oi-browser',
    target_scope: { kind: 'story', story_id: 'story-a', timeline_id: 'main' },
    state: 'READY_FOR_CONFIRMATION',
    source_upload_id: 'upload-a', source_upload_sha256: hash('a'),
    proposal_sha256: hash('b'), validation_sha256: hash('c'),
    plan_sha256: hash('d'), preview_sha256: hash('e'), verification_sha256: null,
    snapshot_token: 'snapshot-a', created_at: '2026-08-01T12:00:00Z', updated_at: '2026-08-01T12:04:00Z',
    last_error: null, production_effect: 'verified_unchanged',
    actions: [
      { command: 'update_outline_proposal', label: '修改建议', description: '保存应用层 Proposal', danger_level: 'normal', enabled: true },
      { command: 'validate_outline_proposal', label: '重新检查', description: '重新验证并生成预览', danger_level: 'normal', enabled: true },
      { command: 'confirm_outline_import', label: '确认发布', description: '按精确计划发布', danger_level: 'danger', enabled: true },
    ],
  }
  const proposal = {
    schema_version: 'outline-import-proposal-v0.1', import_id: 'oi-browser',
    source_upload_id: 'upload-a', source_upload_sha256: hash('a'),
    documents: [{
      proposal_document_id: 'chapter-18', title: '第十八章·雨港回声', level: 'chapter',
      coordinate_intention: { volume: 4, chapter: 18 }, operation_intention: 'replace',
      version_intention: 'auto_increment', included: true,
      content: { outline: { summary: '米拉在封存码头确认信号源，并决定保留未公开的航线证据。', goals: ['确认灯塔信号规律', '保留下一章冲突入口'], must_happen: ['旧档案编号与现场信号一致'] } },
    }],
  }
  const preview = {
    outline_import_plan_sha256: hash('d'), preview_sha256: hash('e'),
    documents: [{
      proposal_document_id: 'chapter-18', normalized_document_sha256: hash('f'), resolved_level: 'chapter',
      resolved_coordinate: { volume: 4, chapter: 18 }, operation: 'replaced', current_version: '1.0', proposed_version: '1.1',
      validation_status: 'valid', diff: { kind: 'replace', unified: '--- Current\n+++ Proposed\n- 米拉抵达旧港。\n+ 米拉确认灯塔信号与封存档案一致。' },
    }],
  }
  await page.context().unrouteAll()
  await page.context().route('**/api/**', async (route) => {
    const path = route.request().url().replace(/^https?:\/\/[^/]+/, '').split('?')[0]
    if (path === '/api/books/story-a/home') return route.fulfill({ status: 200, json: {
      schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore',
      story: { title: '雾港来信', description: '一封迟到十年的信。' },
      timelines: [{ timeline_id: 'main', name: '主时间线' }], published_summary: null,
    } })
    if (path === '/api/outline-imports/oi-browser') return route.fulfill({ status: 200, json: snapshot })
    if (path === '/api/outline-imports/oi-browser/proposal') return route.fulfill({ status: 200, json: proposal })
    if (path === '/api/outline-imports/oi-browser/preview') return route.fulfill({ status: 200, json: preview })
    return route.fulfill({ status: 404, json: { error: { message: path } } })
  })
}
