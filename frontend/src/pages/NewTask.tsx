import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Upload } from 'lucide-react'
import SectionCard from '../components/SectionCard'
import { api, type TaskTemplate } from '../lib/api'

const fieldClass = 'w-full min-w-0 rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2'
const CUSTOM_ID = 'custom_task'

type CustomField = { name: string; type: string; description: string }

export default function NewTask() {
  const navigate = useNavigate()
  const [templates, setTemplates] = useState<TaskTemplate[]>([])
  const [templateId, setTemplateId] = useState('financial_document_analysis')
  const [name, setName] = useState('')
  const [instructions, setInstructions] = useState('')
  const [files, setFiles] = useState<File[]>([])
  const [engine, setEngine] = useState<'crewai' | 'workflow'>('crewai')
  const [customFields, setCustomFields] = useState<CustomField[]>([{ name: 'summary', type: 'string', description: 'Primary finding from the documents' }])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api
      .templates()
      .then((data) => {
        setTemplates(data.items)
        const first = data.items.find((item) => item.task_id !== 'vendor_evaluation') || data.items[0]
        if (first) {
          setTemplateId(first.task_id)
          setName(first.name)
          setInstructions(first.instructions)
        }
      })
      .catch((err) => setError(err.message))
  }, [])

  const selected = useMemo(() => templates.find((item) => item.task_id === templateId), [templates, templateId])
  const schemaFields = Object.keys(selected?.extraction_schema?.properties || {})
  const isCustom = templateId === CUSTOM_ID

  function chooseTemplate(id: string) {
    setTemplateId(id)
    setError('')
    if (id === CUSTOM_ID) {
      setName('Custom document analysis')
      setInstructions('Extract the requested fields from the uploaded documents and cite supporting excerpts.')
      return
    }
    const template = templates.find((item) => item.task_id === id)
    if (template) {
      setName(template.name)
      setInstructions(template.instructions)
    }
  }

  function validate(): string | null {
    if (!name.trim()) return 'Enter a task name.'
    if (instructions.trim().length < 10) return 'Instructions must be at least 10 characters.'
    if (!isCustom && selected?.task_id !== 'vendor_evaluation' && files.length === 0) return 'Upload at least one document before starting.'
    if (isCustom) {
      if (files.length === 0) return 'Upload at least one document before starting.'
      if (customFields.some((field) => !field.name.trim() || !field.description.trim())) return 'Each custom extraction field needs a name and description.'
    }
    return null
  }

  async function startTask() {
    const validationError = validate()
    if (validationError) {
      setError(validationError)
      return
    }
    if (selected?.task_id === 'vendor_evaluation') {
      navigate('/evaluations/new')
      return
    }
    setBusy(true)
    setError('')
    try {
      let taskDefinitionId = selected?.task_id || ''
      if (isCustom) {
        const properties = Object.fromEntries(
          customFields.map((field) => [field.name.trim(), { type: field.type, description: field.description.trim() }]),
        )
        const createdDefinition = await api.createTask({
          name: name.trim(),
          description: name.trim(),
          objective: instructions.trim(),
          instructions: instructions.trim(),
          analysis_instructions: 'Extract, verify evidence, and produce a structured report.',
          extraction_schema: { type: 'object', properties },
          output_schema: {
            type: 'object',
            required: ['executive_summary', 'findings', 'missing_information'],
            properties: {
              executive_summary: { type: 'string' },
              findings: { type: 'array' },
              risks: { type: 'array' },
              missing_information: { type: 'array' },
              conflicts: { type: 'array' },
              evidence_references: { type: 'array' },
            },
          },
        })
        taskDefinitionId = createdDefinition.task_id
      }
      const created = await api.createExecution({
        task_definition_id: taskDefinitionId,
        name: name.trim(),
        instructions: instructions.trim(),
      })
      for (const file of files) {
        await api.uploadExecutionDocument(created.execution_id, file)
      }
      await api.runExecution(created.execution_id, engine)
      navigate(`/tasks/${created.execution_id}/run`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to start task')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6">
      <div>
        <h2 className="text-2xl font-semibold">New task</h2>
        <p className="text-[var(--muted)]">Select a template, review configuration, and upload source documents.</p>
      </div>
      {error && <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-red-700">{error}</div>}

      <SectionCard title="Task template" description="Vendor Evaluation keeps its specialized setup. Custom tasks use validated schemas, not arbitrary code.">
        <div className="grid gap-3 md:grid-cols-2">
          {templates.map((template) => (
            <button
              key={template.task_id}
              className={`rounded-xl border p-4 text-left ${template.task_id === templateId ? 'border-[var(--accent)] bg-[var(--accent-soft)]' : 'border-[var(--border)]'}`}
              onClick={() => chooseTemplate(template.task_id)}
            >
              <p className="font-medium">{template.name}</p>
              <p className="mt-1 text-sm text-[var(--muted)]">{template.description}</p>
            </button>
          ))}
          <button
            className={`rounded-xl border p-4 text-left ${isCustom ? 'border-[var(--accent)] bg-[var(--accent-soft)]' : 'border-[var(--border)]'}`}
            onClick={() => chooseTemplate(CUSTOM_ID)}
          >
            <p className="font-medium">Custom Task</p>
            <p className="mt-1 text-sm text-[var(--muted)]">Create a validated task definition with your own extraction fields. Custom tools and code execution are not supported.</p>
          </button>
        </div>
      </SectionCard>

      {selected?.task_id === 'vendor_evaluation' && !isCustom ? (
        <SectionCard title="Vendor Evaluation" description="This template uses mandatory requirements, deterministic scoring, and the existing vendor report.">
          <Link to="/evaluations/new" className="inline-block rounded-xl bg-[var(--accent)] px-4 py-2 text-white">
            Open vendor evaluation setup
          </Link>
        </SectionCard>
      ) : (
        <>
          <SectionCard title="Task details" description="Instructions guide the agent. Internal system prompts are not shown.">
            <div className="grid gap-4">
              <label className="block">
                <span className="text-sm font-medium">Task name</span>
                <input className={`mt-1 ${fieldClass}`} value={name} onChange={(e) => setName(e.target.value)} />
              </label>
              <label className="block">
                <span className="text-sm font-medium">Task instructions</span>
                <textarea className={`mt-1 ${fieldClass}`} rows={4} value={instructions} onChange={(e) => setInstructions(e.target.value)} />
              </label>
              <label className="block">
                <span className="text-sm font-medium">Execution engine</span>
                <select className={`mt-1 ${fieldClass}`} value={engine} onChange={(e) => setEngine(e.target.value as 'crewai' | 'workflow')}>
                  <option value="crewai">CrewAI agent</option>
                  <option value="workflow">Workflow baseline</option>
                </select>
              </label>
              {!isCustom && selected && (
                <div className="rounded-lg border border-[var(--border)] p-3 text-sm">
                  <p>Extraction fields: {schemaFields.join(', ') || 'configured by the template'}</p>
                  <p className="mt-1 text-[var(--muted)]">Allowed tools: {(selected.available_tools || []).join(', ') || 'configured by the template'}</p>
                  <p className="mt-1 text-[var(--muted)]">Schema editing for built-in templates is not offered here; the backend uses the template schema.</p>
                </div>
              )}
            </div>
          </SectionCard>

          {isCustom && (
            <SectionCard title="Custom extraction schema" description="The backend validates field names, types, and rejects unsupported tools.">
              <div className="space-y-3">
                {customFields.map((field, index) => (
                  <div key={index} className="grid gap-2 md:grid-cols-3">
                    <input className={fieldClass} placeholder="field_name" value={field.name} onChange={(e) => setCustomFields((current) => current.map((item, idx) => (idx === index ? { ...item, name: e.target.value } : item)))} />
                    <select className={fieldClass} value={field.type} onChange={(e) => setCustomFields((current) => current.map((item, idx) => (idx === index ? { ...item, type: e.target.value } : item)))}>
                      <option value="string">string</option>
                      <option value="number">number</option>
                      <option value="boolean">boolean</option>
                    </select>
                    <input className={fieldClass} placeholder="Description" value={field.description} onChange={(e) => setCustomFields((current) => current.map((item, idx) => (idx === index ? { ...item, description: e.target.value } : item)))} />
                  </div>
                ))}
                <button className="rounded-lg border border-[var(--border)] px-3 py-2 text-sm" onClick={() => setCustomFields((current) => [...current, { name: '', type: 'string', description: '' }])}>
                  Add field
                </button>
              </div>
            </SectionCard>
          )}

          <SectionCard title="Documents" description="Upload PDF, DOCX, or XLSX files. Documents remain the source of truth. OCR is not available.">
            <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg bg-[var(--accent-soft)] px-3 py-2 text-sm">
              <Upload size={14} />
              Upload documents
              <input
                type="file"
                multiple
                accept=".pdf,.docx,.xlsx"
                className="hidden"
                onChange={(e) => setFiles((current) => [...current, ...Array.from(e.target.files || [])])}
              />
            </label>
            <ul className="mt-3 space-y-2 text-sm text-[var(--muted)]">
              {files.map((file) => (
                <li key={`${file.name}-${file.size}`} className="rounded-lg border border-[var(--border)] px-3 py-2">
                  {file.name}
                </li>
              ))}
            </ul>
          </SectionCard>

          <SectionCard title="Start execution" description="Validation errors are shown before a run starts.">
            <button disabled={busy} onClick={startTask} className="rounded-xl bg-[var(--accent)] px-5 py-3 text-white disabled:opacity-60">
              {busy ? 'Starting task...' : 'Start Task'}
            </button>
          </SectionCard>
        </>
      )}
    </div>
  )
}
