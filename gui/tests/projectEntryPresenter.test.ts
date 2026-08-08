import { describe, expect, it } from 'vitest'
import type { BookHomeView, BookshelfView } from '../src/services/generated/contracts'
import { presentBookshelf, presentProjectHome } from '../src/features/bookshelf/model/projectEntryPresenter'

const contract = { schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore' }

describe('project entry presenters', () => {
  it('uses server readiness and recoverability without maintaining a frontend lifecycle matrix', () => {
    const view: BookshelfView = {
      ...contract,
      generated_at: '2026-08-01T10:00:00Z',
      books: [
        { story_id: 'ready-story', title: '雾港来信', ready_to_open: true, initialization: { state: 'FUTURE_READY_STATE' }, published_summary: { writing: { label: '第 18 章' } }, summary_stale: false },
        { story_id: 'failed-story', title: '远山', ready_to_open: false, initialization: { initialization_id: 'init-a', state: 'FUTURE_FAILED_STATE', failure: { message: '索引验证未完成', recoverable: true } }, published_summary: null, summary_stale: true },
      ],
    }
    const books = presentBookshelf(view)
    expect(books[0]).toMatchObject({ storyId: 'ready-story', readyToOpen: true, summaryLine: '第 18 章' })
    expect(books[1].initialization).toMatchObject({ initializationId: 'init-a', failed: true, retryAllowed: true, failureMessage: '索引验证未完成' })
  })

  it('presents only published project summary fields and preserves formal timeline identities', () => {
    const view: BookHomeView = {
      ...contract,
      story: { title: '雾港来信', description: '一封迟到十年的信。' },
      timelines: [{ timeline_id: 'main', name: '主时间线' }],
      published_summary: {
        stale: false,
        updated_at: '2026-08-01 18:30',
        writing_summary: { label: '第 4 卷 · 第 18 章', detail: '等待作者批准' },
        outline_status: { label: '正式大纲可用', ready: true },
        knowledge_status: { label: '42 份正式资料', ready: true },
        pending_work: { review: 2, approval: 1 },
        recent_formal_writeback: { label: '第 17 章', detail: '已验证', verified: true },
      },
    }
    const result = presentProjectHome('story-a', view)
    expect(result.timelines).toEqual([{ timelineId: 'main', name: '主时间线' }])
    expect(result.metrics.map((metric) => metric.value)).toEqual([
      '第 4 卷 · 第 18 章', '正式大纲可用', '42 份正式资料', '2 项审阅 · 1 项批准', '第 17 章',
    ])
  })
})
