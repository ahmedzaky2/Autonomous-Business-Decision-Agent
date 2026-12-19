import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import NewTask from './NewTask'

vi.stubGlobal(
  'fetch',
  vi.fn(async () => ({
    ok: true,
    headers: { get: () => 'application/json' },
    json: async () => ({
      items: [
        {
          task_id: 'financial_document_analysis',
          name: 'Financial Document Analysis',
          description: 'Extract financial figures.',
          instructions: 'Extract reported figures with source excerpts.',
          extraction_schema: { properties: { revenue: { type: 'string' } } },
        },
        {
          task_id: 'vendor_evaluation',
          name: 'Vendor Evaluation',
          description: 'Compare vendor proposals.',
          instructions: 'Use uploaded proposals as the source of truth.',
          extraction_schema: { properties: {} },
        },
      ],
    }),
  })),
)

test('new task page lists templates', async () => {
  render(
    <MemoryRouter>
      <NewTask />
    </MemoryRouter>,
  )
  expect(await screen.findByText('Financial Document Analysis')).toBeInTheDocument()
  expect(screen.getByText('Vendor Evaluation')).toBeInTheDocument()
})
