import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import SectionCard from '../components/SectionCard'
import StatusBadge from '../components/StatusBadge'
import { api } from '../lib/api'

type EventItem = {
  event_id?: string
  event_type: string
  message: string
  timestamp?: string
  tool_name?: string | null
  tool_input_summary?: Record<string, unknown> | null
  tool_output_summary?: string | null
  duration_ms?: number | null
  retry_attempt?: number | null
  source?: string
  status?: string | null
}

const TERMINAL = new Set(['completed', 'failed'])

function nextStatus(current: string, payload: EventItem): string {
  if (TERMINAL.has(current)) return current
  if (payload.event_type === 'run_completed' || payload.event_type === 'stream_complete') {
    return payload.status && TERMINAL.has(payload.status) ? payload.status : 'completed'
  }
  if (payload.event_type === 'run_failed') return 'failed'
  if (payload.event_type === 'heartbeat' && payload.status) return payload.status
  if (payload.event_type === 'run_started') return 'running'
  if (payload.status === 'queued' || payload.status === 'running') return payload.status
  return current === 'connecting' ? 'running' : current
}

export default function LiveExecution() {
  const { evaluationId, executionId } = useParams()
  const scopeId = executionId || evaluationId
  const isTask = Boolean(executionId)
  const [events, setEvents] = useState<EventItem[]>([])
  const [status, setStatus] = useState('connecting')
  const [error, setError] = useState('')

  useEffect(() => {
    if (!scopeId) return
    let source: EventSource | null = null
    let closed = false

    const applyPayload = (payload: EventItem) => {
      if (payload.event_type !== 'heartbeat' && payload.event_type !== 'stream_complete') {
        setEvents((current) => {
          if (payload.event_id && current.some((item) => item.event_id === payload.event_id)) return current
          return [...current, payload]
        })
      }
      setStatus((current) => nextStatus(current, payload))
    }

    const connect = () => {
      source = new EventSource(isTask ? `/api/v1/executions/${scopeId}/events` : `/api/v1/evaluations/${scopeId}/events`, {
        withCredentials: true,
      })
      source.onmessage = (event) => {
        const payload = JSON.parse(event.data) as EventItem
        applyPayload(payload)
        if (payload.event_type === 'stream_complete') {
          source?.close()
        }
      }
      source.onerror = () => {
        if (closed) return
        source?.close()
        void (isTask ? api.executionHistory(scopeId!) : api.history(scopeId!)).then((history) => {
          setEvents(history.events)
          setStatus(history.status)
          if (TERMINAL.has(history.status)) {
            setError('')
            return
          }
          setError('Streaming connection interrupted. Retrying...')
          setTimeout(connect, 1500)
        })
      }
    }

    void (isTask ? api.executionHistory(scopeId!) : api.history(scopeId!)).then((history) => {
      setEvents(history.events)
      setStatus(history.status)
    })
    connect()
    return () => {
      closed = true
      source?.close()
    }
  }, [scopeId, isTask])

  const toolEvents = events.filter((event) => event.tool_name || event.source === 'tool')

  return (
    <div className="mx-auto w-full max-w-5xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-2xl font-semibold">Live execution</h2>
          <p className="text-[var(--muted)]">Events stream from the backend. Progress is shown as status and completed tool activity, not an invented percentage.</p>
        </div>
        <Link className="rounded-lg bg-[var(--accent)] px-4 py-2 text-white" to={isTask ? `/tasks/${scopeId}/result` : `/evaluations/${scopeId}/report`}>
          Open report
        </Link>
      </div>

      <SectionCard title="Current status" description="The run stays completed after the event stream finishes.">
        <StatusBadge status={status} />
        <p className="mt-3 text-sm text-[var(--muted)]">{toolEvents.length} tool events recorded</p>
        {error && <p className="mt-2 text-sm text-amber-700">{error}</p>}
        {status === 'failed' && <p className="mt-2 text-sm text-red-700">The run failed. Review the timeline for the last error message.</p>}
      </SectionCard>

      <SectionCard title="Execution timeline" description="Tool activity, retries, and agent summaries appear as they happen.">
        {events.length === 0 && <p className="text-sm text-[var(--muted)]">Waiting for the first execution event...</p>}
        <ol className="space-y-3">
          {events.map((event, index) => (
            <li key={event.event_id || `${event.event_type}-${index}`} className="rounded-xl border border-[var(--border)] p-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="font-medium">{event.message}</p>
                <span className={`rounded-full px-2 py-1 text-xs ${event.source === 'tool' || event.tool_name ? 'bg-sky-100 text-sky-800' : 'bg-[var(--accent-soft)]'}`}>
                  {event.tool_name ? `Tool: ${event.tool_name}` : event.source === 'agent' ? 'Agent summary' : event.event_type}
                </span>
              </div>
              <p className="mt-1 text-xs text-[var(--muted)]">{event.timestamp}</p>
              {event.tool_input_summary && (
                <pre className="mt-2 overflow-auto rounded bg-[var(--bg)] p-2 text-xs">{JSON.stringify(event.tool_input_summary, null, 2)}</pre>
              )}
              {event.tool_output_summary && <p className="mt-2 text-sm">{event.tool_output_summary}</p>}
              <p className="mt-2 text-xs text-[var(--muted)]">
                {event.duration_ms != null ? `Duration: ${event.duration_ms} ms` : ''}
                {event.retry_attempt != null ? ` · Retry ${event.retry_attempt}` : ''}
                {event.event_type === 'tool_failed' ? ' · Error recorded' : ''}
              </p>
            </li>
          ))}
        </ol>
      </SectionCard>
    </div>
  )
}
