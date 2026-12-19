import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import NewEvaluation from './NewEvaluation'

vi.stubGlobal(
  'fetch',
  vi.fn(async () => ({
    ok: true,
    headers: { get: () => 'application/json' },
    json: async () => ({
      requirements: {
        summary: 'Select a vendor',
        business_goals: [],
        evaluation: {
          criteria: [
            { id: 'technical', name: 'Technical capabilities', description: '', weight: 0.4, category: 'technical' },
            { id: 'financial', name: 'Financial proposal', description: '', weight: 0.25, category: 'financial' },
          ],
          mandatory_requirements: [
            { id: 'iso27001', name: 'ISO 27001 certification', description: '', rule: 'iso27001' },
          ],
          constraints: [],
          weights_normalized: true,
        },
      },
      disclaimer: 'Decision support only',
    }),
  })),
)

test('criteria can be reduced to technical capabilities only', async () => {
  render(
    <MemoryRouter>
      <NewEvaluation />
    </MemoryRouter>,
  )
  expect(await screen.findByDisplayValue('Technical capabilities')).toBeInTheDocument()
  fireEvent.click(screen.getByLabelText('Remove Financial proposal'))
  expect(screen.queryByDisplayValue('Financial proposal')).not.toBeInTheDocument()
  expect(screen.getByDisplayValue('Technical capabilities')).toBeInTheDocument()
  expect(screen.getByDisplayValue('1')).toBeInTheDocument()
})

test('mandatory requirements can be added and removed', async () => {
  render(
    <MemoryRouter>
      <NewEvaluation />
    </MemoryRouter>,
  )
  expect(await screen.findByDisplayValue('ISO 27001 certification')).toBeInTheDocument()
  fireEvent.click(screen.getByText('Add requirement'))
  expect(screen.getByDisplayValue('New mandatory requirement')).toBeInTheDocument()
  fireEvent.click(screen.getByLabelText('Remove New mandatory requirement'))
  expect(screen.queryByDisplayValue('New mandatory requirement')).not.toBeInTheDocument()
})
