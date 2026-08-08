async (page) => {
  const scope = { kind: 'story', story_id: 'story-a', timeline_id: 'main' }
  const snapshot = {
    schema_version: 'knowledge-import-v0.1', import_id: 'ki-browser', scope, state: 'READY_FOR_CONFIRMATION',
    state_label: '等待精确确认', state_description: '版本、冲突和影响预览已生成。',
    source_upload_sha256: 'a'.repeat(64), proposal_sha256: 'b'.repeat(64), validation_sha256: 'c'.repeat(64),
    plan_sha256: 'd'.repeat(64), preview_sha256: 'e'.repeat(64), approval_sha256: null, transaction_id: null,
    verification_sha256: null, snapshot_token: 'knowledge-snapshot-browser', production_effect: 'verified_unchanged',
    created_at: '2026-08-01', updated_at: '2026-08-01', last_error: null, cleanup_eligible: false,
    actions: [
      { command: 'update_proposal', label: '保存资料建议', description: '保存当前 Proposal', danger_level: 'normal', enabled: true },
      { command: 'validate_proposal', label: '重新检查', description: '重新生成预览', danger_level: 'normal', enabled: true },
      { command: 'approve_knowledge_publish', label: '确认 Canon 更新', description: '按当前精确预览发布', danger_level: 'danger', enabled: true },
      { command: 'cancel_import', label: '暂不导入', description: '取消且不影响正式资料', danger_level: 'normal', enabled: true },
    ],
  }
  const proposal = {
    schema_version: 'knowledge-import-v0.1', import_id: 'ki-browser', source_upload_sha256: 'a'.repeat(64),
    knowledge_kind_options: [
      { knowledge_kind: 'character_reference', document_type: 'reference', label: '人物参考资料' },
      { knowledge_kind: 'world_reference', document_type: 'reference', label: '世界参考资料' },
      { knowledge_kind: 'canon_change', document_type: 'canon', label: '正式 Canon 更新' },
      { knowledge_kind: 'style_material', document_type: 'style_sample', label: '风格材料' },
    ],
    documents: [
      { proposal_document_id: 'mira-canon', title: '米拉人物状态更新', knowledge_kind: 'canon_change', proposed_document_type: 'canon', entity: 'character', metadata: {}, normalized_content: '米拉确认灯塔信号来自十年前失踪的航线档案。\n她决定暂时隐瞒档案来源，只向港务长报告信号规律。', document_key_intention: 'canon-character-mira', version_intention: 'new_version', semantic_conflict_advisories: [], retrieval_queries: ['米拉 灯塔信号', '失踪航线档案'], included: true },
      { proposal_document_id: 'harbor-reference', title: '旧港灯塔信号记录', knowledge_kind: 'world_reference', proposed_document_type: 'reference', entity: 'world', metadata: {}, normalized_content: '旧港灯塔每十五分钟重复一次三短一长信号，雨夜会提前约四十秒。', document_key_intention: 'reference-world-harbor-signal', version_intention: null, semantic_conflict_advisories: ['信号时间与旧版资料存在轻微偏差，请确认是否属于新版本。'], retrieval_queries: ['旧港 灯塔 三短一长'], included: true },
    ],
  }
  const validation = { schema_version: 'knowledge-import-v0.1', status: 'passed', errors: [], included_documents: 2, validation_sha256: 'c'.repeat(64) }
  const preview = {
    schema_version: 'knowledge-import-v0.1', import_id: 'ki-browser', target_scope: scope, source_upload_sha256: 'a'.repeat(64),
    import_plan_sha256: 'd'.repeat(64), preview_sha256: 'e'.repeat(64), structural_conflicts: [], approval_required: true,
    documents: [
      { proposal_document_id: 'mira-canon', normalized_document_sha256: 'f'.repeat(64), title: '米拉人物状态更新', document_type: 'canon', resolved_document_key: 'canon-character-mira', current_version: '2.0', proposed_version: '2.1', resolved_supersedes: 'canon-character-mira-v2.0', duplicate_status: 'NEW_VERSION_REQUIRED', duplicate_label: '将创建新版本', semantic_conflict_advisories: [], retrieval_queries: ['米拉 灯塔信号'], validation_status: 'passed', structural_conflicts: [], diff: ['--- current', '+++ proposed', '+确认灯塔信号来自失踪航线档案', '+暂时隐瞒档案来源'], index_effect: 'target_scope_only', index_effect_label: '仅更新当前作品与时间线的检索索引' },
      { proposal_document_id: 'harbor-reference', normalized_document_sha256: '9'.repeat(64), title: '旧港灯塔信号记录', document_type: 'reference', resolved_document_key: 'reference-world-harbor-signal', current_version: null, proposed_version: '1.0', resolved_supersedes: null, duplicate_status: 'NONE', duplicate_label: '新增资料', semantic_conflict_advisories: ['信号时间与旧版资料存在轻微偏差，请确认是否属于新版本。'], retrieval_queries: ['旧港 灯塔 三短一长'], validation_status: 'passed', structural_conflicts: [], diff: ['--- current', '+++ proposed', '+旧港灯塔每十五分钟重复一次三短一长信号'], index_effect: 'target_scope_only', index_effect_label: '仅更新当前作品与时间线的检索索引' },
    ],
  }
  const verified = { ...snapshot, state: 'VERIFIED', state_label: '资料已正式发布', state_description: '正式资料和检索验证均已完成。', verification_sha256: '8'.repeat(64), actions: [] }
  const result = { schema_version: 'knowledge-import-v0.1', target_scope: scope, document_indexed: true, missing_documents: [], chunk_count: 6, positive_queries: [{ query: '米拉 灯塔信号', matched: true }], isolation_queries: [{ kind: 'index_story_identity', passed: true }], deprecated_retrieved: 0, draft_retrieved: 0, cross_story_leaks: 0, runtime_artifact_indexed: 0, unapproved_proposal_indexed: 0, quarantine_upload_indexed: 0, status: 'passed', verification_sha256: '8'.repeat(64) }
  let currentSnapshot = snapshot

  await page.context().unrouteAll()
  await page.context().route('**/api/**', async (route) => {
    const request = route.request()
    const path = request.url().replace(/^https?:\/\/[^/]+/, '').split('?')[0]
    if (path === '/api/books/story-a/home') return route.fulfill({ status: 200, json: { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore', story: { title: '雾港来信', description: '一封迟到十年的信。' }, timelines: [{ timeline_id: 'main', name: '主时间线' }], published_summary: null } })
    if (path === '/api/knowledge-imports/ki-browser' && request.method() === 'GET') return route.fulfill({ status: 200, json: currentSnapshot })
    if (path === '/api/knowledge-imports/ki-browser/proposal') return route.fulfill({ status: 200, json: proposal })
    if (path === '/api/knowledge-imports/ki-browser/validation') return route.fulfill({ status: 200, json: validation })
    if (path === '/api/knowledge-imports/ki-browser/preview') return route.fulfill({ status: 200, json: preview })
    if (path === '/api/knowledge-imports/ki-browser/result') return route.fulfill({ status: 200, json: result })
    if (path === '/api/knowledge-imports/ki-browser/approve' && request.method() === 'POST') {
      await page.evaluate(value => { window.__phase9ApprovalRequest = value }, request.postDataJSON())
      currentSnapshot = verified
      return route.fulfill({ status: 202, json: verified })
    }
    if (path.endsWith('/proposal') && request.method() === 'POST') return route.fulfill({ status: 202, json: snapshot })
    return route.fulfill({ status: 404, json: { error: { code: 'NOT_FOUND', message: path } } })
  })
}
