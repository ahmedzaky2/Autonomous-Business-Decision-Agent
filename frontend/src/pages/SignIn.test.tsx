import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { vi } from 'vitest'
import { AuthProvider } from '../auth/AuthContext'
import SignIn from './SignIn'

function renderSignIn() {
  return render(
    <MemoryRouter>
      <AuthProvider>
        <SignIn />
      </AuthProvider>
    </MemoryRouter>,
  )
}

test('sign in page renders correctly', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      ok: false,
      status: 401,
      text: async () => 'Authentication required.',
      json: async () => ({ detail: 'Authentication required.' }),
      headers: { get: () => 'application/json' },
    })),
  )
  renderSignIn()
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  expect(screen.getByLabelText('Username')).toBeInTheDocument()
  expect(screen.getByLabelText('Password')).toBeInTheDocument()
})

test('invalid login displays a useful error', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo, init?: RequestInit) => {
      const url = String(input)
      if (url.includes('/auth/me')) {
        return { ok: false, status: 401, text: async () => 'Authentication required.', headers: { get: () => 'application/json' } }
      }
      if (url.includes('/auth/csrf')) {
        return { ok: true, status: 200, json: async () => ({ csrf_token: 'csrf' }), headers: { get: () => 'application/json' } }
      }
      if (url.includes('/auth/login')) {
        return { ok: false, status: 401, text: async () => 'Invalid username or password.', headers: { get: () => 'application/json' } }
      }
      return { ok: true, status: 200, json: async () => ({}), headers: { get: () => 'application/json' }, text: async () => '' }
    }),
  )
  renderSignIn()
  expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'admin' } })
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'wrong' } })
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect(await screen.findByText('Invalid username or password.')).toBeInTheDocument()
})
