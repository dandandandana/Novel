// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { describe, expect, it, vi } from 'vitest'
import AppShell from '../src/app/shell/AppShell.vue'
import { appearanceControllerKey, createAppearanceController } from '../src/app/preferences/appearance'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'
import { formalRoutes } from '../src/app/router/routes'

async function mountShell() {
  const router = createRouter({ history: createMemoryHistory(), routes: formalRoutes })
  const fetchImpl = vi.fn(async () => new Response(JSON.stringify({
    schema_version: 'novel-gui-v1.0',
    unknown_field_policy: 'ignore',
    story: { title: '雾港来信' },
    timelines: [{ timeline_id: 'main', name: '主时间线' }],
    published_summary: null,
  }), { status: 200, headers: { 'Content-Type': 'application/json' } })) as unknown as typeof fetch
  const root = createGuiCompositionRoot({ fetchImpl })
  const appearance = createAppearanceController({
    storage: { getItem: () => null, setItem: () => undefined },
    matchMedia: () => ({ matches: false }),
    documentElement: document.documentElement,
  })
  appearance.start()
  await router.push('/projects/story-a/main/write')
  await router.isReady()
  const wrapper = mount(AppShell, {
    global: {
      plugins: [router],
      provide: {
        [guiRootKey as symbol]: root,
        [appearanceControllerKey as symbol]: appearance,
      },
    },
  })
  await flushPromises()
  await nextTick()
  return { wrapper, root, appearance }
}

const accessibleNames = (wrapper: ReturnType<typeof mount>) => wrapper
  .findAll('a, button')
  .map((node) => node.attributes('aria-label') || node.text().replace(/\s+/g, ' ').trim())

describe('shared App Shell', () => {
  it('keeps the same component tree and accessible names across official presets', async () => {
    const { wrapper, appearance } = await mountShell()
    const baselineHtmlNodes = wrapper.findAll('*').length
    const baselineNames = accessibleNames(wrapper)
    for (const preset of ['editorial-studio', 'cool-structured', 'night-immersive', 'follow-system'] as const) {
      appearance.selectPreset(preset)
      await nextTick()
      expect(wrapper.findAll('*').length).toBe(baselineHtmlNodes)
      expect(accessibleNames(wrapper)).toEqual(baselineNames)
    }
  })

  it('requires local visibility and server capability for Developer navigation', async () => {
    const { wrapper, root, appearance } = await mountShell()
    expect(wrapper.get('nav[aria-label="产品主导航"]').text()).not.toContain('开发者')
    appearance.setDeveloperUiVisible(true)
    await nextTick()
    expect(wrapper.get('nav[aria-label="产品主导航"]').text()).not.toContain('开发者')
    root.authority.setDeveloperCapability(true)
    await nextTick()
    expect(wrapper.get('nav[aria-label="产品主导航"]').text()).toContain('开发者')
  })

  it('provides a skip link and labelled primary navigation', async () => {
    const { wrapper } = await mountShell()
    expect(wrapper.get('a.skip-link').attributes('href')).toBe('#main-content')
    expect(wrapper.get('nav').attributes('aria-label')).toBe('产品主导航')
    expect(wrapper.get('button[aria-label="打开外观设置"]')).toBeTruthy()
  })
})
