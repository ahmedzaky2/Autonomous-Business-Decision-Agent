import { useState, type FormEvent } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'

export default function SignIn() {
  const { username, loading, login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [user, setUser] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const destination = (location.state as { from?: string } | null)?.from || '/'

  if (!loading && username) return <Navigate to="/" replace />

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await login(user, password)
      navigate(destination, { replace: true })
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Unable to sign in.'
      setError(message.includes('429') || message.toLowerCase().includes('too many') ? 'Too many failed sign-in attempts. Try again later.' : 'Invalid username or password.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-[var(--bg)] px-4">
      <div className="w-full max-w-md rounded-2xl border border-[var(--border)] bg-[var(--surface)] p-8 shadow-sm">
        <p className="text-xs uppercase tracking-[0.2em] text-[var(--muted)]">Admin access</p>
        <h1 className="mt-2 text-2xl font-semibold">Sign in</h1>
        <p className="mt-2 text-sm text-[var(--muted)]">Use the administrator account configured for this environment.</p>
        <form className="mt-6 space-y-4" onSubmit={onSubmit}>
          <label className="block text-sm font-medium">
            Username
            <input className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2" value={user} onChange={(e) => setUser(e.target.value)} autoComplete="username" />
          </label>
          <label className="block text-sm font-medium">
            Password
            <input className="mt-1 w-full rounded-lg border border-[var(--border)] bg-[var(--bg)] px-3 py-2" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
          </label>
          {error && <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</div>}
          <button disabled={busy} className="w-full rounded-xl bg-[var(--accent)] px-4 py-2.5 text-white disabled:opacity-60">
            {busy ? 'Signing in...' : 'Sign in'}
          </button>
        </form>
      </div>
    </div>
  )
}
