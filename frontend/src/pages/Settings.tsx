import { useEffect, useState } from 'react'
import SectionCard from '../components/SectionCard'
import { api } from '../lib/api'

export default function SettingsPage() {
  const [status, setStatus] = useState<any>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.platform().then(setStatus).catch((err) => setError(err.message))
  }, [])

  return (
    <div className="mx-auto w-full max-w-4xl space-y-6">
      <div>
        <h2 className="text-2xl font-semibold">Settings</h2>
        <p className="text-[var(--muted)]">Read-only runtime configuration. Secrets are never displayed.</p>
      </div>
      {error && <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-red-700">{error}</div>}
      {status && (
        <SectionCard title="Platform status" description="Values come from the backend environment.">
          <dl className="grid gap-3 text-sm md:grid-cols-2">
            <Item label="Application" value={status.app_name} />
            <Item label="Environment" value={status.app_env} />
            <Item label="Mock LLM" value={status.mock_llm ? 'Enabled' : 'Disabled'} />
            <Item label="Azure OpenAI configured" value={status.azure_configured ? 'Yes' : 'No'} />
            <Item label="Extraction mode" value={status.extraction_mode} />
            <Item label="Analysis mode" value={status.analysis_mode} />
            <Item label="Allowed uploads" value={(status.allowed_extensions || []).join(', ')} />
            <Item label="Max upload size" value={`${status.max_upload_mb} MB`} />
          </dl>
          <p className="mt-4 text-sm text-[var(--muted)]">
            OCR, public registration, multi-user roles, and arbitrary custom tools are not implemented.
          </p>
        </SectionCard>
      )}
    </div>
  )
}

function Item({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-[var(--border)] p-3">
      <dt className="text-[var(--muted)]">{label}</dt>
      <dd className="mt-1 font-medium">{value}</dd>
    </div>
  )
}
