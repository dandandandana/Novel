import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const source = (name: string) => readFileSync(fileURLToPath(new URL(`../src/features/writing/${name}`, import.meta.url)), 'utf8')

describe('formal Writing authority boundary', () => {
  it('keeps command payload construction in the typed lifecycle service', () => {
    const presentationSource = [
      source('WritingWorkspaceView.vue'),
      source('model/writingWorkspacePresenter.ts'),
      source('components/WritingContentWorkspace.vue'),
      source('components/WritingContextPanel.vue'),
    ].join('\n')
    expect(presentationSource).not.toMatch(/\.approveDraft\(|\.authorizeRevision\(|\.retryTask\(/)

    const commandSource = source('services/writingLifecycleCommands.ts')
    expect(commandSource).toContain('AuthorizeRevisionRequest')
    expect(commandSource).toContain('ApproveDraftRequest')
    expect(commandSource).toContain('RetryTaskRequest')
    expect(commandSource).not.toMatch(/approve_latest|audit_artifact_id|supporting_artifact_ids|release_evidence_id/)
  })

  it('does not duplicate raw Runtime state enums in the feature tree', () => {
    const featureSource = [
      source('WritingWorkspaceView.vue'),
      source('model/writingWorkspacePresenter.ts'),
      source('services/writingLifecycleCommands.ts'),
    ].join('\n')
    expect(featureSource).not.toMatch(/AWAITING_USER_APPROVAL|AUDIT_RUNNING|WRITEBACK_COMMITTING|STOP_BEFORE_REVISION/)
  })
})
