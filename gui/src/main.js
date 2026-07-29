import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import BookshelfView from './views/BookshelfView.vue'
import BookView from './views/BookView.vue'
import WorkspaceView from './views/WorkspaceView.vue'
import './styles/base.css'

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior: () => ({ top: 0 }),
  routes: [
    { path: '/', name: 'bookshelf', component: BookshelfView },
    { path: '/book/:storyId', name: 'book', component: BookView },
    { path: '/book/:storyId/chapter/:volume/:chapter', name: 'workspace', component: WorkspaceView },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

createApp(App).use(router).mount('#app')

