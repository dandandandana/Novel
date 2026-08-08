import { computed, inject, readonly, shallowRef, type App, type InjectionKey, type Ref } from 'vue'
import {
  appearancePresets,
  defaultAppearancePreference,
  resolveAppearance,
  sanitizeAppearancePreference,
  type AppearancePreference,
  type AppearancePresetId,
  type EditorSurface,
  type FrameProfile,
  type PaletteProfile,
  type ResolvedAppearance,
} from '../../themes/presets'

export const UI_PREFERENCE_STORAGE_KEY = 'novel.gui.preferences.v1'
export const LEGACY_APPEARANCE_STORAGE_KEY = 'novel.gui.appearance.v1'
export type EditorFontScale = 'small' | 'default' | 'large'

export interface UiPreferences {
  appearance: AppearancePreference
  editorFontScale: EditorFontScale
  developerUiVisible: boolean
}

export interface AppearanceController {
  preference: Readonly<Ref<UiPreferences>>
  resolved: Readonly<Ref<ResolvedAppearance>>
  selectedLabel: Readonly<Ref<string>>
  systemDark: Readonly<Ref<boolean>>
  selectPreset(id: AppearancePresetId): void
  activateCustom(): void
  setCustomProfile(dimension: 'frame', value: FrameProfile): void
  setCustomProfile(dimension: 'palette', value: PaletteProfile): void
  setCustomProfile(dimension: 'editor', value: EditorSurface): void
  setEditorFontScale(value: EditorFontScale): void
  setDeveloperUiVisible(value: boolean): void
  start(): void
  stop(): void
}

interface StorageLike {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

interface MediaQueryLike {
  matches: boolean
  addEventListener?(type: 'change', listener: (event: { matches: boolean }) => void): void
  removeEventListener?(type: 'change', listener: (event: { matches: boolean }) => void): void
}

export interface AppearanceControllerOptions {
  storage?: StorageLike
  matchMedia?: (query: string) => MediaQueryLike
  documentElement?: HTMLElement
}

const defaultPreferences: UiPreferences = {
  appearance: defaultAppearancePreference,
  editorFontScale: 'default',
  developerUiVisible: false,
}

function sanitizePreferences(value: unknown): UiPreferences {
  const source = value && typeof value === 'object' ? value as Record<string, unknown> : {}
  return {
    appearance: sanitizeAppearancePreference(source.appearance),
    editorFontScale: source.editorFontScale === 'small' || source.editorFontScale === 'large'
      ? source.editorFontScale
      : 'default',
    developerUiVisible: source.developerUiVisible === true,
  }
}

export const appearanceControllerKey: InjectionKey<AppearanceController> = Symbol('novel.appearance-controller')

export function createAppearanceController(options: AppearanceControllerOptions = {}): AppearanceController {
  const storage = options.storage ?? (typeof window !== 'undefined' ? window.localStorage : undefined)
  const matchMedia = options.matchMedia ?? (typeof window !== 'undefined' ? window.matchMedia.bind(window) : undefined)
  const documentElement = options.documentElement ?? (typeof document !== 'undefined' ? document.documentElement : undefined)
  let initial = defaultPreferences
  try {
    const stored = storage?.getItem(UI_PREFERENCE_STORAGE_KEY)
    const legacy = stored ? null : storage?.getItem(LEGACY_APPEARANCE_STORAGE_KEY)
    initial = sanitizePreferences(stored
      ? JSON.parse(stored)
      : legacy
        ? { ...defaultPreferences, appearance: JSON.parse(legacy) }
        : defaultPreferences)
  } catch {
    initial = sanitizePreferences(defaultPreferences)
  }
  const preference = shallowRef<UiPreferences>(initial)
  const systemDark = shallowRef(false)
  const resolved = computed(() => resolveAppearance(preference.value.appearance, systemDark.value))
  const selectedLabel = computed(() => preference.value.appearance.mode === 'custom'
    ? 'Custom'
    : appearancePresets.find((item) => item.id === preference.value.appearance.preset)?.label ?? 'Follow System')
  let media: MediaQueryLike | undefined

  const apply = () => {
    const profile = resolved.value
    if (documentElement) {
      documentElement.dataset.frame = profile.frame
      documentElement.dataset.palette = profile.palette
      documentElement.dataset.editor = profile.editor
      documentElement.dataset.editorFontScale = preference.value.editorFontScale
      documentElement.style.colorScheme = profile.palette === 'night-dark' ? 'dark' : 'light'
    }
    try { storage?.setItem(UI_PREFERENCE_STORAGE_KEY, JSON.stringify(preference.value)) } catch { /* best effort UI preference */ }
  }
  const commit = (next: UiPreferences) => {
    preference.value = sanitizePreferences(next)
    apply()
  }
  const onSystemChange = (event: { matches: boolean }) => {
    systemDark.value = event.matches
    apply()
  }

  return {
    preference: readonly(preference),
    resolved,
    selectedLabel,
    systemDark: readonly(systemDark),
    selectPreset(id) {
      commit({ ...preference.value, appearance: { ...preference.value.appearance, mode: 'preset', preset: id } })
    },
    activateCustom() {
      commit({ ...preference.value, appearance: { mode: 'custom', preset: preference.value.appearance.preset, custom: { ...resolved.value } } })
    },
    setCustomProfile(dimension, value) {
      commit({
        ...preference.value,
        appearance: {
          mode: 'custom',
          preset: preference.value.appearance.preset,
          custom: { ...preference.value.appearance.custom, [dimension]: value },
        },
      })
    },
    setEditorFontScale(value) {
      commit({ ...preference.value, editorFontScale: value })
    },
    setDeveloperUiVisible(value) {
      commit({ ...preference.value, developerUiVisible: value })
    },
    start() {
      media = matchMedia?.('(prefers-color-scheme: dark)')
      systemDark.value = media?.matches ?? false
      media?.addEventListener?.('change', onSystemChange)
      apply()
    },
    stop() {
      media?.removeEventListener?.('change', onSystemChange)
    },
  }
}

export function provideAppearanceController(app: App, controller: AppearanceController): void {
  app.provide(appearanceControllerKey, controller)
}

export function useAppearanceController(): AppearanceController {
  const controller = inject(appearanceControllerKey)
  if (!controller) throw new Error('AppearanceController has not been provided.')
  return controller
}
