<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { Check, MonitorCog, SlidersHorizontal, X } from 'lucide-vue-next'
import { useGuiCompositionRoot } from '../compositionRoot'
import { useAppearanceController } from '../preferences/appearance'
import type {
  ProposalProviderActionResult,
  ProposalProviderStatus,
} from '../../services/outline-client'
import type { ProposalProviderConfigRequest } from '../../services/generated/contracts'
import {
  appearancePresets,
  editorSurfaces,
  frameProfiles,
  paletteProfiles,
  type EditorSurface,
  type FrameProfile,
  type PaletteProfile,
} from '../../themes/presets'

const emit = defineEmits<{ close: [] }>()
const appearance = useAppearanceController()
const root = useGuiCompositionRoot()
const closeButton = ref<HTMLButtonElement | null>(null)
const providerStatus = ref<ProposalProviderStatus | null>(null)
const providerStatusLoading = ref(false)
const providerStatusError = ref('')
const providerApiKey = ref('')
const providerBaseUrl = ref('')
const providerModel = ref('')
const providerTimeout = ref(60)
const providerActionLoading = ref(false)
const providerActionError = ref('')
const providerActionMessage = ref('')

const close = () => emit('close')
const onKeydown = (event: KeyboardEvent) => {
  if (event.key === 'Escape') close()
}
const selectFrame = (event: Event) => appearance.setCustomProfile('frame', (event.target as HTMLSelectElement).value as FrameProfile)
const selectPalette = (event: Event) => appearance.setCustomProfile('palette', (event.target as HTMLSelectElement).value as PaletteProfile)
const selectEditor = (event: Event) => appearance.setCustomProfile('editor', (event.target as HTMLSelectElement).value as EditorSurface)
const providerRequest = (): ProposalProviderConfigRequest => ({
  api_key: providerApiKey.value.trim(),
  model: providerModel.value.trim(),
  timeout_seconds: providerTimeout.value,
  base_url: providerBaseUrl.value.trim(),
})
const providerRequestIsValid = (request: ProposalProviderConfigRequest) => Boolean(
  request.api_key && request.model && request.base_url &&
  Number.isFinite(Number(request.timeout_seconds)) && Number(request.timeout_seconds) > 0,
)
const providerSuccessMessage = (result: ProposalProviderActionResult, base: string): string => {
  const endpoint = result.status?.base_url || ''
  const model = result.status?.model || (result.status?.models ? Object.values(result.status.models)[0] : '') || ''
  const diagnostics = result.diagnostics as { duration_ms?: unknown } | undefined
  const latency = diagnostics && typeof diagnostics.duration_ms === 'number'
    ? ` · ${Math.round(diagnostics.duration_ms)}ms`
    : ''
  return endpoint ? `${base}（${endpoint} · ${model}${latency}）` : base
}
const applyProviderStatusToForm = (status: ProposalProviderStatus) => {
  if (!providerBaseUrl.value) providerBaseUrl.value = status.base_url || ''
  if (!providerModel.value) providerModel.value = status.model || status.models.balanced || Object.values(status.models)[0] || ''
  if (providerTimeout.value === 60 && status.timeout_seconds != null) providerTimeout.value = status.timeout_seconds
}
const loadProviderStatus = async () => {
  providerStatusLoading.value = true
  providerStatusError.value = ''
  try {
    providerStatus.value = await root.outline.getProviderStatus()
    applyProviderStatusToForm(providerStatus.value)
  } catch {
    providerStatusError.value = 'Unable to read provider status.'
  } finally {
    providerStatusLoading.value = false
  }
}
const handleProviderResult = (result: ProposalProviderActionResult, successMessage: string) => {
  if (result.ok) {
    providerActionError.value = ''
    providerActionMessage.value = providerSuccessMessage(result, successMessage)
    return true
  }
  providerActionMessage.value = ''
  providerActionError.value = result.message || 'Proposal provider connection failed.'
  return false
}
const testProvider = async () => {
  const request = providerRequest()
  providerActionError.value = ''
  providerActionMessage.value = ''
  if (!providerRequestIsValid(request)) {
    providerActionError.value = 'Enter an API key, base URL, model ID, and a positive timeout.'
    return
  }
  providerActionLoading.value = true
  try {
    const result = await root.outline.testProviderConnection(request)
    handleProviderResult(result, '连接测试成功')
  } catch (caught) {
    providerActionError.value = caught instanceof Error ? caught.message : 'Proposal provider connection failed.'
  } finally {
    providerActionLoading.value = false
  }
}
const configureProvider = async () => {
  const request = providerRequest()
  providerActionError.value = ''
  providerActionMessage.value = ''
  if (!providerRequestIsValid(request)) {
    providerActionError.value = 'Enter an API key, base URL, model ID, and a positive timeout.'
    return
  }
  providerActionLoading.value = true
  try {
    const result = await root.outline.configureProvider(request)
    if (handleProviderResult(result, '已应用到当前会话（重启恢复环境默认）')) {
      if (result.status) providerStatus.value = result.status
      else await loadProviderStatus()
      // Never retain the secret after a successful session bind.
      providerApiKey.value = ''
    }
  } catch (caught) {
    providerActionError.value = caught instanceof Error ? caught.message : 'Unable to configure Proposal provider.'
  } finally {
    providerActionLoading.value = false
  }
}

