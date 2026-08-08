import type { PresentedError } from '../generated/contracts'

export class GuiApiError extends Error {
  readonly status: number
  readonly presented: PresentedError | null

  constructor(status: number, presented: PresentedError | null, fallback: string) {
    super(presented?.message || fallback)
    this.name = 'GuiApiError'
    this.status = status
    this.presented = presented
  }

  get recoverable(): boolean {
    return this.presented?.recoverable === true
  }
}

export class ContractCompatibilityError extends Error {
  readonly rawValue: unknown

  constructor(message: string, rawValue: unknown) {
    super(message)
    this.name = 'ContractCompatibilityError'
    this.rawValue = rawValue
  }
}
