// @vitest-environment jsdom
import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import DeveloperDiagnosticsDrawer from '../src/features/writing/components/DeveloperDiagnosticsDrawer.vue'
import { createGuiCompositionRoot, guiRootKey } from '../src/app/compositionRoot'

describe('writing diagnostics drawer', () => {
  it('does not request diagnostics until opened and reads only the current task snapshot', async () => {
    const fetchSpy = vi.fn(async () => new Response(JSON.stringify({
      schema_version: 'novel-gui-v1.0', unknown_field_policy: 'ignore', task_id: 'task-a',
      lifecycle: { status: 'AUDIT_RUNNING' }, attempts: {}, checkpoint: null, artifacts: [],
      last_error: null, safety: {}, active_draft: null, artifact_invalidations: [],
    }), { status: 200, headers: { 'Content-Type': 'application/json' } }))
    const root = createGuiCompositionRoot({ fetchImpl: fetchSpy as unknown as typeof fetch })
    const wrapper = mount(DeveloperDiagnosticsDrawer, {
      props: { available: true, status: '正在审阅正文', storyId: 'story-a', timelineId: 'main', taskId: 'task-a' },
      global: { provide: { [guiRootKey as symbol]: root } },
    })
    expect(fetchSpy).not.toHaveBeenCalled()
    const details = wrapper.get('details')
    ;(details.element as HTMLDetailsElement).open = true
    await details.trigger('toggle')
    await flushPromises()
    expect(fetchSpy).toHaveBeenCalledTimes(1)
    expect(String((fetchSpy.mock.calls as unknown as Array<[RequestInfo | URL]>)[0][0])).toContain('/tasks/task-a/developer')
    expect(wrapper.text()).toContain('AUDIT_RUNNING')
  })
})
