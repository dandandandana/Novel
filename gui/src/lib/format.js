const MOJIBAKE_HINT = /[浜鍏褰诲簳棰犺钘]/

export function displayTitle(book) {
  const published = book?.published_summary?.title
  if (published) return published
  if (!book?.title || MOJIBAKE_HINT.test(book.title)) return book?.story_id || '未命名作品'
  return book.title
}

export function chapterLabel(volume, chapter) {
  return `第 ${volume} 卷 · 第 ${chapter} 章`
}

export function statusTone(status) {
  if (['failed', 'unknown'].includes(status)) return 'danger'
  if (['reviewing', 'awaiting_approval'].includes(status)) return 'attention'
  if (['generating', 'revising', 'saving', 'preparing'].includes(status)) return 'live'
  return 'quiet'
}

