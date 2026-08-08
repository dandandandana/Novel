// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import {
  createAppearanceController,
  LEGACY_APPEARANCE_STORAGE_KEY,
  UI_PREFERENCE_STORAGE_KEY,
} from '../src/app/preferences/appearance'
import {
  appearancePresets,
  resolveAppearance,
  type AppearancePreference,
} from '../src/themes/presets'

class MemoryStorage {
  values = new Map<string, string>()
  getItem(key: string): string | null { return this.values.get(key) ?? null }
  setItem(key: string, value: string): void { this.values.set(key, value) }
}

describe('formal appearance profiles', () => {
  it('freezes the exact official preset combinations', () => {
    expect(appearancePresets.map(({ id, profiles, system }) => ({ id, profiles, system }))).toEqual([
      { id: 'editorial-studio', profiles: { frame: 'editorial-lines', palette: 'neutral-light', editor: 'white' }, system: undefined },
      { id: 'cool-structured', profiles: { frame: 'soft-cards', palette: 'cool-light', editor: 'cool-paper' }, system: undefined },
      { id: 'night-immersive', profiles: { frame: 'editorial-lines', palette: 'night-dark', editor: 'warm-paper' }, system: undefined },
      { id: 'follow-system', profiles: undefined, system: true },
    ])
  })

  it('maps Follow System deterministically without a hidden frame profile', () => {
    const preference: AppearancePreference = {
      mode: 'preset',
      preset: 'follow-system',
      custom: { frame: 'soft-cards', palette: 'neutral-light', editor: 'white' },
    }
    expect(resolveAppearance(preference, false)).toEqual({ frame: 'soft-cards', palette: 'cool-light', editor: 'cool-paper' })
    expect(resolveAppearance(preference, true)).toEqual({ frame: 'editorial-lines', palette: 'night-dark', editor: 'warm-paper' })
  })

  it('persists approved custom combinations and applies only profile datasets', () => {
    const storage = new MemoryStorage()
    const controller = createAppearanceController({
      storage,
      documentElement: document.documentElement,
      matchMedia: () => ({ matches: false }),
    })
    controller.start()
    controller.activateCustom()
    controller.setCustomProfile('frame', 'editorial-lines')
    controller.setCustomProfile('palette', 'cool-light')
    controller.setCustomProfile('editor', 'warm-paper')
    expect(controller.resolved.value).toEqual({ frame: 'editorial-lines', palette: 'cool-light', editor: 'warm-paper' })
    expect(document.documentElement.dataset).toMatchObject({
      frame: 'editorial-lines', palette: 'cool-light', editor: 'warm-paper', editorFontScale: 'default',
    })
    expect(JSON.parse(storage.getItem(UI_PREFERENCE_STORAGE_KEY) || '{}').appearance.mode).toBe('custom')
  })

  it('migrates the selected prototype preference into the shared controller', () => {
    const storage = new MemoryStorage()
    storage.setItem(LEGACY_APPEARANCE_STORAGE_KEY, JSON.stringify({
      mode: 'preset', preset: 'night-immersive',
      custom: { frame: 'editorial-lines', palette: 'neutral-light', editor: 'white' },
    }))
    const controller = createAppearanceController({ storage, matchMedia: () => ({ matches: false }) })
    controller.start()
    expect(controller.selectedLabel.value).toBe('Night Immersive')
    expect(storage.getItem(UI_PREFERENCE_STORAGE_KEY)).not.toBeNull()
  })
})
