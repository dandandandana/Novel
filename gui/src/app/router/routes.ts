import type { RouteRecordRaw } from 'vue-router'
import RouteBoundaryView from './RouteBoundaryView.vue'
import BookshelfView from '../../features/bookshelf/BookshelfView.vue'
import ProjectHomeView from '../../features/project/ProjectHomeView.vue'
import WritingWorkspaceView from '../../features/writing/WritingWorkspaceView.vue'
import KnowledgeLibraryView from '../../features/knowledge-library/KnowledgeLibraryView.vue'
import KnowledgeImportView from '../../features/knowledge-import/KnowledgeImportView.vue'
import AddMaterialView from '../../features/outline/AddMaterialView.vue'
import OutlineImportView from '../../features/outline/OutlineImportView.vue'

export const FORMAL_ROUTE_PATHS = [
  '/books',
  '/projects/:storyId',
  '/projects/:storyId/:timelineId/write',
  '/projects/:storyId/:timelineId/library',
  '/projects/:storyId/:timelineId/import',
  '/projects/:storyId/:timelineId/import/knowledge/:importId',
  '/projects/:storyId/:timelineId/import/outline/:importId',
  '/projects/:storyId/:timelineId/developer',
] as const

const formal = (path: string, name: string, screenTitle: string): RouteRecordRaw => ({
  path,
  name,
  component: name === 'developer' ? () => import('../../features/developer/DeveloperModeView.vue') : RouteBoundaryView,
  meta: { formal: true, screenTitle },
})

export const formalRoutes: RouteRecordRaw[] = [
  { path: '/', redirect: '/books' },
  { path: '/books', name: 'books', component: BookshelfView, meta: { formal: true, screenTitle: '书架' } },
  { path: '/projects/:storyId', name: 'project-home', component: ProjectHomeView, meta: { formal: true, screenTitle: '作品主页' } },
  { path: '/projects/:storyId/:timelineId/write', name: 'write', component: WritingWorkspaceView, meta: { formal: true, screenTitle: '普通作者界面' } },
  { path: '/projects/:storyId/:timelineId/library', name: 'library', component: KnowledgeLibraryView, meta: { formal: true, screenTitle: '资料库' } },
  { path: '/projects/:storyId/:timelineId/import', name: 'import', component: AddMaterialView, meta: { formal: true, screenTitle: '添加资料' } },
  { path: '/projects/:storyId/:timelineId/import/knowledge/:importId', name: 'knowledge-import', component: KnowledgeImportView, meta: { formal: true, screenTitle: 'Knowledge Proposal' } },
  { path: '/projects/:storyId/:timelineId/import/outline/:importId', name: 'outline-import', component: OutlineImportView, meta: { formal: true, screenTitle: 'Outline Proposal' } },
  formal('/projects/:storyId/:timelineId/developer', 'developer', '开发者界面'),
]
