import { describe, expect, it } from 'vitest'

describe('Phase 6 project boundary', () => {
  it('keeps project mutations in the typed project client and out of presentation components', async () => {
    const bookshelf = await import('../src/features/bookshelf/BookshelfView.vue?raw')
    const home = await import('../src/features/project/ProjectHomeView.vue?raw')
    const presenter = await import('../src/features/bookshelf/model/projectEntryPresenter.ts?raw')
    const source = [bookshelf.default, home.default, presenter.default].join('\n')
    expect(source).not.toMatch(/fetch\s*\(|XMLHttpRequest|sqlite|story\.db|file:\/\//i)
    expect(source).not.toMatch(/INITIALIZATION_FAILED|VERIFYING|READY/)
  })

  it('does not manufacture a cross-domain project setup command', async () => {
    const source = (await import('../src/features/bookshelf/BookshelfView.vue?raw')).default
    expect(source).not.toMatch(/create_project_and|import_outline_and|start_writing|UniversalImport|Orchestrator/i)
  })
})
