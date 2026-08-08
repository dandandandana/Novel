import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { FORMAL_ROUTE_PATHS } from '../src/app/router/routes'

const css = (name: string) => readFileSync(fileURLToPath(new URL(`../src/styles/${name}`, import.meta.url)), 'utf8')

describe('theme boundary', () => {
  it('keeps profile layers free of layout, navigation, and behavior declarations', () => {
    const profileCss = [css('frame-profiles.css'), css('palette-profiles.css'), css('editor-surfaces.css')].join('\n')
    expect(profileCss).not.toMatch(/^\s*(display|position|width|height|padding|margin|grid|flex|font-size|line-height|visibility|pointer-events)\s*:/m)
    expect(profileCss).not.toMatch(/route|command|capabilit|runtime|action/i)
  })

  it('does not encode appearance into route identity', () => {
    expect(FORMAL_ROUTE_PATHS.join('\n')).not.toMatch(/theme|palette|editorial|night|cards/i)
  })
})
