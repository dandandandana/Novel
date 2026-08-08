const STORAGE_KEY = 'novel.gui.recent-projects.v1'
const MAX_RECENT = 8

function safeRead(storage: Pick<Storage, 'getItem'>): string[] {
  try {
    const value = JSON.parse(storage.getItem(STORAGE_KEY) || '[]')
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string' && item.length > 0).slice(0, MAX_RECENT) : []
  } catch {
    return []
  }
}

export function readRecentProjects(storage: Pick<Storage, 'getItem'> = localStorage): string[] {
  return safeRead(storage)
}

export function markProjectRecent(storyId: string, storage: Pick<Storage, 'getItem' | 'setItem'> = localStorage): string[] {
  const next = [storyId, ...safeRead(storage).filter((item) => item !== storyId)].slice(0, MAX_RECENT)
  try { storage.setItem(STORAGE_KEY, JSON.stringify(next)) } catch { /* UI preference persistence is best effort. */ }
  return next
}
