import { describe, expect, it } from 'vitest'
import { markProjectRecent, readRecentProjects } from '../src/features/bookshelf/services/recentProjects'

describe('recent project UI preference', () => {
  it('persists recent logical story IDs without storing paths or server state', () => {
    const values = new Map<string, string>()
    const storage = { getItem: (key: string) => values.get(key) || null, setItem: (key: string, value: string) => values.set(key, value) }
    markProjectRecent('story-a', storage)
    markProjectRecent('story-b', storage)
    markProjectRecent('story-a', storage)
    expect(readRecentProjects(storage)).toEqual(['story-a', 'story-b'])
    expect([...values.values()].join('')).not.toMatch(/sqlite|database|[A-Z]:\\/i)
  })
})
