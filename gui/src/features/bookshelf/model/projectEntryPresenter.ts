import type { BookHomeView, BookshelfView, ProjectInitializationTransportView } from '../../../services/generated/contracts'

type UnknownRecord = Record<string, unknown>

const record = (value: unknown): UnknownRecord => value && typeof value === 'object' && !Array.isArray(value)
  ? value as UnknownRecord
  : {}
const text = (value: unknown, fallback = '') => typeof value === 'string' && value.trim() ? value.trim() : fallback
const bool = (value: unknown) => value === true
const integer = (value: unknown, fallback = 0) => typeof value === 'number' && Number.isInteger(value) ? value : fallback

export interface PresentedInitialization {
  initializationId: string | null
  message: string
  ready: boolean
  retryAllowed: boolean
  busy: boolean
  failed: boolean
  failureMessage: string
}

export interface PresentedBook {
  storyId: string
  title: string
  description: string
  readyToOpen: boolean
  summaryStale: boolean
  summaryLine: string
  updatedAt: string
  initialization: PresentedInitialization
}

export interface PresentedTimeline {
  timelineId: string
  name: string
}

export interface PresentedProjectMetric {
  key: 'writing' | 'outline' | 'knowledge' | 'pending' | 'writeback'
  label: string
  value: string
  detail: string
  tone: 'neutral' | 'success' | 'warning'
}

export interface PresentedProjectHome {
  storyId: string
  title: string
  description: string
  timelines: PresentedTimeline[]
  summaryAvailable: boolean
  summaryStale: boolean
  summaryUpdatedAt: string
  metrics: PresentedProjectMetric[]
}

export function presentInitialization(value: unknown, readyToOpen = false): PresentedInitialization {
  const row = record(value)
  const failure = record(row.failure)
  const capabilities = record(row.capabilities)
  const retryAllowed = bool(row.retry_allowed) || bool(capabilities.retry_project_initialization) || bool(failure.recoverable)
  const ready = readyToOpen || bool(row.ready_to_open)
  const failed = Boolean(Object.keys(failure).length)
  return {
    initializationId: text(row.initialization_id) || null,
    message: text(row.user_message, ready ? '作品已准备完成，可以打开。' : failed ? '作品初始化未完成。' : '作品正在准备中。'),
    ready,
    retryAllowed,
    busy: !ready && !failed,
    failed,
    failureMessage: text(failure.message, failed ? '初始化遇到问题，请按服务端当前能力重试。' : ''),
  }
}

export function presentBookshelf(view: BookshelfView): PresentedBook[] {
  return view.books.flatMap((raw) => {
    const storyId = text(raw.story_id)
    if (!storyId) return []
    const summary = record(raw.published_summary)
    const writing = record(summary.writing_summary || summary.writing)
    const ready = bool(raw.ready_to_open)
    return [{
      storyId,
      title: text(raw.title, text(raw.name, '未命名作品')),
      description: text(raw.description, '尚未添加作品简介。'),
      readyToOpen: ready,
      summaryStale: bool(raw.summary_stale),
      summaryLine: text(writing.label, text(writing.status, text(summary.summary_line, ready ? '可以继续创作' : '等待初始化完成'))),
      updatedAt: text(summary.updated_at, text(raw.updated_at)),
      initialization: presentInitialization(raw.initialization, ready),
    }]
  })
}

function metricRecord(summary: UnknownRecord, ...keys: string[]) {
  for (const key of keys) {
    const found = record(summary[key])
    if (Object.keys(found).length) return found
  }
  return {}
}

function metricText(row: UnknownRecord, fallback: string) {
  return text(row.label, text(row.status, text(row.value, fallback)))
}

export function presentProjectHome(storyId: string, view: BookHomeView): PresentedProjectHome {
  const story = record(view.story)
  const summary = record(view.published_summary)
  const writing = metricRecord(summary, 'writing_summary', 'writing')
  const outline = metricRecord(summary, 'outline_status', 'outline')
  const knowledge = metricRecord(summary, 'knowledge_status', 'knowledge')
  const pending = metricRecord(summary, 'pending_work', 'pending')
  const writeback = metricRecord(summary, 'recent_formal_writeback', 'recent_writeback', 'writeback')
  const reviewCount = integer(pending.review, integer(summary.pending_review))
  const approvalCount = integer(pending.approval, integer(summary.pending_approval))
  const summaryAvailable = view.published_summary !== null
  return {
    storyId,
    title: text(story.title, text(story.name, '未命名作品')),
    description: text(story.description, '尚未添加作品简介。'),
    timelines: view.timelines.flatMap((raw) => {
      const timelineId = text(raw.timeline_id)
      return timelineId ? [{ timelineId, name: text(raw.name, text(raw.title, timelineId)) }] : []
    }),
    summaryAvailable,
    summaryStale: bool(summary.stale),
    summaryUpdatedAt: text(summary.updated_at),
    metrics: [
      { key: 'writing', label: '写作进度', value: metricText(writing, summaryAvailable ? '暂无进行中的章节' : '等待摘要'), detail: text(writing.detail, text(writing.current_location, '从写作工作台继续当前章节。')), tone: 'neutral' },
      { key: 'outline', label: '大纲状态', value: metricText(outline, summaryAvailable ? '尚无状态' : '等待摘要'), detail: text(outline.detail, '正式大纲由 Outline Core 管理。'), tone: bool(outline.ready) ? 'success' : 'neutral' },
      { key: 'knowledge', label: '资料状态', value: metricText(knowledge, summaryAvailable ? '尚无状态' : '等待摘要'), detail: text(knowledge.detail, '只统计已经正式发布的 Canon / Reference。'), tone: bool(knowledge.ready) ? 'success' : 'neutral' },
      { key: 'pending', label: '等待处理', value: `${reviewCount} 项审阅 · ${approvalCount} 项批准`, detail: text(pending.detail, reviewCount || approvalCount ? '进入写作工作台处理当前候选稿。' : '当前没有等待作者处理的稿件。'), tone: reviewCount || approvalCount ? 'warning' : 'success' },
      { key: 'writeback', label: '最近正式保存', value: metricText(writeback, summaryAvailable ? '暂无记录' : '等待摘要'), detail: text(writeback.detail, text(writeback.updated_at, 'Canonical Writeback 完成后将在这里显示。')), tone: bool(writeback.verified) ? 'success' : 'neutral' },
    ],
  }
}

export function presentCreatedInitialization(value: ProjectInitializationTransportView) {
  return presentInitialization(value, value.retry_allowed === false && Object.values(value.verification).length > 0 && Object.values(value.verification).every(Boolean))
}
