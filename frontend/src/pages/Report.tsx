import { useEffect, useState, type ReactElement } from 'react'
import { useParams } from 'react-router-dom'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import SectionCard from '../components/SectionCard'
import { api } from '../lib/api'

export default function ReportPage({ evaluationIdOverride }: { evaluationIdOverride?: string }) {
  const params = useParams()
  const evaluationId = evaluationIdOverride || params.evaluationId
  const [report, setReport] = useState<any>(null)
  const [error, setError] = useState('')
  const [excerpt, setExcerpt] = useState<any>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!evaluationId) return
    api.report(evaluationId).then(setReport).catch((err) => setError(err.message))
  }, [evaluationId])

  async function reanalyze() {
    if (!evaluationId) return
    setBusy(true)
    setError('')
    try {
      const payload = await api.reanalyzeEvaluation(evaluationId)
      setReport(payload.report || payload)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Re-analysis failed')
    } finally {
      setBusy(false)
    }
  }

  if (error) return <div className="rounded-lg border border-amber-200 bg-amber-50 p-4">{error}. The evaluation may still be running.</div>
  if (!report) return <p>Loading report...</p>

  const vendorNames = Object.fromEntries((report.ranking || []).map((row: any) => [row.vendor_id, row.vendor]))
  const scoreData = report.ranking.map((row: any) => ({
    vendor: row.vendor,
    overall: row.overall_score,
    technical: row.technical_score,
    financial: row.financial_score,
  }))
  const riskData = Object.entries(
    report.risk_assessment.reduce((acc: Record<string, number>, item: any) => {
      acc[item.severity] = (acc[item.severity] || 0) + 1
      return acc
    }, {}),
  ).map(([severity, count]) => ({ severity, count }))

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold">Decision report</h2>
          <p className="text-slate-600">{report.disclaimer}</p>
        </div>
        <div className="flex gap-2">
          <button className="rounded-lg border border-slate-300 px-4 py-2" disabled={busy} onClick={reanalyze}>
            {busy ? 'Re-analyzing...' : 'Re-analyze'}
          </button>
          <a className="rounded-lg bg-[#0f2744] px-4 py-2 text-white" href={api.exportUrl(evaluationId!)}>
            Export PDF
          </a>
        </div>
      </div>

      <SectionCard title="Executive summary">
        <p>{report.executive_summary}</p>
        <p className="mt-3 font-medium">Recommended vendor: {report.recommended_vendor_name || 'None'}</p>
      </SectionCard>

      <SectionCard title="Vendor ranking" description="Scores are calculated deterministically after mandatory-requirement checks. They are not LLM arithmetic.">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[36rem] text-left text-sm">
            <thead>
              <tr className="border-b">
                <th className="py-2">Vendor</th>
                <th>Overall</th>
                <th>Technical</th>
                <th>Financial</th>
                <th>SLA</th>
                <th>Risk</th>
                <th>Mandatory</th>
              </tr>
            </thead>
            <tbody>
              {report.ranking.map((row: any) => (
                <tr key={row.vendor_id} className="border-b">
                  <td className="py-2">{row.vendor}</td>
                  <td>{row.overall_score}</td>
                  <td>{row.technical_score}</td>
                  <td>{row.financial_score}</td>
                  <td>{row.sla_score}</td>
                  <td className="capitalize">{row.risk_level}</td>
                  <td className="capitalize">
                    {row.mandatory_compliance}
                    {row.award_eligible === false ? ' · not award-eligible' : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </SectionCard>

      <section className="grid gap-4 lg:grid-cols-2">
        <ChartCard title="Vendor score comparison">
          <BarChart data={scoreData}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="vendor" />
            <YAxis />
            <Tooltip />
            <Legend />
            <Bar dataKey="overall" fill="#0f2744" />
          </BarChart>
        </ChartCard>
        <ChartCard title="Technical vs financial comparison">
          <BarChart data={scoreData}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="vendor" />
            <YAxis />
            <Tooltip />
            <Legend />
            <Bar dataKey="technical" fill="#0369a1" />
            <Bar dataKey="financial" fill="#0f766e" />
          </BarChart>
        </ChartCard>
        <ChartCard title="Risk distribution">
          <BarChart data={riskData}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="severity" />
            <YAxis allowDecimals={false} />
            <Tooltip />
            <Bar dataKey="count" fill="#b45309" />
          </BarChart>
        </ChartCard>
      </section>

      <SectionCard title="Risk assessment">
        <div className="space-y-3">
          {report.risk_assessment.length === 0 && <p className="text-sm text-slate-500">No risks were recorded.</p>}
          {report.risk_assessment.map((risk: any, index: number) => (
            <div key={index} className="rounded-lg border p-3">
              <p className="font-medium capitalize">
                {risk.severity} · {vendorNames[risk.vendor_id] || risk.vendor_id}
              </p>
              <p>{risk.description}</p>
              <p className="text-sm text-slate-600">Impact: {risk.business_impact}</p>
              <p className="text-sm text-slate-600">Mitigation: {risk.mitigation}</p>
            </div>
          ))}
        </div>
      </SectionCard>

      <SectionCard title="Evidence">
        <div className="space-y-2">
          {report.evidence_references.map((item: any, index: number) => (
            <button
              key={index}
              className="block w-full rounded-lg border p-3 text-left"
              onClick={async () => {
                const ref = item.references?.[0]
                if (!ref || !evaluationId) return
                setExcerpt(await api.excerpt(evaluationId, ref.document_id, ref.page_number || undefined))
              }}
            >
              <span className={`mr-2 rounded px-2 py-0.5 text-xs ${item.verified ? 'bg-emerald-100 text-emerald-800' : 'bg-amber-100 text-amber-800'}`}>
                {item.status || item.label}
              </span>
              {item.claim}
              {item.explanation && <span className="mt-1 block text-xs text-slate-600">{item.explanation}</span>}
              {item.references?.[0] && (
                <span className="block text-xs text-slate-500">
                  {item.references[0].filename} · page {item.references[0].page_number ?? 'n/a'}
                  {item.references[0].excerpt ? ` · ${item.references[0].excerpt}` : ''}
                </span>
              )}
            </button>
          ))}
        </div>
        {excerpt && (
          <pre className="mt-3 max-h-64 overflow-auto rounded bg-slate-50 p-3 text-xs">
            {excerpt.pages?.map((page: any) => `Page ${page.page_number}\n${page.text}`).join('\n\n')}
          </pre>
        )}
      </SectionCard>

      <SectionCard title="Recommendation">
        <ul className="mt-2 list-disc space-y-1 pl-5">
          {report.recommendation_rationale.map((item: string) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <h4 className="mt-4 font-medium">Why alternatives were not selected</h4>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          {report.why_alternatives_not_selected.map((item: string) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <h4 className="mt-4 font-medium">Trade-offs</h4>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          {report.trade_offs.map((item: string) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
        <h4 className="mt-4 font-medium">Conditions to verify before approval</h4>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          {report.conditions_before_approval.map((item: string) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </SectionCard>
    </div>
  )
}

function ChartCard({ title, children }: { title: string; children: ReactElement }) {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <h3 className="mb-3 font-medium">{title}</h3>
      <div className="h-64">
        <ResponsiveContainer width="100%" height="100%">
          {children}
        </ResponsiveContainer>
      </div>
    </div>
  )
}
