import type {
  BookHomeView,
  BookshelfView,
  CreateProjectRequest,
  ProjectInitializationTransportView,
} from '../generated/contracts'
import type { GuiTransport, TransportOptions } from '../transport/fetchTransport'

export class ProjectClient {
  constructor(private readonly transport: GuiTransport) {}

  listBooks(options?: TransportOptions): Promise<BookshelfView> {
    return this.transport.get('/api/books', options)
  }

  getProjectHome(storyId: string, options?: TransportOptions): Promise<BookHomeView> {
    return this.transport.get(`/api/books/${encodeURIComponent(storyId)}/home`, options)
  }

  createProject(request: CreateProjectRequest, options?: TransportOptions): Promise<ProjectInitializationTransportView> {
    return this.transport.post('/api/projects', request, options)
  }

  getInitialization(initializationId: string, options?: TransportOptions): Promise<ProjectInitializationTransportView> {
    return this.transport.get(`/api/project-initializations/${encodeURIComponent(initializationId)}`, options)
  }

  retryInitialization(initializationId: string, options?: TransportOptions): Promise<ProjectInitializationTransportView> {
    return this.transport.post(`/api/project-initializations/${encodeURIComponent(initializationId)}/retry`, {}, options)
  }
}
