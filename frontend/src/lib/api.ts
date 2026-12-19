export const API_BASE = '/api/v1'

export type EvaluationSummary = {
  evaluation_id: string
  name: string
  status: string
  engine?: string | null
  created_at: string
  vendor_count: number
  document_count: number
  recommended_vendor?: string | null
}

export type DocumentRecord = {
  document_id: string
  vendor_id: string
  original_filename: string
  size_bytes: number
  extension: string
  upload_status: string
  extraction_status: string
  error?: string | null
}

export type Criterion = {
  id: string
  name: string
  description: string
  weight: number
  category: string
}

export type MandatoryRequirement = {
  id: string
  name: string
  description: string
  rule: string
  threshold?: number | null
}

export type Requirements = {
  summary: string
  business_goals: string[]
  evaluation: {
    criteria: Criterion[]
    mandatory_requirements: MandatoryRequirement[]
    constraints: string[]
    weights_normalized: boolean
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init)
  if (!response.ok) {
    const detail = await response.text()
    throw new Error(detail || `Request failed: ${response.status}`)
  }
  if (response.headers?.get('content-type')?.includes('application/pdf')) {
    return (await response.blob()) as T
  }
  return response.json() as Promise<T>
}

export const api = {
  defaults: () => request<{ requirements: Requirements; disclaimer: string }>('/defaults'),
  list: () =>
    request<{
      items: EvaluationSummary[]
      stats: { total_evaluations: number; completed_evaluations: number; uploaded_vendors: number }
    }>('/evaluations'),
  create: (payload: unknown) =>
    request<{ evaluation_id: string }>('/evaluations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  get: (id: string) => request<any>(`/evaluations/${id}`),
  upload: async (id: string, vendorId: string, vendorName: string, file: File, onProgress?: (pct: number) => void) => {
    const form = new FormData()
    form.append('vendor_id', vendorId)
    form.append('vendor_name', vendorName)
    form.append('file', file)
    return new Promise<DocumentRecord>((resolve, reject) => {
      const xhr = new XMLHttpRequest()
      xhr.open('POST', `${API_BASE}/evaluations/${id}/documents`)
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && onProgress) onProgress(Math.round((event.loaded / event.total) * 100))
      }
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText))
        else reject(new Error(xhr.responseText || 'Upload failed'))
      }
      xhr.onerror = () => reject(new Error('Upload failed'))
      xhr.send(form)
    })
  },
  removeDocument: (id: string, documentId: string) =>
    request(`/evaluations/${id}/documents/${documentId}`, { method: 'DELETE' }),
  run: (id: string, engine: 'crewai' | 'workflow' | 'mock' = 'crewai') =>
    request(`/evaluations/${id}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ engine }),
    }),
  report: (id: string) => request<any>(`/evaluations/${id}/report`),
  history: (id: string) => request<{ status: string; events: any[] }>(`/evaluations/${id}/events/history`),
  exportUrl: (id: string) => `${API_BASE}/evaluations/${id}/report/export`,
  excerpt: (id: string, documentId: string, page?: number) =>
    request<any>(`/evaluations/${id}/documents/${documentId}/excerpt${page ? `?page=${page}` : ''}`),
  templates: () => request<{ items: TaskTemplate[] }>('/task-templates'),
  createTask: (payload: unknown) =>
    request<any>('/task-definitions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  createExecution: (payload: unknown) =>
    request<{ execution_id: string; linked_evaluation_id?: string | null }>('/executions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  listExecutions: () => request<{ items: ExecutionSummary[] }>('/executions'),
  getExecution: (id: string) => request<any>(`/executions/${id}`),
  uploadExecutionDocument: async (id: string, file: File, extra?: Record<string, string>) => {
    const form = new FormData()
    form.append('file', file)
    if (extra) {
      Object.entries(extra).forEach(([key, value]) => form.append(key, value))
    }
    const response = await fetch(`${API_BASE}/executions/${id}/documents`, { method: 'POST', body: form })
    if (!response.ok) throw new Error(await response.text())
    return response.json()
  },
  runExecution: (id: string, engine: 'crewai' | 'workflow' | 'mock' = 'crewai') =>
    request(`/executions/${id}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ engine }),
    }),
  executionHistory: (id: string) => request<{ status: string; events: any[] }>(`/executions/${id}/events/history`),
  executionResult: (id: string) => request<{ validated: boolean; output: any; warnings?: string[] }>(`/executions/${id}/result`),
  executionExportUrl: (id: string) => `${API_BASE}/executions/${id}/export`,
  executionExcerpt: (id: string, documentId: string, page?: number) =>
    request<any>(`/executions/${id}/documents/${documentId}/excerpt${page ? `?page=${page}` : ''}`),
}

export type TaskTemplate = {
  task_id: string
  name: string
  description: string
  objective: string
  instructions: string
  domain: string
  extraction_schema: any
  output_schema: any
  available_tools: string[]
  configuration: Record<string, unknown>
}

export type ExecutionSummary = {
  execution_id: string
  task_definition_id: string
  name: string
  status: string
  engine?: string | null
  document_count: number
  created_at: string
  output_validated: boolean
  linked_evaluation_id?: string | null
}
