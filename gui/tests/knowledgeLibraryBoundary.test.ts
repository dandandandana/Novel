import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const view = readFileSync(new URL('../src/features/knowledge-library/KnowledgeLibraryView.vue', import.meta.url), 'utf8')
const presenter = readFileSync(new URL('../src/features/knowledge-library/model/knowledgeLibraryPresenter.ts', import.meta.url), 'utf8')

describe('Knowledge Library Phase 7 boundary', () => {
  it('is read-only and contains no import lifecycle or direct storage mutation', () => {
    expect(view).not.toMatch(/createUpload|analyze\(|updateProposal|confirmReference|approvePublish|post\(|postForm\(/)
    expect(`${view}\n${presenter}`).not.toMatch(/sqlite|source_file|database_path|quarantine_path/i)
  })

  it('exposes an explicit index retrieval test separate from list filtering', () => {
    expect(view).toContain('retrieval-test')
    expect(view).toContain('对当前作品与时间线的正式索引执行查询；此功能独立于左侧列表过滤。')
    expect(view).toContain('aria-label="运行真实召回测试"')
  })

  it('explicitly separates formal Library results from Proposal and Quarantine', () => {
    expect(view).toContain('Proposal、Quarantine 与未批准导入不会出现在这里')
    expect(view).toContain('搜索仅作用于当前正式列表')
  })

  it('keeps loading, empty and recoverable error states in the formal route', () => {
    expect(view).toContain('v-if="loading"')
    expect(view).toContain('v-else-if="error"')
    expect(view).toContain('documents.length === 0')
    expect(view).toContain('重新读取')
    expect(view).toContain('role="alert"')
  })
})
