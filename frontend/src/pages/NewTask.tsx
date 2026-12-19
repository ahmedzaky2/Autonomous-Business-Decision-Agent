import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Upload } from 'lucide-react'
import SectionCard from '../components/SectionCard'
import { api, type TaskTemplate } from '../lib/api'

const fieldClass = 'w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2'

export default function NewTask() {
  const navigate = useNavigate()
  const [templates, setTemplates] = useState<TaskTemplate[]>([])
  const [templateId, setTemplateId] = useState('financial_document_analysis')
  const [name, setName] = useState('')
  const [instructions, setInstructions] = useState('')
  const [files, setFiles] = useState<File[]>([])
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

  function chooseTemplate(id: string) {
    const template = templates.find((item) => item.task_id === id)
    setTemplateId(id)
    if (template) {
      setName(template.name)
      setInstructions(template.instructions)
    }
  }

  async function startTask() {
    if (!selected) return
    if (selected.task_id === 'vendor_evaluation') {
      navigate('/evaluations/new')
      return
    }
    if (files.length === 0) {
      setError('Upload at least one document before starting.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const created = await api.createExecution({
        task_definition_id: selected.task_id,
        name: name || selected.name,
        instructions,
      })
      for (const file of files) {
        await api.uploadExecutionDocument(created.execution_id, file)
      }
      await api.runExecution(created.execution_id, 'crewai')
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
        <p className="text-slate-600">Select a template, provide instructions, and upload the source documents.</p>
      </div>
      {error && <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-red-700">{error}</div>}

      <SectionCard title="Task template" description="Vendor Evaluation keeps its existing specialized setup.">
        <div className="grid gap-3 md:grid-cols-2">
          {templates.map((template) => (
            <button
              key={template.task_id}
              className={`rounded-xl border p-4 text-left ${template.task_id === templateId ? 'border-sky-700 bg-sky-50' : 'border-slate-200'}`}
              onClick={() => chooseTemplate(template.task_id)}
            >
              <p className="font-medium">{template.name}</p>
              <p className="mt-1 text-sm text-slate-600">{template.description}</p>
            </button>
          ))}
        </div>
      </SectionCard>

      {selected?.task_id === 'vendor_evaluation' ? (
        <SectionCard title="Vendor Evaluation" description="This template uses the existing vendor evaluation experience, including mandatory requirements and deterministic scoring.">
          <Link to="/evaluations/new" className="inline-block rounded-xl bg-[#0f2744] px-4 py-2 text-white">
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
              {selected && (
                <p className="text-sm text-slate-600">
                  Extraction fields: {schemaFields.join(', ') || 'configured by the template'}
                </p>
              )}
            </div>
          </SectionCard>

          <SectionCard title="Documents" description="Upload PDF, DOCX, or XLSX files. Documents remain the source of truth.">
            <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg bg-slate-100 px-3 py-2 text-sm">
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
            <ul className="mt-3 space-y-2 text-sm text-slate-600">
              {files.map((file) => (
                <li key={`${file.name}-${file.size}`} className="rounded-lg bg-slate-50 px-3 py-2">
                  {file.name}
                </li>
              ))}
            </ul>
          </SectionCard>

          <SectionCard title="Start execution" description="The agent selects tools allowed by this task and produces a validated result.">
            <button disabled={busy} onClick={startTask} className="rounded-xl bg-[#0f2744] px-5 py-3 text-white disabled:opacity-60">
              {busy ? 'Starting task...' : 'Start Task'}
            </button>
          </SectionCard>
        </>
      )}
    </div>
  )
}
