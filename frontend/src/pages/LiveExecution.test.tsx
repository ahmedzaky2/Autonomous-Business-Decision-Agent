import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { vi } from 'vitest'
import LiveExecution from './LiveExecution'

class FakeEventSource {
  onmessage: ((event: MessageEvent) => void) | null = null
  onerror: (() => void) | null = null
  close() {}
  constructor() {
    setTimeout(() => {
      this.onmessage?.({
        data: JSON.stringify({
          event_id: 'evt_1',
          event_type: 'run_started',
          message: 'CrewAI single-agent evaluation started.',
          status: 'running',
        }),
      } as MessageEvent)
      this.onmessage?.({
        data: JSON.stringify({
          event_id: 'evt_2',
          event_type: 'run_completed',
          message: 'Evaluation completed.',
          status: 'completed',
        }),
      } as MessageEvent)
      this.onmessage?.({
        data: JSON.stringify({ event_type: 'stream_complete', status: 'completed' }),
      } as MessageEvent)
    }, 0)
  }
}

vi.stubGlobal('EventSource', FakeEventSource)
vi.stubGlobal(
  'fetch',
  vi.fn(async () => ({
    ok: true,
    headers: { get: () => 'application/json' },
    json: async () => ({
      status: 'completed',
      events: [
        {
          event_id: 'evt_1',
          event_type: 'run_started',
          message: 'CrewAI single-agent evaluation started.',
          status: 'running',
        },
        {
          event_id: 'evt_2',
          event_type: 'run_completed',
          message: 'Evaluation completed.',
          status: 'completed',
        },
      ],
    }),
  })),
)

test('live execution keeps completed status after event replay', async () => {
  render(
    <MemoryRouter initialEntries={['/evaluations/eval_1/run']}>
      <Routes>
        <Route path="/evaluations/:evaluationId/run" element={<LiveExecution />} />
      </Routes>
    </MemoryRouter>,
  )
  expect(await screen.findByText('completed')).toBeInTheDocument()
  expect(screen.queryByText('running')).not.toBeInTheDocument()
})
