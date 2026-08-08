import { inject, readonly, shallowRef, type App, type InjectionKey, type Ref } from 'vue'

export interface LogicalScope {
  storyId: string
  timelineId: string
}

export interface ScopeSession {
  readonly current: Readonly<Ref<LogicalScope | null>>
  bind(scope: LogicalScope): void
  clear(): void
  requireCurrent(): LogicalScope
}

export const scopeSessionKey: InjectionKey<ScopeSession> = Symbol('novel.scope-session')

export function createScopeSession(): ScopeSession {
  const current = shallowRef<LogicalScope | null>(null)
  return {
    current: readonly(current),
    bind(scope) {
      current.value = { ...scope }
    },
    clear() {
      current.value = null
    },
    requireCurrent() {
      if (!current.value) throw new Error('A story and timeline scope must be selected.')
      return { ...current.value }
    },
  }
}

export function provideScopeSession(app: App, session: ScopeSession): void {
  app.provide(scopeSessionKey, session)
}

export function useScopeSession(): ScopeSession {
  const session = inject(scopeSessionKey)
  if (!session) throw new Error('ScopeSession has not been provided.')
  return session
}
