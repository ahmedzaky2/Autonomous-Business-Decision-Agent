import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, FolderKanban, PlayCircle } from 'lucide-react'
import SectionCard from '../components/SectionCard'
import StatusBadge from '../components/StatusBadge'
import { api, type EvaluationSummary, type ExecutionSummary } from '../lib/api'

export default function Dashboard() {
  const [evaluations, setEvaluations] = useState<EvaluationSummary[]>([])
  const [executions, setExecutions] = useState<ExecutionSummary[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    Promise.all([api.list(), api.listExecutions()])
      .then(([evaluationData, executionData]) => {
        setEvaluations(evaluationData.items || [])
        setExecutions(executionData.items || [])
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))
  }, [])

  const stats = useMemo(() => {
    const total = executions.length
    const successful = executions.filter((item) => item.status === 'completed').length
    const failed = executions.filter((item) => item.status === 'failed').length
    const running = executions.filter((item) => item.status === 'running' || item.status === 'queued').length
    return { total, successful, failed, running }
  }, [executions])

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold">Dashboard</h2>
          <p className="text-[var(--muted)]">Live execution counts and recent task activity from persisted records.</p>
        </div>
        <Link to="/tasks/new" className="rounded-xl bg-[var(--accent)] px-4 py-2 text-white">
          Create New Task
        </Link>
      </div>
      {error && <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-red-700">{error}</div>}

      <div className="grid gap-4 md:grid-cols-4">
        <StatCard icon={FolderKanban} label="Total executions" value={stats.total} />
        <StatCard icon={CheckCircle2} label="Successful executions" value={stats.successful} />
        <StatCard icon={AlertTriangle} label="Failed executions" value={stats.failed} />
        <StatCard icon={PlayCircle} label="Active executions" value={stats.running} />
      </div>

      <SectionCard title="Recent tasks" description="Latest generic executions and vendor evaluation sessions.">
        {loading && <p className="text-sm text-[var(--muted)]">Loading persisted activity...</p>}
        {!loading && executions.length === 0 && evaluations.length === 0 && (
          <p className="text-sm text-[var(--muted)]">No tasks yet. Create a task to begin.</p>
        )}
        <div className="space-y-3">
          {executions.slice(0, 6).map((item) => (
            <div key={item.execution_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border)] p-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <p className="font-medium">{item.name}</p>
                  <StatusBadge status={item.status} />
                </div>
                <p className="mt-1 text-sm text-[var(--muted)]">
                  {item.template_id || item.task_definition_id} · {item.document_count} documents · {new Date(item.created_at).toLocaleString()}
                </p>
              </div>
              <div className="flex gap-2 text-sm">
                <Link className="rounded-lg border border-[var(--border)] px-3 py-2" to={`/tasks/${item.execution_id}/run`}>
                  Live run
                </Link>
                <Link className="rounded-lg bg-[var(--accent)] px-3 py-2 text-white" to={`/tasks/${item.execution_id}/result`}>
                  Report
                </Link>
              </div>
            </div>
          ))}
        </div>
      </SectionCard>

      <SectionCard title="Recent execution activity" description="Vendor Evaluation sessions remain available through the original evaluation records.">
        {evaluations.length === 0 && <p className="text-sm text-[var(--muted)]">No vendor evaluation sessions recorded.</p>}
        <div className="space-y-3">
          {evaluations.slice(0, 6).map((item) => (
            <div key={item.evaluation_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border)] p-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <p className="font-medium">{item.name}</p>
                  <StatusBadge status={item.status} />
                </div>
                <p className="mt-1 text-sm text-[var(--muted)]">
                  {item.vendor_count} vendors · {item.document_count} documents
                  {item.recommended_vendor ? ` · Recommended: ${item.recommended_vendor}` : ''}
                </p>
              </div>
              <div className="flex gap-2 text-sm">
                <Link className="rounded-lg border border-[var(--border)] px-3 py-2" to={`/evaluations/${item.evaluation_id}/run`}>
                  Live run
                </Link>
                <Link className="rounded-lg bg-[var(--accent)] px-3 py-2 text-white" to={`/evaluations/${item.evaluation_id}/report`}>
                  Report
                </Link>
              </div>
            </div>
          ))}
        </div>
      </SectionCard>
    </div>
  )
}

function StatCard({ icon: Icon, label, value }: { icon: typeof FolderKanban; label: string; value: number }) {
  return (
    <div className="rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-5">
      <Icon className="mb-3 text-[var(--muted)]" />
      <p className="text-sm text-[var(--muted)]">{label}</p>
      <p className="text-3xl font-semibold">{value}</p>
    </div>
  )
}
