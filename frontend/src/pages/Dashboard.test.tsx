import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import Dashboard from './Dashboard'

vi.stubGlobal(
  'fetch',
  vi.fn(async () => ({
    ok: true,
    headers: { get: () => 'application/json' },
    json: async () => ({
      items: [],
      stats: { total_evaluations: 0, completed_evaluations: 0, uploaded_vendors: 0 },
    }),
  })),
)

test('dashboard shows create evaluation action', async () => {
  render(
    <MemoryRouter>
      <Dashboard />
    </MemoryRouter>,
  )
  expect(await screen.findByText('Create New Evaluation')).toBeInTheDocument()
  expect(screen.getByText('Mandatory requirements')).toBeInTheDocument()
  expect(screen.getByText('Evaluation criteria and weights')).toBeInTheDocument()
  expect(screen.getByText('Vendors and documents')).toBeInTheDocument()
})
