import { describe, expect, it } from 'vitest'
import { FORMAL_ROUTE_PATHS, formalRoutes } from '../src/app/router/routes'

describe('formal route skeleton', () => {
  it('contains every frozen product route exactly once', () => {
    const actual = formalRoutes.filter((route) => route.meta?.formal).map((route) => route.path)
    expect(actual).toEqual([...FORMAL_ROUTE_PATHS])
    expect(new Set(actual).size).toBe(FORMAL_ROUTE_PATHS.length)
  })

  it('uses logical IDs and no physical path fields', () => {
    expect(FORMAL_ROUTE_PATHS.join('\n')).not.toMatch(/file|database|sqlite|artifactPath/i)
  })
})