onMounted(async () => {
  document.addEventListener('keydown', onKeydown)
  await nextTick()
  closeButton.value?.focus()
  void loadProviderStatus()
})
onBeforeUnmount(() => document.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <div class="appearance-scrim" @mousedown.self="close">
      <aside class="appearance-panel" role="dialog" aria-modal="true" aria-labelledby="appearance-title">
        <header class="appearance-panel__header">
          <div>
            <p class="shell-kicker"><SlidersHorizontal :size="14" />界面偏好</p>
            <h2 id="appearance-title">外观与阅读</h2>
          </div>
          <button ref="closeButton" class="shell-icon-button" type="button" aria-label="关闭外观设置" @click="close">
            <X :size="18" aria-hidden="true" />
          </button>
        </header>

        <div class="appearance-panel__content">
          <fieldset class="preference-group">
            <legend>官方预设</legend>
            <p>预设只改变颜色、边框、圆角、阴影与稿纸处理。</p>
            <div class="preset-list" role="radiogroup" aria-label="外观预设">
              <button
                v-for="preset in appearancePresets"
                :key="preset.id"
                type="button"
                role="radio"
                :aria-checked="appearance.preference.value.appearance.mode === 'preset' && appearance.preference.value.appearance.preset === preset.id"
                class="preset-option"
                @click="appearance.selectPreset(preset.id)"
              >
                <span class="preset-option__mark"><Check :size="14" aria-hidden="true" /></span>
                <span><strong>{{ preset.label }}</strong><small>{{ preset.description }}</small></span>
              </button>
            </div>
          </fieldset>

          <fieldset class="preference-group">
            <legend>Custom 组合</legend>
            <p>只允许组合经过批准的三个正交维度。</p>
            <button class="text-action" type="button" @click="appearance.activateCustom">
              <MonitorCog :size="15" aria-hidden="true" />启用 Custom
            </button>
            <div class="profile-grid">
              <label>
                <span>Frame Profile</span>
                <select :value="appearance.preference.value.appearance.custom.frame" @change="selectFrame">
                  <option v-for="profile in frameProfiles" :key="profile.id" :value="profile.id">{{ profile.label }}</option>
                </select>
              </label>
              <label>
                <span>Palette Profile</span>
                <select :value="appearance.preference.value.appearance.custom.palette" @change="selectPalette">
                  <option v-for="profile in paletteProfiles" :key="profile.id" :value="profile.id">{{ profile.label }}</option>
                </select>
              </label>
              <label>
                <span>Editor Surface</span>
                <select :value="appearance.preference.value.appearance.custom.editor" @change="selectEditor">
                  <option v-for="profile in editorSurfaces" :key="profile.id" :value="profile.id">{{ profile.label }}</option>
                </select>
              </label>
            </div>
          </fieldset>

          <fieldset class="preference-group">
            <legend>正文字号</legend>
            <div class="segmented-control" aria-label="正文字号">
              <button
                v-for="option in [{ id: 'small', label: '较小' }, { id: 'default', label: '标准' }, { id: 'large', label: '较大' }]"
                :key="option.id"
                type="button"
                :aria-pressed="appearance.preference.value.editorFontScale === option.id"
                @click="appearance.setEditorFontScale(option.id as 'small' | 'default' | 'large')"
              >{{ option.label }}</button>
            </div>
          </fieldset>

          <fieldset class="preference-group">
            <legend>开发者入口</legend>
            <label class="switch-row">
              <span><strong>显示开发者入口</strong><small>这是本地可见性偏好，不会授予诊断权限。</small></span>
              <input
                type="checkbox"
                :checked="appearance.preference.value.developerUiVisible"
                @change="appearance.setDeveloperUiVisible(($event.target as HTMLInputElement).checked)"
              />
            </label>
            <p class="capability-note" :data-enabled="root.authority.developerCapabilityEnabled.value">
              服务端诊断能力：{{ root.authority.developerCapabilityEnabled.value ? '已开放' : '未开放' }}
            </p>
          </fieldset>
          <fieldset class="preference-group" aria-labelledby="proposal-provider-title">
            <legend id="proposal-provider-title">Proposal provider</legend>
            <p>Session-only settings for semantic proposal analysis. Any OpenAI-compatible chat/completions endpoint works (DeepSeek default).</p>
            <p v-if="providerStatusLoading" role="status">Reading provider status…</p>
            <p v-else-if="providerStatusError" role="alert">{{ providerStatusError }}</p>
            <dl v-else-if="providerStatus" class="capability-note">
              <div><dt>Provider</dt><dd>{{ providerStatus.provider }}</dd></div>
              <div><dt>Status</dt><dd>{{ providerStatus.configured ? 'Configured' : 'Unavailable' }}</dd></div>
              <div v-if="providerStatus.reason_code"><dt>Reason</dt><dd>{{ providerStatus.reason_code }}</dd></div>
              <div><dt>Endpoint</dt><dd>{{ providerStatus.base_url }}</dd></div>
              <div><dt>Model</dt><dd>{{ providerStatus.model || providerStatus.models.balanced || Object.values(providerStatus.models)[0] }}</dd></div>
              <div><dt>Timeout</dt><dd>{{ providerStatus.timeout_seconds == null ? 'Unavailable' : `${providerStatus.timeout_seconds}s` }}</dd></div>
            </dl>
            <div class="profile-grid">
              <label>
                <span>DeepSeek API key</span>
                <input v-model="providerApiKey" type="password" autocomplete="off" spellcheck="false" placeholder="Enter key for this session" />
              </label>
              <label>
                <span>Base URL</span>
                <input v-model="providerBaseUrl" type="text" autocomplete="off" spellcheck="false" :placeholder="providerStatus?.base_url || 'https://api.deepseek.com'" />
              </label>
              <label>
                <span>Model ID</span>
                <input v-model="providerModel" type="text" autocomplete="off" spellcheck="false" :placeholder="providerStatus?.model || providerStatus?.models.balanced || 'DeepSeek model ID'" />
              </label>
              <label>
                <span>Timeout (seconds)</span>
                <input v-model.number="providerTimeout" type="number" min="1" max="3600" step="1" />
              </label>
            </div>
            <div class="provider-actions">
              <button class="text-action" type="button" :disabled="providerActionLoading" @click="testProvider">测试连接</button>
              <button class="text-action" type="button" :disabled="providerActionLoading" @click="configureProvider">应用到当前会话</button>
            </div>
            <p v-if="providerActionError" role="alert">{{ providerActionError }}</p>
            <p v-else-if="providerActionMessage" role="status">{{ providerActionMessage }}</p>
            <p>API key is never shown in status, stored in browser preferences, or retained after a successful session bind. Environment variables remain the restart defaults.</p>
            <button class="text-action" type="button" :disabled="providerStatusLoading || providerActionLoading" @click="loadProviderStatus">Refresh provider status</button>
          </fieldset>
        </div>
      </aside>
    </div>
  </Teleport>
</template>
