import { useEffect, useMemo, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Plus, Trash2, Upload } from 'lucide-react'
import SectionCard from '../components/SectionCard'
import { api, type Criterion, type DocumentRecord, type MandatoryRequirement, type Requirements } from '../lib/api'

type VendorDraft = {
  vendor_id: string
  display_name: string
  files: File[]
}

const CRITERION_PRESETS: Criterion[] = [
  { id: 'technical', name: 'Technical capabilities', description: 'Coverage of required platform capabilities and integrations.', weight: 0.4, category: 'technical' },
  { id: 'financial', name: 'Financial proposal', description: 'Completeness, transparency, and 3-year total cost of ownership.', weight: 0.25, category: 'financial' },
  { id: 'sla', name: 'SLA commitments', description: 'Uptime, support hours, response times, and remedies.', weight: 0.2, category: 'sla' },
  { id: 'risk', name: 'Implementation and business risk', description: 'Timeline, contractual clarity, support completeness, and dependency risk.', weight: 0.15, category: 'risk' },
]

const MANDATORY_PRESETS: MandatoryRequirement[] = [
  { id: 'iso27001', name: 'ISO 27001 certification', description: 'Vendor must hold ISO 27001.', rule: 'iso27001' },
  { id: 'sla_uptime', name: 'Minimum 99.5% uptime SLA', description: 'Production uptime commitment must be at least 99.5%.', rule: 'min_sla_uptime', threshold: 99.5 },
  { id: 'pricing_complete', name: 'Complete financial proposal', description: 'License, implementation, and support pricing must be present.', rule: 'pricing_complete' },
  { id: 'support_24x7', name: '24x7 support coverage', description: 'Vendor must provide 24x7 support.', rule: 'support_24x7' },
]

const CATEGORIES = ['technical', 'financial', 'sla', 'risk', 'support', 'other']
const RULES = [
  { value: 'iso27001', label: 'ISO 27001' },
  { value: 'min_sla_uptime', label: 'Minimum SLA uptime' },
  { value: 'pricing_complete', label: 'Complete pricing' },
  { value: 'support_24x7', label: '24x7 support' },
  { value: 'max_implementation_weeks', label: 'Maximum implementation weeks' },
  { value: 'custom', label: 'Custom' },
]

const fieldClass = 'w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2'
const iconButtonClass = 'inline-flex shrink-0 items-center justify-center rounded-lg border border-slate-300 px-3 py-2 text-slate-600 disabled:cursor-not-allowed disabled:opacity-40'

function newId(prefix: string) {
  return `${prefix}_${Math.random().toString(36).slice(2, 8)}`
}

function percentFromText(text: string): number | null {
  const match = text.match(/(\d+(?:\.\d+)?)\s*%/)
  return match ? Number(match[1]) : null
}

function syncRequirementThreshold(item: MandatoryRequirement, patch: Partial<MandatoryRequirement>): MandatoryRequirement {
  const next = { ...item, ...patch }
  if (next.rule !== 'min_sla_uptime') return next
  const edited =
    patch.name !== undefined
      ? percentFromText(next.name)
      : patch.description !== undefined
        ? percentFromText(next.description)
        : null
  const named = edited ?? percentFromText(`${next.name} ${next.description}`)
  if (named !== null) next.threshold = named
  return next
}

function normalizeWeights(criteria: Criterion[]): Criterion[] {
  if (criteria.length === 0) return criteria
  if (criteria.length === 1) return [{ ...criteria[0], weight: 1 }]
  const total = criteria.reduce((sum, item) => sum + Number(item.weight), 0)
  if (total <= 0) {
    const equal = Number((1 / criteria.length).toFixed(4))
    return criteria.map((item, index, list) => ({
      ...item,
      weight: index === list.length - 1 ? Number((1 - equal * (list.length - 1)).toFixed(4)) : equal,
    }))
  }
  const normalized = criteria.map((item) => ({ ...item, weight: Number((Number(item.weight) / total).toFixed(4)) }))
  const assigned = normalized.slice(0, -1).reduce((sum, item) => sum + item.weight, 0)
  normalized[normalized.length - 1] = {
    ...normalized[normalized.length - 1],
    weight: Number((1 - assigned).toFixed(4)),
  }
  return normalized
}

