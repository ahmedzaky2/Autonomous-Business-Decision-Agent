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

  useEffect(() => {
    if (!executionId) return
    api
      .getExecution(executionId)
      .then(async (record) => {
        setExecution(record)
        const payload = await api.executionResult(executionId)
        setResult(payload.output)
      })
      .catch((err) => setError(err.message))
  }, [executionId])

  if (error) return <div className="rounded-lg border border-amber-200 bg-amber-50 p-4">{error}. The task may still be running.</div>
  if (!execution || !result) return <p>Loading result...</p>
  if (execution.linked_evaluation_id) {
    return <VendorLinkedReport evaluationId={execution.linked_evaluation_id} />
  }

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold">{execution.name}</h2>
          <p className="text-slate-600">Validated structured result. Unvalidated model output is not shown as a verified result.</p>
        </div>
        <a className="rounded-lg bg-[#0f2744] px-4 py-2 text-white" href={api.executionExportUrl(executionId!)}>
          Export PDF
        </a>
      </div>

      <SectionCard title="Executive summary">
        <p>{result.executive_summary}</p>
        {result.recommendation && <p className="mt-3">{result.recommendation}</p>}
      </SectionCard>

      <SectionCard title="Extracted findings">
        <div className="space-y-2">
          {(result.findings || []).map((item: any, index: number) => (
            <div key={`${item.field}-${index}`} className="rounded-lg border p-3 text-sm">
              <p className="font-medium">
                {item.field} · {item.status}
              </p>
              <p>{String(item.value ?? 'Not found')}</p>
            </div>
          ))}
        </div>
      </SectionCard>

      <SectionCard title="Risks and gaps">
        {(result.risks || []).length === 0 && <p className="text-sm text-slate-500">No risks were recorded.</p>}
        {(result.risks || []).map((risk: any, index: number) => (
          <div key={index} className="mb-3 rounded-lg border p-3">
            <p className="font-medium">{risk.title || risk.description}</p>
            <p className="text-sm text-slate-600">{risk.description}</p>
          </div>
        ))}
        <p className="mt-3 text-sm">Missing information: {(result.missing_information || []).join(', ') || 'None reported'}</p>
        <p className="text-sm">Conflicts: {(result.conflicts || []).join(', ') || 'None reported'}</p>
      </SectionCard>

      <SectionCard title="Evidence">
        <div className="space-y-2">
          {(result.evidence_references || []).map((item: any, index: number) => (
            <button
              key={index}
              className="block w-full rounded-lg border p-3 text-left"
              onClick={async () => {
                const ref = item.references?.[0] || item
                if (!ref?.document_id || !executionId) return
                setExcerpt(await api.executionExcerpt(executionId, ref.document_id, ref.page_number || undefined))
              }}
            >
              <span className="mr-2 rounded bg-slate-100 px-2 py-0.5 text-xs">{item.status || item.field || 'evidence'}</span>
              {item.claim || item.excerpt || item.filename}
            </button>
          ))}
        </div>
        {excerpt && (
          <pre className="mt-3 max-h-64 overflow-auto rounded bg-slate-50 p-3 text-xs">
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
