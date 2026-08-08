import { createApp } from 'vue'
import App from './App.vue'
import { createGuiCompositionRoot, provideGuiCompositionRoot } from './app/compositionRoot'
import { createAppearanceController, provideAppearanceController } from './app/preferences/appearance'
import { router } from './app/router'
import './styles/tokens.css'
import './styles/frame-profiles.css'
import './styles/palette-profiles.css'
import './styles/editor-surfaces.css'
import './styles/shell.css'
import './styles/writing-workspace.css'
import './styles/entry-pages.css'
import './styles/knowledge-library.css'
import './styles/outline-interface.css'
import './styles/knowledge-import.css'
import './styles/developer-mode.css'

const app = createApp(App)
const appearance = createAppearanceController()
appearance.start()
provideGuiCompositionRoot(app, createGuiCompositionRoot())
provideAppearanceController(app, appearance)
app.use(router).mount('#app')
