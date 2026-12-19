import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { vi } from 'vitest'
import ReportPage from './Report'

vi.stubGlobal(
  'fetch',
  vi.fn(async () => ({
    ok: true,
    headers: { get: () => 'application/json' },
    json: async () => ({
      disclaimer: 'Decision support only',
      executive_summary: 'Helios Digital is recommended.',
      recommended_vendor_name: 'Helios Digital',
      ranking: [
        {
          vendor_id: 'vendor_b',
          vendor: 'Helios Digital',
          overall_score: 84,
          technical_score: 90,
          financial_score: 70,
          sla_score: 95,
          risk_level: 'low',
          mandatory_compliance: 'pass',
        },
      ],
      risk_assessment: [],
      evidence_references: [],
      recommendation_rationale: ['Mandatory requirements were met.'],
      why_alternatives_not_selected: [],
      trade_offs: [],
      conditions_before_approval: ['Human review required.'],
    }),
  })),
)

test('report page renders recommendation', async () => {
  render(
    <MemoryRouter initialEntries={['/evaluations/eval_1/report']}>
      <Routes>
        <Route path="/evaluations/:evaluationId/report" element={<ReportPage />} />
      </Routes>
    </MemoryRouter>,
  )
  expect(await screen.findByText(/Helios Digital is recommended/)).toBeInTheDocument()
})
