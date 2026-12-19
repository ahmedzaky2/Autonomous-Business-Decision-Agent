import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import SectionCard from '../components/SectionCard'
import { api, type TaskTemplate } from '../lib/api'

export default function TaskTemplates() {
  const [templates, setTemplates] = useState<TaskTemplate[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    api
      .templates()
      .then((data) => setTemplates(data.items || []))
      .catch((err) => setError(err.message))
  }, [])

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6">
      <div>
        <h2 className="text-2xl font-semibold">Task Templates</h2>
        <p className="text-[var(--muted)]">Built-in templates currently implemented by the backend.</p>
      </div>
      {error && <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-red-700">{error}</div>}
      <div className="grid gap-4 md:grid-cols-2">
        {templates.map((template) => (
          <SectionCard key={template.task_id} title={template.name} description={template.description}>
            <p className="text-sm text-[var(--muted)]">{template.objective}</p>
            <p className="mt-3 text-sm">Tools: {template.available_tools.join(', ')}</p>
            <p className="mt-1 text-sm">
              Extraction fields: {Object.keys(template.extraction_schema?.properties || {}).join(', ') || 'Configured by schema'}
            </p>
            <Link to="/tasks/new" className="mt-4 inline-block rounded-lg bg-[var(--accent)] px-3 py-2 text-sm text-white">
              Use template
            </Link>
          </SectionCard>
        ))}
      </div>
    </div>
  )
}
