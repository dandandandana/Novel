export type FrameProfile = 'editorial-lines' | 'soft-cards'
export type PaletteProfile = 'cool-light' | 'neutral-light' | 'night-dark'
export type EditorSurface = 'white' | 'cool-paper' | 'warm-paper'
export type AppearancePresetId = 'editorial-studio' | 'cool-structured' | 'night-immersive' | 'follow-system'
export type AppearanceMode = 'preset' | 'custom'

export interface ResolvedAppearance {
  frame: FrameProfile
  palette: PaletteProfile
  editor: EditorSurface
}

export interface AppearancePreference {
  mode: AppearanceMode
  preset: AppearancePresetId
  custom: ResolvedAppearance
}

export interface AppearancePreset {
  id: AppearancePresetId
  label: string
  description: string
  profiles?: ResolvedAppearance
  system?: true
}

export const frameProfiles = [
  { id: 'editorial-lines', label: 'Editorial Lines', description: '清晰分隔与编辑出版感。' },
  { id: 'soft-cards', label: 'Soft Cards', description: '克制圆角与柔和层级。' },
] as const

export const paletteProfiles = [
  { id: 'cool-light', label: 'Cool Light', description: '安静、专业的冷灰蓝工作台。' },
  { id: 'neutral-light', label: 'Neutral Light', description: '高辨识度的中性编辑配色。' },
  { id: 'night-dark', label: 'Night Dark', description: '低亮度的夜间应用框架。' },
] as const

export const editorSurfaces = [
  { id: 'white', label: 'White', description: '清晰的白色正文纸张。' },
  { id: 'cool-paper', label: 'Cool Paper', description: '低刺激的冷白稿纸。' },
  { id: 'warm-paper', label: 'Warm Paper', description: '适合夜间阅读的暖色稿纸。' },
] as const

export const appearancePresets: readonly AppearancePreset[] = [
  {
    id: 'editorial-studio',
    label: 'Editorial Studio',
    description: 'Editorial Lines · Neutral Light · White',
    profiles: { frame: 'editorial-lines', palette: 'neutral-light', editor: 'white' },
  },
  {
    id: 'cool-structured',
    label: 'Cool Structured Workspace',
    description: 'Soft Cards · Cool Light · Cool Paper',
    profiles: { frame: 'soft-cards', palette: 'cool-light', editor: 'cool-paper' },
  },
  {
    id: 'night-immersive',
    label: 'Night Immersive',
    description: 'Editorial Lines · Night Dark · Warm Paper',
    profiles: { frame: 'editorial-lines', palette: 'night-dark', editor: 'warm-paper' },
  },
  {
    id: 'follow-system',
    label: 'Follow System',
    description: '浅色使用 Cool Structured，深色使用 Night Immersive。',
    system: true,
  },
]

export const defaultAppearancePreference: AppearancePreference = {
  mode: 'preset',
  preset: 'follow-system',
  custom: { frame: 'editorial-lines', palette: 'neutral-light', editor: 'white' },
}

const frameIds = new Set(frameProfiles.map((item) => item.id))
const paletteIds = new Set(paletteProfiles.map((item) => item.id))
const editorIds = new Set(editorSurfaces.map((item) => item.id))
const presetIds = new Set(appearancePresets.map((item) => item.id))

export function sanitizeAppearancePreference(value: unknown): AppearancePreference {
  const source = value && typeof value === 'object' ? value as Record<string, unknown> : {}
  const custom = source.custom && typeof source.custom === 'object' ? source.custom as Record<string, unknown> : {}
  return {
    mode: source.mode === 'custom' ? 'custom' : 'preset',
    preset: presetIds.has(source.preset as AppearancePresetId)
      ? source.preset as AppearancePresetId
      : defaultAppearancePreference.preset,
    custom: {
      frame: frameIds.has(custom.frame as FrameProfile) ? custom.frame as FrameProfile : defaultAppearancePreference.custom.frame,
      palette: paletteIds.has(custom.palette as PaletteProfile) ? custom.palette as PaletteProfile : defaultAppearancePreference.custom.palette,
      editor: editorIds.has(custom.editor as EditorSurface) ? custom.editor as EditorSurface : defaultAppearancePreference.custom.editor,
    },
  }
}

export function resolveAppearance(preference: AppearancePreference, systemDark: boolean): ResolvedAppearance {
  if (preference.mode === 'custom') return { ...preference.custom }
  if (preference.preset === 'follow-system') {
    return { ...(appearancePresets.find((item) => item.id === (systemDark ? 'night-immersive' : 'cool-structured'))?.profiles as ResolvedAppearance) }
  }
  return { ...(appearancePresets.find((item) => item.id === preference.preset)?.profiles as ResolvedAppearance) }
}
