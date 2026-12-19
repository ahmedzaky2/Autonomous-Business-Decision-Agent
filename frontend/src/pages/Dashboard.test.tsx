import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import Dashboard from './Dashboard'

vi.stubGlobal(
  'fetch',
  vi.fn(async (input: RequestInfo) => {
    const url = String(input)
    if (url.includes('/executions')) {
      return {
        ok: true,
        headers: { get: () => 'application/json' },
        json: async () => ({
          items: [
            {
              execution_id: 'exec_1',
              task_definition_id: 'financial_document_analysis',
              template_id: 'financial_document_analysis',
              name: 'Q3 financial review',
              status: 'completed',
              document_count: 1,
              created_at: '2026-12-01T00:00:00Z',
              output_validated: true,
            },
            {
              execution_id: 'exec_2',
              task_definition_id: 'contract_review',
              name: 'MSA review',
              status: 'failed',
              document_count: 1,
              created_at: '2026-12-02T00:00:00Z',
              output_validated: false,
            },
          ],
        }),
      }
    }
    return {
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        items: [
          {
            evaluation_id: 'eval_1',
            name: 'Vendor shortlist',
            status: 'completed',
            created_at: '2026-12-01T00:00:00Z',
            vendor_count: 3,
            document_count: 3,
            recommended_vendor: 'Helios Digital',
          },
        ],
        stats: { total_evaluations: 1, completed_evaluations: 1, uploaded_vendors: 3 },
      }),
    }
  }),
)

test('dashboard shows real execution metrics and recent tasks', async () => {
  render(
    <MemoryRouter>
      <Dashboard />
    </MemoryRouter>,
  )
  expect(await screen.findByText('Q3 financial review')).toBeInTheDocument()
  expect(screen.getByText('Create New Task')).toBeInTheDocument()
  expect(screen.getByText('Total executions')).toBeInTheDocument()
  expect(screen.getByText('Successful executions')).toBeInTheDocument()
  expect(screen.getByText('Failed executions')).toBeInTheDocument()
  expect(screen.getByText('Vendor shortlist')).toBeInTheDocument()
  expect(screen.getByText('2')).toBeInTheDocument()
})
