import { createRouter, createWebHistory } from 'vue-router'
import { formalRoutes } from './routes'

export const router = createRouter({
  history: createWebHistory(),
  scrollBehavior: () => ({ top: 0 }),
  routes: [
    ...formalRoutes,
    { path: '/:pathMatch(.*)*', redirect: '/books' },
  ],
})

router.afterEach((to) => {
  const title = String(to.meta.title || to.meta.screenTitle || '')
  document.title = title ? `${title} · Novel Workspace` : 'Novel Workspace'
})
