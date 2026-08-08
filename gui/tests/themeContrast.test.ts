import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const load = (name: string) => readFileSync(fileURLToPath(new URL(`../src/styles/${name}`, import.meta.url)), 'utf8')

function block(source: string, selector: string) {
  const match = source.match(new RegExp(`${selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*\\{([^}]+)\\}`))
  if (!match) throw new Error(`Missing theme selector: ${selector}`)
  return match[1]
}

function variable(source: string, name: string) {
  const match = source.match(new RegExp(`--${name}:\\s*(#[0-9a-f]{6})`, 'i'))
  if (!match) throw new Error(`Missing color variable: ${name}`)
  return match[1]
}

function luminance(hex: string) {
  const channels = hex.slice(1).match(/../g)!.map((value) => Number.parseInt(value, 16) / 255)
    .map((value) => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
}

function contrast(foreground: string, background: string) {
  const values = [luminance(foreground), luminance(background)].sort((a, b) => b - a)
  return (values[0] + 0.05) / (values[1] + 0.05)
}

describe('theme contrast', () => {
  it('keeps all palette text tokens at WCAG AA contrast on their panel surface', () => {
    const source = load('palette-profiles.css')
    for (const profile of ['cool-light', 'neutral-light', 'night-dark']) {
      const profileBlock = block(source, `html[data-palette="${profile}"]`)
      const background = variable(profileBlock, 'color-panel-background')
      for (const token of ['color-text-primary', 'color-text-secondary', 'color-text-faint']) {
        expect(contrast(variable(profileBlock, token), background), `${profile} ${token}`).toBeGreaterThanOrEqual(4.5)
      }
      expect(contrast(variable(profileBlock, 'color-on-accent'), variable(profileBlock, 'color-accent')), `${profile} accent`).toBeGreaterThanOrEqual(4.5)
    }
  })

  it('keeps editor text tokens at WCAG AA contrast on paper', () => {
    const source = load('editor-surfaces.css')
    for (const surface of ['white', 'cool-paper', 'warm-paper']) {
      const surfaceBlock = block(source, `html[data-editor="${surface}"]`)
      const background = variable(surfaceBlock, 'editor-background')
      for (const token of ['editor-text', 'editor-muted']) {
        expect(contrast(variable(surfaceBlock, token), background), `${surface} ${token}`).toBeGreaterThanOrEqual(4.5)
      }
    }
  })
})