export default function NewEvaluation() {
  const navigate = useNavigate()
  const [name, setName] = useState('Customer Operations Platform RFP')
  const [description, setDescription] = useState(
    'Evaluate vendors for a three-year customer operations platform covering CRM, case management, analytics, and ERP integration.',
  )
  const [requirements, setRequirements] = useState<Requirements | null>(null)
  const [vendors, setVendors] = useState<VendorDraft[]>([
    { vendor_id: 'vendor_a', display_name: 'Northstar Apps', files: [] },
    { vendor_id: 'vendor_b', display_name: 'Helios Digital', files: [] },
    { vendor_id: 'vendor_c', display_name: 'Vertex Enterprise', files: [] },
  ])
  const [uploaded, setUploaded] = useState<Array<DocumentRecord & { progress: number; vendor_name: string }>>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api.defaults().then((data) => setRequirements(data.requirements)).catch((err) => setError(err.message))
  }, [])

  const weightTotal = useMemo(
    () => requirements?.evaluation.criteria.reduce((sum, item) => sum + Number(item.weight), 0) ?? 0,
    [requirements],
  )

  function updateRequirements(patch: Partial<Requirements['evaluation']>) {
    if (!requirements) return
    setRequirements({ ...requirements, evaluation: { ...requirements.evaluation, ...patch } })
  }

  function updateVendor(index: number, patch: Partial<VendorDraft>) {
    setVendors((current) => current.map((item, i) => (i === index ? { ...item, ...patch } : item)))
  }

  function equalizeWeights() {
    if (!requirements || requirements.evaluation.criteria.length === 0) return
    updateRequirements({ criteria: normalizeWeights(requirements.evaluation.criteria.map((item) => ({ ...item, weight: 1 }))) })
  }

  function removeCriterion(index: number) {
    if (!requirements || requirements.evaluation.criteria.length === 1) return
    updateRequirements({
      criteria: normalizeWeights(requirements.evaluation.criteria.filter((_, i) => i !== index)),
    })
  }

  async function startEvaluation() {
    if (!requirements) return
    if (requirements.evaluation.criteria.length === 0) {
      setError('Add at least one evaluation criterion.')
      return
    }
    if (vendors.length === 0 || vendors.some((vendor) => !vendor.display_name.trim())) {
      setError('Add at least one named vendor before starting.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const created = await api.create({
        name,
        project_description: description,
        requirements,
        vendors: vendors.map((vendor) => ({ vendor_id: vendor.vendor_id, display_name: vendor.display_name })),
      })
      for (const vendor of vendors) {
        for (const file of vendor.files) {
          const record = await api.upload(created.evaluation_id, vendor.vendor_id, vendor.display_name, file, (progress) => {
            setUploaded((current) => {
              const existing = current.find((item) => item.original_filename === file.name && item.vendor_id === vendor.vendor_id)
              if (!existing) {
                return [
                  ...current,
                  {
                    document_id: `${vendor.vendor_id}-${file.name}`,
                    vendor_id: vendor.vendor_id,
                    original_filename: file.name,
                    size_bytes: file.size,
                    extension: file.name.slice(file.name.lastIndexOf('.')),
                    upload_status: 'uploading',
                    extraction_status: 'pending',
                    progress,
                    vendor_name: vendor.display_name,
                  },
                ]
              }
              return current.map((item) => (item === existing ? { ...item, progress } : item))
            })
          })
          setUploaded((current) => [
            ...current.filter((item) => !(item.original_filename === file.name && item.vendor_id === vendor.vendor_id)),
            { ...record, progress: 100, vendor_name: vendor.display_name },
          ])
        }
      }
      await api.run(created.evaluation_id, 'crewai')
      navigate(`/evaluations/${created.evaluation_id}/run`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to start evaluation')
    } finally {
      setBusy(false)
    }
  }

  if (!requirements) return <p className="text-slate-500">Loading evaluation defaults...</p>

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6">
      <div>
        <h2 className="text-2xl font-semibold">New evaluation</h2>
        <p className="text-slate-600">Keep only the requirements, criteria, and vendors you need, then upload proposals.</p>
      </div>
      {error && <div className="rounded-xl border border-red-200 bg-red-50 p-3 text-red-700">{error}</div>}

      <SectionCard title="Evaluation details" description="Name the evaluation and describe the business need.">
        <div className="grid gap-4">
          <label className="block min-w-0">
            <span className="text-sm font-medium">Evaluation name</span>
            <input className={`mt-1 ${fieldClass}`} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="block min-w-0">
            <span className="text-sm font-medium">Project / business description</span>
            <textarea className={`mt-1 ${fieldClass}`} rows={3} value={description} onChange={(e) => setDescription(e.target.value)} />
          </label>
          <label className="block min-w-0">
            <span className="text-sm font-medium">Business requirements summary</span>
            <textarea
              className={`mt-1 ${fieldClass}`}
              rows={3}
              value={requirements.summary}
              onChange={(e) => setRequirements({ ...requirements, summary: e.target.value })}
            />
          </label>
        </div>
      </SectionCard>

      <SectionCard
        title="Mandatory requirements"
        description="Vendors that fail a mandatory requirement cannot be ranked as fully compliant. Add, edit, or remove rules as needed."
        actions={
          <button
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-sm"
            onClick={() =>
              updateRequirements({
                mandatory_requirements: [
                  ...requirements.evaluation.mandatory_requirements,
                  { id: newId('req'), name: 'New mandatory requirement', description: '', rule: 'custom' },
                ],
              })
            }
          >
            <Plus size={14} /> Add requirement
          </button>
        }
      >
        <div className="mb-4 flex flex-wrap gap-2">
          {MANDATORY_PRESETS.map((preset) => {
            const exists = requirements.evaluation.mandatory_requirements.some((item) => item.id === preset.id || item.rule === preset.rule)
            return (
              <button
                key={preset.id}
                disabled={exists}
                className="rounded-full border border-slate-300 px-3 py-1 text-xs disabled:cursor-not-allowed disabled:opacity-40"
                onClick={() =>
                  updateRequirements({
                    mandatory_requirements: [...requirements.evaluation.mandatory_requirements, { ...preset }],
                  })
                }
              >
                + {preset.name}
              </button>
            )
          })}
        </div>
        <div className="space-y-3">
          {requirements.evaluation.mandatory_requirements.length === 0 && (
            <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-500">No mandatory requirements. Scoring will use weighted criteria only.</p>
          )}
          {requirements.evaluation.mandatory_requirements.map((item, index) => (
            <div key={item.id} className="rounded-xl border border-slate-200 p-3 sm:p-4">
              <div className="grid gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(0,1fr)_auto]">
                <label className="block min-w-0">
                  <span className="mb-1 block text-xs font-medium text-slate-500">Requirement</span>
                  <input
                    className={fieldClass}
                    value={item.name}
                    onChange={(e) => {
                      const next = [...requirements.evaluation.mandatory_requirements]
                      next[index] = syncRequirementThreshold(item, { name: e.target.value })
                      updateRequirements({ mandatory_requirements: next })
                    }}
                  />
                </label>
                <label className="block min-w-0">
                  <span className="mb-1 block text-xs font-medium text-slate-500">Rule</span>
                  <select
                    className={fieldClass}
                    value={item.rule}
                    onChange={(e) => {
                      const next = [...requirements.evaluation.mandatory_requirements]
                      next[index] = { ...item, rule: e.target.value }
                      updateRequirements({ mandatory_requirements: next })
                    }}
                  >
                    {RULES.map((rule) => (
                      <option key={rule.value} value={rule.value}>
                        {rule.label}
                      </option>
                    ))}
                  </select>
                </label>
                <div className="flex items-end">
                  <button
                    className={iconButtonClass}
                    aria-label={`Remove ${item.name}`}
                    onClick={() =>
                      updateRequirements({
                        mandatory_requirements: requirements.evaluation.mandatory_requirements.filter((_, i) => i !== index),
                      })
                    }
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              </div>
              <div className="mt-3 grid gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(8rem,1fr)]">
                <label className="block min-w-0">
                  <span className="mb-1 block text-xs font-medium text-slate-500">Description</span>
                  <input
                    className={`${fieldClass} text-sm`}
                    placeholder="Description"
                    value={item.description}
                    onChange={(e) => {
                      const next = [...requirements.evaluation.mandatory_requirements]
                      next[index] = syncRequirementThreshold(item, { description: e.target.value })
                      updateRequirements({ mandatory_requirements: next })
                    }}
                  />
                </label>
                {(item.rule === 'min_sla_uptime' || item.rule === 'max_implementation_weeks') && (
                  <label className="block min-w-0">
                    <span className="mb-1 block text-xs font-medium text-slate-500">Threshold</span>
                    <input
                      type="number"
                      className={`${fieldClass} text-sm`}
                      placeholder="Threshold"
                      value={item.threshold ?? ''}
                      onChange={(e) => {
                        const next = [...requirements.evaluation.mandatory_requirements]
                        next[index] = { ...item, threshold: e.target.value === '' ? null : Number(e.target.value) }
                        updateRequirements({ mandatory_requirements: next })
                      }}
                    />
                  </label>
                )}
              </div>
            </div>
          ))}
        </div>
      </SectionCard>

      <SectionCard
        title="Evaluation criteria and weights"
        description="Keep only the criteria you need, for example Technical capabilities alone. Weights are normalized automatically."
        actions={
          <div className="flex flex-wrap gap-2">
            <button className="rounded-lg border border-slate-300 px-3 py-2 text-sm" onClick={equalizeWeights}>
              Equalize weights
            </button>
            <button
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-sm"
              onClick={() =>
                updateRequirements({
                  criteria: [
                    ...requirements.evaluation.criteria,
                    { id: newId('criterion'), name: 'New criterion', description: '', weight: 0.1, category: 'other' },
                  ],
                })
              }
            >
              <Plus size={14} /> Add criterion
            </button>
          </div>
        }
      >
        <div className="mb-4 flex flex-wrap gap-2">
          {CRITERION_PRESETS.map((preset) => {
            const exists = requirements.evaluation.criteria.some((item) => item.id === preset.id || item.category === preset.category)
            return (
              <button
                key={preset.id}
                disabled={exists}
                className="rounded-full border border-slate-300 px-3 py-1 text-xs disabled:cursor-not-allowed disabled:opacity-40"
                onClick={() => updateRequirements({ criteria: [...requirements.evaluation.criteria, { ...preset }] })}
              >
                + {preset.name}
              </button>
            )
          })}
        </div>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-sm text-slate-500">
          <p>
            {requirements.evaluation.criteria.length === 1
              ? '1 criterion selected'
              : `${requirements.evaluation.criteria.length} criteria selected`}
          </p>
          <p>Weight total: {weightTotal.toFixed(2)}</p>
        </div>
        <div className="space-y-3">
          {requirements.evaluation.criteria.map((item, index) => (
            <div key={item.id} className="rounded-xl border border-slate-200 p-3 sm:p-4">
              <div className="grid gap-3 sm:grid-cols-[minmax(0,2fr)_minmax(8rem,1fr)_6.5rem_auto]">
                <label className="block min-w-0">
                  <span className="mb-1 block text-xs font-medium text-slate-500">Criterion</span>
                  <input
                    className={fieldClass}
                    value={item.name}
                    onChange={(e) => {
                      const next = [...requirements.evaluation.criteria]
                      next[index] = { ...item, name: e.target.value }
                      updateRequirements({ criteria: next })
                    }}
                  />
                </label>
                <label className="block min-w-0">
                  <span className="mb-1 block text-xs font-medium text-slate-500">Category</span>
                  <select
                    className={fieldClass}
                    value={item.category}
                    onChange={(e) => {
                      const next = [...requirements.evaluation.criteria]
                      next[index] = { ...item, category: e.target.value }
                      updateRequirements({ criteria: next })
                    }}
                  >
                    {CATEGORIES.map((category) => (
                      <option key={category} value={category}>
                        {category}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block min-w-0">
                  <span className="mb-1 block text-xs font-medium text-slate-500">Weight</span>
                  <input
                    type="number"
                    step="0.05"
                    min="0"
                    className={fieldClass}
                    value={item.weight}
                    onChange={(e) => {
                      const next = [...requirements.evaluation.criteria]
                      next[index] = { ...item, weight: Number(e.target.value) }
                      updateRequirements({ criteria: next })
                    }}
                  />
                </label>
                <div className="flex items-end">
                  <button
                    className={iconButtonClass}
                    aria-label={`Remove ${item.name}`}
                    disabled={requirements.evaluation.criteria.length === 1}
                    onClick={() => removeCriterion(index)}
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              </div>
              <label className="mt-3 block min-w-0">
                <span className="mb-1 block text-xs font-medium text-slate-500">Description</span>
                <input
                  className={`${fieldClass} text-sm`}
                  placeholder="Description"
                  value={item.description}
                  onChange={(e) => {
                    const next = [...requirements.evaluation.criteria]
                    next[index] = { ...item, description: e.target.value }
                    updateRequirements({ criteria: next })
                  }}
                />
              </label>
              <div className="mt-3 flex items-center gap-3">
                <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-sky-700"
                    style={{ width: `${weightTotal > 0 ? (Number(item.weight) / weightTotal) * 100 : 0}%` }}
                  />
                </div>
                <span className="w-12 shrink-0 text-right text-xs text-slate-500">
                  {weightTotal > 0 ? `${Math.round((Number(item.weight) / weightTotal) * 100)}%` : '0%'}
                </span>
              </div>
            </div>
          ))}
        </div>
      </SectionCard>

      <SectionCard
        title="Vendors and documents"
        description="Add or remove vendors and upload PDF, DOCX, or XLSX proposals. Documents remain the source of truth."
        actions={
          <button
            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-sm"
            onClick={() =>
              setVendors((current) => [
                ...current,
                { vendor_id: newId('vendor'), display_name: `Vendor ${current.length + 1}`, files: [] },
              ])
            }
          >
            <Plus size={14} /> Add vendor
          </button>
        }
      >
        <div className="space-y-4">
          {vendors.length === 0 && (
            <p className="rounded-lg bg-slate-50 p-3 text-sm text-slate-500">Add at least one vendor to start an evaluation.</p>
          )}
          {vendors.map((vendor, index) => (
            <div key={vendor.vendor_id} className="rounded-xl border border-slate-200 p-3 sm:p-4">
              <div className="mb-3 flex gap-3">
                <label className="block min-w-0 flex-1">
                  <span className="mb-1 block text-xs font-medium text-slate-500">Vendor name</span>
                  <input
                    className={fieldClass}
                    value={vendor.display_name}
                    onChange={(e) => updateVendor(index, { display_name: e.target.value })}
                  />
                </label>
                <div className="flex items-end">
                  <button
                    className={iconButtonClass}
                    aria-label={`Remove ${vendor.display_name}`}
                    disabled={vendors.length === 1}
                    onClick={() => setVendors((current) => current.filter((_, i) => i !== index))}
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              </div>
              <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg bg-slate-100 px-3 py-2 text-sm">
                <Upload size={14} />
                Upload PDF, DOCX, or XLSX
                <input
                  type="file"
                  multiple
                  accept=".pdf,.docx,.xlsx"
                  className="hidden"
                  onChange={(e) => updateVendor(index, { files: [...vendor.files, ...Array.from(e.target.files || [])] })}
                />
              </label>
              {vendor.files.length === 0 && <p className="mt-3 text-sm text-slate-500">No documents queued for this vendor.</p>}
              <ul className="mt-3 space-y-2 text-sm text-slate-600">
                {vendor.files.map((file) => (
                  <li key={`${file.name}-${file.size}`} className="flex items-center justify-between gap-3 rounded-lg bg-slate-50 px-3 py-2">
                    <span className="min-w-0 truncate">
                      {file.name} · {(file.size / 1024).toFixed(1)} KB · {file.name.split('.').pop()?.toUpperCase()} · queued
                    </span>
                    <button
                      className="shrink-0 text-slate-500"
                      onClick={() => updateVendor(index, { files: vendor.files.filter((item) => item !== file) })}
                    >
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        {uploaded.length > 0 && (
          <div className="mt-4 overflow-x-auto rounded-xl border border-slate-200">
            <table className="w-full min-w-[32rem] text-left text-sm">
              <thead className="bg-slate-50">
                <tr>
                  <th className="p-2">Filename</th>
                  <th>Size</th>
                  <th>Format</th>
                  <th>Upload</th>
                  <th>Extraction</th>
                </tr>
              </thead>
              <tbody>
                {uploaded.map((item) => (
                  <tr key={item.document_id} className="border-t">
                    <td className="p-2">{item.original_filename}</td>
                    <td>{(item.size_bytes / 1024).toFixed(1)} KB</td>
                    <td>{item.extension}</td>
                    <td>{item.progress}%</td>
                    <td>{item.extraction_status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      <SectionCard
        title="Start evaluation"
        description="The agent will extract evidence, apply mandatory rules, and score vendors with the criteria you kept."
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-slate-600">
            {requirements.evaluation.mandatory_requirements.length === 1
              ? '1 mandatory rule'
              : `${requirements.evaluation.mandatory_requirements.length} mandatory rules`}
            {' · '}
            {requirements.evaluation.criteria.length === 1
              ? '1 criterion'
              : `${requirements.evaluation.criteria.length} criteria`}
            {' · '}
            {vendors.length === 1 ? '1 vendor' : `${vendors.length} vendors`}
          </p>
          <button
            disabled={busy}
            onClick={startEvaluation}
            className="rounded-xl bg-[#0f2744] px-5 py-3 text-white disabled:opacity-60"
          >
            {busy ? 'Starting evaluation...' : 'Start Evaluation'}
          </button>
        </div>
      </SectionCard>
    </div>
  )
}
