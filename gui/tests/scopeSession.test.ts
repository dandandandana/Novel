import { describe, expect, it } from 'vitest'
import { createScopeSession } from '../src/app/session/scopeSession'

describe('scope session', () => {
  it('requires an explicit story and timeline binding', () => {
    const session = createScopeSession()
    expect(() => session.requireCurrent()).toThrow(/story and timeline/)
    session.bind({ storyId: 'story-a', timelineId: 'main' })
    expect(session.requireCurrent()).toEqual({ storyId: 'story-a', timelineId: 'main' })
    session.clear()
    expect(session.current.value).toBeNull()
  })
})
