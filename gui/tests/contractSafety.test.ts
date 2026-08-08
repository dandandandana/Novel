import { describe, expect, it } from 'vitest'
import { safeImportAction, safeRuntimeAction, safeSchemaVersion, safeState } from '../src/services/contractSafety'
import type { ActionCapability, ImportActionView } from '../src/services/generated/contracts'

describe('contract safety', () => {
  it('preserves unknown state but disables mutation', () => {
    expect(safeState('FUTURE_STATE', { READY: 'Ready' })).toEqual({
      raw: 'FUTURE_STATE',
      display: '状态需要新版客户端支持',
      known: false,
      mutationsAllowed: false,
    })
  })

  it('fails closed for an unknown runtime danger', () => {
    const action = {
      schema_version: 'novel-gui-v1.0',
      unknown_field_policy: 'ignore',
      command: 'future_command',
      enabled: true,
      label: 'Future',
      description: '',
      danger: 'future',
      required_fields: [],
      reason_code: null,
    } as unknown as ActionCapability
    expect(safeRuntimeAction(action).enabled).toBe(false)
    expect(safeRuntimeAction(action).raw.danger).toBe('future')
  })

  it('fails closed for an unknown import danger', () => {
    const action = { danger_level: 'future', enabled: true } as ImportActionView
    expect(safeImportAction(action).enabled).toBe(false)
  })

  it('preserves unknown schema versions and disables mutation', () => {
    expect(safeSchemaVersion('future-v9', ['current-v1'])).toEqual({
      raw: 'future-v9',
      display: '合同版本需要新版客户端支持',
      known: false,
      mutationsAllowed: false,
    })
  })
})
