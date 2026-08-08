<script setup lang="ts">
import {
  CheckCircle2, CircleOff, FileCheck2, Gauge, LoaderCircle, RefreshCw,
  RotateCcw, Save, ShieldCheck,
} from 'lucide-vue-next'
import { computed } from 'vue'
import type { ReadOnlyWritingWorkspaceModel } from '../model/writingWorkspacePresenter'
import type { WritingLifecycleController } from '../services/writingLifecycleCommands'

const props = defineProps<{
  model: ReadOnlyWritingWorkspaceModel
  lifecycle: WritingLifecycleController
  starting: boolean
  startError: string
}>()
const emit = defineEmits<{ startChapter: [] }>()
const startAction = computed(() => props.model.startAction)
const outlineBindingStale = computed(() => props.model.lifecycle.reasonCode === 'OUTLINE_BINDING_STALE')
const startEnabled = computed(() => Boolean(
  startAction.value?.enabledByServer
  && startAction.value.compatible
  && !props.model.activeTaskId
  && props.model.outlineSnapshotToken
  && !props.starting,
))
const startReason = computed(() => props.startError || startAction.value?.reasonCode || startAction.value?.description || '当前 Formal Outline 不允许启动正文生成。')
const runtimeActions = computed(() => props.model.actions.filter((action) => action.command !== 'start_chapter'))
</script>

<template>
  <aside class="writing-context-panel" aria-label="上下文与操作">
    <header class="workspace-panel-header">
      <span class="workspace-panel-kicker"><Gauge :size="14" aria-hidden="true" />Current Gate</span>
      <strong>{{ model.displayStatus }}</strong>
    </header>

    <section class="context-section lifecycle-status" :data-busy="model.lifecycle.busy || lifecycle.busy.value" :data-failed="model.lifecycle.failed" aria-labelledby="lifecycle-status-title">
      <component :is="model.lifecycle.busy || lifecycle.busy.value ? LoaderCircle : model.lifecycle.failed ? RotateCcw : ShieldCheck" :size="17" aria-hidden="true" />
      <div><h2 id="lifecycle-status-title">{{ lifecycle.busy.value ? lifecycle.progressLabel.value : model.lifecycle.label }}</h2><p>{{ lifecycle.state.error || (lifecycle.busy.value ? lifecycle.progressDescription.value : model.lifecycle.description) }}</p></div>
    </section>

    <section class="context-section" aria-labelledby="draft-context-title">
      <h2 id="draft-context-title">当前候选稿</h2>
      <dl class="context-facts">
        <div><dt>稿件来源</dt><dd>{{ model.prose.producerLabel }}</dd></div>
        <div><dt>正式正文</dt><dd>{{ model.canonicalStatus === 'committed' ? '已有正式版本' : '尚未正式保存' }}</dd></div>
        <div><dt>当前任务</dt><dd>{{ model.selectedTaskId ? '已绑定' : '无活动任务' }}</dd></div>
      </dl>
    </section>

    <section class="context-section approval-readiness" :data-ready="model.approval.ready" aria-labelledby="approval-title">
      <component :is="model.approval.ready || model.approval.alreadyApproved ? CheckCircle2 : CircleOff" :size="19" aria-hidden="true" />
      <div><h2 id="approval-title">{{ model.approval.label }}</h2><p>{{ model.approval.description }}</p></div>
    </section>

    <section v-if="lifecycle.canApprove.value" class="context-section primary-runtime-action" aria-labelledby="exact-approval-title">
      <Save :size="18" aria-hidden="true" />
      <div><h2 id="exact-approval-title">精确批准当前展示稿</h2><p>界面不会发送 Audit 拓扑；Runtime 使用已有 approval_request 验证目标。</p></div>
      <button type="button" :disabled="lifecycle.busy.value" @click="lifecycle.requestApproval">批准并正式保存</button>
    </section>

    <section v-if="startAction" class="context-section primary-runtime-action" aria-labelledby="start-chapter-title">
      <Save :size="18" aria-hidden="true" />
      <div><h2 id="start-chapter-title">{{ startAction.label }}</h2><p>{{ startReason }}</p></div>
      <button type="button" :disabled="!startEnabled" @click="emit('startChapter')">
        {{ props.starting ? '正在启动正文生成…' : startAction.label }}
      </button>
    </section>

    <section v-if="model.lifecycle.failed || lifecycle.state.status === 'error' || lifecycle.state.status === 'stale'" class="context-section recovery-actions" aria-labelledby="recovery-actions-title">
      <h2 id="recovery-actions-title">恢复与重新检查</h2>
      <p v-if="outlineBindingStale" data-recovery-reason="OUTLINE_BINDING_STALE">{{ model.lifecycle.recovery?.message }}</p>
      <p v-if="outlineBindingStale">{{ model.lifecycle.recovery?.instruction }}</p>
      <p v-else>{{ lifecycle.state.error || 'Runtime 保留了已提交 Artifact；请使用服务端当前允许的恢复操作。' }}</p>
      <div>
        <button v-if="lifecycle.canRetry.value && !outlineBindingStale" type="button" :disabled="lifecycle.busy.value" @click="lifecycle.retryTechnicalFailure"><RefreshCw :size="14" aria-hidden="true" />重试失败阶段</button>
        <button type="button" :disabled="lifecycle.busy.value" @click="lifecycle.reconcile"><RotateCcw :size="14" aria-hidden="true" />重新检查状态</button>
      </div>
    </section>

    <section class="context-section" aria-labelledby="available-actions-title">
      <h2 id="available-actions-title">Runtime 可用操作</h2>
      <p class="section-helper">按钮只在服务端 capability 与生成合同同时兼容时启用。</p>
      <ul v-if="runtimeActions.length" class="capability-list">
        <li v-for="action in runtimeActions" :key="action.command" :data-compatible="action.compatible">
          <span><ShieldCheck :size="14" aria-hidden="true" />{{ action.statusLabel }}</span>
          <strong>{{ action.label }}</strong><p>{{ action.description }}</p>
        </li>
      </ul>
      <div v-else class="context-empty">当前没有 Runtime 提供的操作。</div>
    </section>

    <section class="context-section production-effect" aria-labelledby="production-effect-title">
      <FileCheck2 :size="16" aria-hidden="true" />
      <div><h2 id="production-effect-title">正式资料状态</h2><p>{{ model.writeback.verificationMessage || model.productionEffectMessage }}</p></div>
    </section>
  </aside>
</template>
