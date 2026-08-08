import { inject, type App, type InjectionKey } from 'vue'
import { DeveloperClient } from '../services/developer-client'
import { KnowledgeClient } from '../services/knowledge-client'
import { OutlineClient } from '../services/outline-client'
import { ProjectClient } from '../services/project-client'
import { FetchGuiTransport, type GuiTransport } from '../services/transport/fetchTransport'
import { WritingClient } from '../services/writing-client'
import { createScopeSession, provideScopeSession, type ScopeSession } from './session/scopeSession'
import { createShellAuthority, type ShellAuthority } from './session/shellAuthority'

export interface GuiCompositionRoot {
  transport: GuiTransport
  scopeSession: ScopeSession
  authority: ShellAuthority
  project: ProjectClient
  writing: WritingClient
  outline: OutlineClient
  knowledge: KnowledgeClient
  developer: DeveloperClient
}

export const guiRootKey: InjectionKey<GuiCompositionRoot> = Symbol('novel.gui-root')

export function createGuiCompositionRoot(options: { baseUrl?: string; fetchImpl?: typeof fetch } = {}): GuiCompositionRoot {
  const transport = new FetchGuiTransport(options.baseUrl, options.fetchImpl)
  const scopeSession = createScopeSession()
  const authority = createShellAuthority()
  return {
    transport,
    scopeSession,
    authority,
    project: new ProjectClient(transport),
    writing: new WritingClient(transport),
    outline: new OutlineClient(transport),
    knowledge: new KnowledgeClient(transport),
    developer: new DeveloperClient(transport),
  }
}

export function provideGuiCompositionRoot(app: App, root: GuiCompositionRoot): void {
  app.provide(guiRootKey, root)
  provideScopeSession(app, root.scopeSession)
}

export function useGuiCompositionRoot(): GuiCompositionRoot {
  const root = inject(guiRootKey)
  if (!root) throw new Error('GuiCompositionRoot has not been provided.')
  return root
}
