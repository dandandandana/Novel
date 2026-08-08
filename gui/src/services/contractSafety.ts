import type { ActionCapability, ImportActionView } from './generated/contracts'

const knownDanger = new Set(['none', 'confirm', 'dangerous'])
const knownImportDanger = new Set(['normal', 'danger'])

export interface SafeAction<T> {
  raw: T
  enabled: boolean
  compatibilityWarning: string | null
}

export function safeRuntimeAction(action: ActionCapability): SafeAction<ActionCapability> {
  const compatible = knownDanger.has(action.danger)
  return {
    raw: action,
    enabled: compatible && action.enabled,
    compatibilityWarning: compatible ? null : `Unsupported action danger: ${action.danger}`,
  }
}

export function safeImportAction(action: ImportActionView): SafeAction<ImportActionView> {
  const compatible = knownImportDanger.has(action.danger_level)
  return {
    raw: action,
    enabled: compatible && action.enabled,
    compatibilityWarning: compatible ? null : `Unsupported import action danger: ${action.danger_level}`,
  }
}

export interface SafeState {
  raw: string
  display: string
  known: boolean
  mutationsAllowed: boolean
}

export function safeState(raw: string, labels: Readonly<Record<string, string>>): SafeState {
  if (Object.prototype.hasOwnProperty.call(labels, raw)) {
    return { raw, display: labels[raw], known: true, mutationsAllowed: true }
  }
  return { raw, display: '状态需要新版客户端支持', known: false, mutationsAllowed: false }
}

export function safeSchemaVersion(raw: string, supported: readonly string[]): SafeState {
  const known = supported.includes(raw)
  return {
    raw,
    display: known ? raw : '合同版本需要新版客户端支持',
    known,
    mutationsAllowed: known,
  }
}
