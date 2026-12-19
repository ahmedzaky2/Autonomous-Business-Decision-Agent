import { useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import SectionCard from '../components/SectionCard'
import { api } from '../lib/api'
import ReportPage from './Report'

export default function TaskResult() {
  const { executionId } = useParams()
  const [execution, setExecution] = useState<any>(null)
  const [result, setResult] = useState<any>(null)
  const [error, setError] = useState('')
  const [excerpt, setExcerpt] = useState<any>(null)
  const [busy, setBusy] = useState(false)

  async function load() {
    if (!executionId) return
    const record = await api.getExecution(executionId)
    setExecution(record)
    const payload = await api.executionResult(executionId)
    setResult(payload.output)
  }

  useEffect(() => {
    load().catch((err) => setError(err.message))
  }, [executionId])

  async function reanalyze() {
    if (!executionId) return
    setBusy(true)
    setError('')
    try {
      await api.reanalyzeExecution(executionId)
      await load()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Re-analysis failed')
    } finally {
      setBusy(false)
    }
  }

  if (error) return <div className="rounded-lg border border-amber-200 bg-amber-50 p-4">{error}. The task may still be running.</div>
  if (!execution || !result) return <p>Loading result...</p>
  if (execution.linked_evaluation_id) {
    return <VendorLinkedReport evaluationId={execution.linked_evaluation_id} />
  }

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="text-sm text-[var(--muted)]">{execution.template_id || execution.task_definition_id}</p>
          <h2 className="text-2xl font-semibold">{execution.name}</h2>
          <p className="text-[var(--muted)]">Validated structured result. Unvalidated model output is not shown as a verified result.</p>
        </div>
        <div className="flex gap-2">
          <button className="rounded-lg border border-[var(--border)] px-4 py-2" disabled={busy} onClick={reanalyze}>
            {busy ? 'Re-analyzing...' : 'Re-analyze'}
          </button>
          <a className="rounded-lg bg-[var(--accent)] px-4 py-2 text-white" href={api.executionExportUrl(executionId!)}>
            Export PDF
          </a>
        </div>
      </div>

      <SectionCard title="Executive summary" description="AI-generated narrative based on extracted findings.">
        <p>{result.executive_summary}</p>
        {result.recommendation && <p className="mt-3">{result.recommendation}</p>}
      </SectionCard>

      <SectionCard title="Extracted findings" description="Structured fields extracted from the uploaded documents.">
        <div className="space-y-2">
          {(result.findings || []).map((item: any, index: number) => (
            <div key={`${item.field}-${index}`} className="rounded-lg border border-[var(--border)] p-3 text-sm">
              <p className="font-medium">
                {item.field} · {item.status}
              </p>
              <p>{String(item.value ?? 'Not found')}</p>
            </div>
          ))}
        </div>
      </SectionCard>

      <SectionCard title="Risks and gaps" description="Missing information and recorded risks.">
        {(result.risks || []).length === 0 && <p className="text-sm text-[var(--muted)]">No risks were recorded.</p>}
        {(result.risks || []).map((risk: any, index: number) => (
          <div key={index} className="mb-3 rounded-lg border border-[var(--border)] p-3">
            <p className="font-medium">{risk.title || risk.description}</p>
            <p className="text-sm text-[var(--muted)]">{risk.description}</p>
          </div>
        ))}
        <p className="mt-3 text-sm">Missing information: {(result.missing_information || []).join(', ') || 'None reported'}</p>
        <p className="text-sm">Conflicts: {(result.conflicts || []).join(', ') || 'None reported'}</p>
      </SectionCard>

      <SectionCard title="Evidence" description="Source document references and page numbers when available.">
        <div className="space-y-2">
          {(result.evidence_references || []).map((item: any, index: number) => (
            <button
              key={index}
              className="block w-full rounded-lg border border-[var(--border)] p-3 text-left"
              onClick={async () => {
                const ref = item.references?.[0] || item
                if (!ref?.document_id || !executionId) return
                setExcerpt(await api.executionExcerpt(executionId, ref.document_id, ref.page_number || undefined))
              }}
            >
              <span className="mr-2 rounded bg-[var(--accent-soft)] px-2 py-0.5 text-xs">{item.status || item.field || 'evidence'}</span>
              {item.claim || item.excerpt || item.filename}
              {(item.references?.[0] || item).page_number != null && (
                <span className="mt-1 block text-xs text-[var(--muted)]">
                  {(item.references?.[0] || item).filename} · page {(item.references?.[0] || item).page_number}
                </span>
              )}
            </button>
          ))}
        </div>
        {excerpt && (
          <pre className="mt-3 max-h-64 overflow-auto rounded bg-[var(--bg)] p-3 text-xs">
            {excerpt.pages?.map((page: any) => `Page ${page.page_number}\n${page.text}`).join('\n\n')}
          </pre>
        )}
      </SectionCard>
    </div>
  )
}

function VendorLinkedReport({ evaluationId }: { evaluationId: string }) {
  return <ReportPage evaluationIdOverride={evaluationId} />
}
