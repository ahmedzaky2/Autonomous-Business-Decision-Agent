import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import SectionCard from '../components/SectionCard'
import StatusBadge from '../components/StatusBadge'
import { api, type EvaluationSummary, type ExecutionSummary } from '../lib/api'

export default function TaskHistory() {
  const [executions, setExecutions] = useState<ExecutionSummary[]>([])
  const [evaluations, setEvaluations] = useState<EvaluationSummary[]>([])
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState('')

  useEffect(() => {
    Promise.all([api.listExecutions(), api.list()])
      .then(([executionData, evaluationData]) => {
        setExecutions(executionData.items || [])
        setEvaluations(evaluationData.items || [])
      })
      .catch((err) => setError(err.message))
  }, [])

  async function reanalyze(executionId: string) {
    setBusyId(executionId)
    setError('')
    try {
      await api.reanalyzeExecution(executionId)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Re-analysis failed')
    } finally {
      setBusyId('')
    }
  }

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6">
      <div>
        <h2 className="text-2xl font-semibold">Task History</h2>
        <p className="text-[var(--muted)]">Open previous reports or re-run analysis on stored executions.</p>
      </div>
      {error && <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-red-700">{error}</div>}

      <SectionCard title="Task executions" description="JSON execution records remain available after completion.">
        {executions.length === 0 && <p className="text-sm text-[var(--muted)]">No task executions yet.</p>}
        <div className="space-y-3">
          {executions.map((item) => (
            <div key={item.execution_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border)] p-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <p className="font-medium">{item.name}</p>
                  <StatusBadge status={item.status} />
                </div>
                <p className="mt-1 text-sm text-[var(--muted)]">
                  {item.template_id || item.task_definition_id} · {item.status} · {new Date(item.created_at).toLocaleString()}
                </p>
              </div>
              <div className="flex flex-wrap gap-2 text-sm">
                <Link className="rounded-lg border border-[var(--border)] px-3 py-2" to={`/tasks/${item.execution_id}/run`}>
                  Execution
                </Link>
                <Link className="rounded-lg bg-[var(--accent)] px-3 py-2 text-white" to={`/tasks/${item.execution_id}/result`}>
                  Report
                </Link>
                {item.status === 'completed' && (
                  <button
                    className="rounded-lg border border-[var(--border)] px-3 py-2"
                    disabled={busyId === item.execution_id}
                    onClick={() => reanalyze(item.execution_id)}
                  >
                    {busyId === item.execution_id ? 'Re-analyzing...' : 'Re-analyze'}
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </SectionCard>

      <SectionCard title="Vendor evaluation history" description="Historical evaluation JSON records remain accessible.">
        {evaluations.length === 0 && <p className="text-sm text-[var(--muted)]">No evaluations yet.</p>}
        <div className="space-y-3">
          {evaluations.map((item) => (
            <div key={item.evaluation_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--border)] p-4">
              <div>
                <p className="font-medium">{item.name}</p>
                <p className="text-sm text-[var(--muted)]">
                  Vendor Evaluation · {item.status} · {new Date(item.created_at).toLocaleString()}
                </p>
              </div>
              <Link className="rounded-lg bg-[var(--accent)] px-3 py-2 text-sm text-white" to={`/evaluations/${item.evaluation_id}/report`}>
                Report
              </Link>
            </div>
          ))}
        </div>
      </SectionCard>
    </div>
  )
}
