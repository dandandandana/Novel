const jsonHeaders = {
  'Content-Type': 'application/json',
  'X-Requested-With': 'NovelGUI',
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    credentials: 'same-origin',
    ...options,
    headers: options.body ? { ...jsonHeaders, ...(options.headers || {}) } : options.headers,
  })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    const error = new Error(payload?.error?.message || `请求失败（${response.status}）`)
    error.payload = payload?.error || { code: 'NETWORK_ERROR' }
    throw error
  }
  return payload
}

export const api = {
  health: () => request('/api/health'),
  books: () => request('/api/books'),
  book: (storyId) => request(`/api/books/${encodeURIComponent(storyId)}/home`),
  chapters: (storyId, timelineId) => request(`/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/chapters`),
  workspace: (storyId, timelineId, volume, chapter, selectedTaskId) => {
    const suffix = selectedTaskId ? `?selected_task_id=${encodeURIComponent(selectedTaskId)}` : ''
    return request(`/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/chapters/${volume}/${chapter}${suffix}`)
  },
  taskView: (storyId, timelineId, taskId, view) => request(`/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/tasks/${encodeURIComponent(taskId)}/${view}`),
  content: (storyId, timelineId, taskId, artifactId) => request(`/api/books/${encodeURIComponent(storyId)}/timelines/${encodeURIComponent(timelineId)}/tasks/${encodeURIComponent(taskId)}/content/${encodeURIComponent(artifactId)}`),
  command: (name, body) => request(`/api/commands/${name}`, { method: 'POST', body: JSON.stringify(body) }),
}

export function commandId(prefix) {
  return `${prefix}-${crypto.randomUUID()}`
}
