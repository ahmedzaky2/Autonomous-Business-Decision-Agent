import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, CheckCircle2, FolderKanban, Scale, ShieldCheck, Users } from 'lucide-react'
import SectionCard from '../components/SectionCard'
import { api, type EvaluationSummary, type ExecutionSummary } from '../lib/api'

const SETUP_BOXES = [
  {
    title: 'Mandatory requirements',
    description: 'Add or remove pass/fail rules such as ISO 27001, SLA uptime, or complete pricing.',
    icon: ShieldCheck,
  },
  {
    title: 'Evaluation criteria and weights',
    description: 'Keep every criterion, or only the ones you need, such as Technical capabilities alone.',
    icon: Scale,
  },
  {
    title: 'Vendors and documents',
    description: 'Add vendors and attach PDF, DOCX, or XLSX proposals as the evidence source of truth.',
    icon: Users,
  },
]

export default function Dashboard() {
  const [items, setItems] = useState<EvaluationSummary[]>([])
  const [executions, setExecutions] = useState<ExecutionSummary[]>([])
  const [stats, setStats] = useState({ total_evaluations: 0, completed_evaluations: 0, uploaded_vendors: 0 })
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    Promise.all([api.list(), api.listExecutions().catch(() => ({ items: [] }))])
      .then(([data, executionData]) => {
        setItems(data.items || [])
        setStats(data.stats || { total_evaluations: 0, completed_evaluations: 0, uploaded_vendors: 0 })
        setExecutions(executionData.items || [])
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false))
  }, [])

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold">Evaluation dashboard</h2>
          <p className="text-slate-600">Track vendor evaluations, live agent runs, and decision reports.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/tasks/new" className="rounded-xl border border-slate-300 bg-white px-4 py-2">
            Create New Task
          </Link>
          <Link to="/evaluations/new" className="rounded-xl bg-[#0f2744] px-4 py-2 text-white">
            Create New Evaluation
          </Link>
        </div>
      </div>
      {error && <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-red-700">{error}</div>}

      <SectionCard title="Overview" description="Current evaluation activity across the workspace.">
        <div className="grid gap-4 md:grid-cols-3">
          <StatCard icon={FolderKanban} label="Total evaluation sessions" value={stats.total_evaluations} />
          <StatCard icon={CheckCircle2} label="Completed evaluations" value={stats.completed_evaluations} />
          <StatCard icon={Users} label="Uploaded vendors" value={stats.uploaded_vendors} />
        </div>
      </SectionCard>

      <SectionCard
        title="Configurable evaluation setup"
        description="Each new evaluation uses boxed sections you can change before the agent starts."
        actions={
          <Link to="/evaluations/new" className="rounded-lg border border-slate-300 px-3 py-2 text-sm">
            Open setup
          </Link>
        }
      >
        <div className="grid gap-3 md:grid-cols-3">
          {SETUP_BOXES.map((box) => (
            <div key={box.title} className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <box.icon className="mb-3 text-sky-700" size={20} />
              <h4 className="font-medium">{box.title}</h4>
              <p className="mt-1 text-sm text-slate-600">{box.description}</p>
            </div>
          ))}
        </div>
      </SectionCard>

      <SectionCard title="Recent task executions" description="Generic tasks keep their own execution records and validated results.">
        {executions.length === 0 && <p className="text-sm text-slate-500">No generic task executions yet.</p>}
        <div className="space-y-3">
          {executions.map((item) => (
            <div key={item.execution_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-4">
              <div>
                <p className="font-medium">{item.name}</p>
                <p className="text-sm text-slate-500">
                  {item.task_definition_id} · {item.document_count} documents · {item.status}
                </p>
              </div>
              <div className="flex gap-3 text-sm">
                <Link className="rounded-lg border border-slate-300 px-3 py-2 text-sky-800" to={`/tasks/${item.execution_id}/run`}>
                  Live run
                </Link>
                <Link className="rounded-lg bg-slate-900 px-3 py-2 text-white" to={`/tasks/${item.execution_id}/result`}>
                  Result
                </Link>
              </div>
            </div>
          ))}
        </div>
      </SectionCard>

      <SectionCard title="Recent evaluations" description="Open a live run or review the decision report.">
        {loading && <p className="py-6 text-slate-500">Loading evaluations...</p>}
        {!loading && items.length === 0 && (
          <div className="rounded-xl bg-slate-50 p-6 text-center">
            <p className="text-slate-500">No evaluations yet. Create one to begin.</p>
            <Link to="/evaluations/new" className="mt-3 inline-block text-sky-700">
              Create New Evaluation
            </Link>
          </div>
        )}
        <div className="space-y-3">
          {items.map((item) => (
            <div key={item.evaluation_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="font-medium">{item.name}</p>
                  <StatusBadge status={item.status} />
                </div>
                <p className="mt-1 text-sm text-slate-500">
                  {item.vendor_count} vendors · {item.document_count} documents
                  {item.recommended_vendor ? ` · Recommended: ${item.recommended_vendor}` : ''}
                </p>
              </div>
              <div className="flex gap-3 text-sm">
                <Link className="rounded-lg border border-slate-300 px-3 py-2 text-sky-800" to={`/evaluations/${item.evaluation_id}/run`}>
                  Live run
                </Link>
                <Link className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-3 py-2 text-white" to={`/evaluations/${item.evaluation_id}/report`}>
                  Report <ArrowRight size={14} />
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
    <div className="rounded-2xl border border-slate-200 bg-slate-50 p-5">
      <Icon className="mb-3 text-sky-700" />
      <p className="text-sm text-slate-500">{label}</p>
      <p className="text-3xl font-semibold">{value}</p>
    </div>
  )
}

function StatusBadge({ status }: { status: string }) {
  const styles =
    status === 'completed'
      ? 'bg-emerald-100 text-emerald-800'
      : status === 'failed'
        ? 'bg-red-100 text-red-800'
        : status === 'running'
          ? 'bg-sky-100 text-sky-800'
          : 'bg-slate-100 text-slate-700'
  return <span className={`rounded-full px-2 py-0.5 text-xs capitalize ${styles}`}>{status}</span>
}
