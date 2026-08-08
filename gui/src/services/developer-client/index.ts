import type { DeveloperModuleView, DeveloperOverviewView, DeveloperSnapshot } from '../generated/contracts'
import type { GuiTransport, TransportOptions } from '../transport/fetchTransport'

export class DeveloperClient {
  constructor(private readonly transport: GuiTransport) {}

  getCapability(options?: TransportOptions): Promise<{ developer_capability_enabled: boolean }> {
    return this.transport.get('/api/developer/capability', options)
  }

  getTaskDiagnostics(storyId: string, timelineId: string, taskId: string, options?: TransportOptions): Promise<DeveloperSnapshot> {
    return this.transport.get(`/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/tasks/${encodeURIComponent(taskId)}/developer`, options)
  }

  getOverview(storyId: string, timelineId: string, options?: TransportOptions): Promise<DeveloperOverviewView> {
    return this.transport.get(`/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/developer`, options)
  }

  getModule(storyId: string, timelineId: string, taskId: string, moduleId: string, options?: TransportOptions): Promise<DeveloperModuleView> {
    return this.transport.get(`/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/tasks/${encodeURIComponent(taskId)}/developer/modules/${encodeURIComponent(moduleId)}`, options)
  }

  getArtifact(storyId: string, timelineId: string, taskId: string, artifactId: string, options?: TransportOptions): Promise<Record<string, unknown>> {
    return this.transport.get(`/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/tasks/${encodeURIComponent(taskId)}/developer/artifacts/${encodeURIComponent(artifactId)}`, options)
  }
}
