import { fireEvent, render, screen } from '@testing-library/react'
import { vi } from 'vitest'
import App from './App'

function jsonResponse(data: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: () => 'application/json' },
    json: async () => data,
    text: async () => JSON.stringify(data),
  }
}

test('unauthenticated users are redirected to sign in', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => jsonResponse({ detail: 'Authentication required.' }, 401)),
  )
  window.history.pushState({}, '', '/')
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
})

test('login success redirects to dashboard', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo) => {
      const url = String(input)
      if (url.includes('/auth/me')) return jsonResponse({ detail: 'Authentication required.' }, 401)
      if (url.includes('/auth/csrf')) return jsonResponse({ csrf_token: 'csrf' })
      if (url.includes('/auth/login')) return jsonResponse({ username: 'admin', status: 'authenticated' })
      if (url.includes('/executions')) return jsonResponse({ items: [] })
      if (url.includes('/evaluations')) return jsonResponse({ items: [], stats: { total_evaluations: 0, completed_evaluations: 0, uploaded_vendors: 0 } })
      return jsonResponse({})
    }),
  )
  window.history.pushState({}, '', '/signin')
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'admin' } })
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'secret' } })
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByText('Create New Task')).toBeInTheDocument()
})

test('logout redirects to sign in', async () => {
  let signedIn = true
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo) => {
      const url = String(input)
      if (url.includes('/auth/me')) return signedIn ? jsonResponse({ username: 'admin' }) : jsonResponse({ detail: 'Authentication required.' }, 401)
      if (url.includes('/auth/csrf')) return jsonResponse({ csrf_token: 'csrf' })
      if (url.includes('/auth/logout')) {
        signedIn = false
        return jsonResponse({ status: 'signed_out' })
      }
      if (url.includes('/executions')) return jsonResponse({ items: [] })
      if (url.includes('/evaluations')) return jsonResponse({ items: [], stats: { total_evaluations: 0, completed_evaluations: 0, uploaded_vendors: 0 } })
      return jsonResponse({})
    }),
  )
  window.history.pushState({}, '', '/')
  render(<App />)
  expect(await screen.findByText('Create New Task')).toBeInTheDocument()
  fireEvent.click(screen.getAllByRole('button', { name: 'Logout' })[0])
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
})
