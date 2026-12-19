import { useEffect, useMemo, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { ClipboardList, History, LayoutDashboard, LogOut, Moon, PlusCircle, Settings, Sun, Layers } from 'lucide-react'
import { useAuth } from '../auth/AuthContext'

const links = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/tasks/new', label: 'New Task', icon: PlusCircle },
  { to: '/tasks/history', label: 'Task History', icon: History },
  { to: '/templates', label: 'Task Templates', icon: Layers },
  { to: '/settings', label: 'Settings', icon: Settings },
]

const titles: Record<string, string> = {
  '/': 'Dashboard',
  '/tasks/new': 'New Task',
  '/tasks/history': 'Task History',
  '/templates': 'Task Templates',
  '/settings': 'Settings',
  '/evaluations/new': 'Vendor Evaluation',
}

export default function Layout() {
  const { username, logout } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const [dark, setDark] = useState(() => localStorage.getItem('abda_theme') === 'dark')

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
    localStorage.setItem('abda_theme', dark ? 'dark' : 'light')
  }, [dark])

  const title = useMemo(() => {
    if (titles[location.pathname]) return titles[location.pathname]
    if (location.pathname.includes('/run')) return 'Live execution'
    if (location.pathname.includes('/report') || location.pathname.includes('/result')) return 'Report'
    return 'Agent platform'
  }, [location.pathname])

  async function onLogout() {
    await logout()
    navigate('/signin', { replace: true })
  }

  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--text)]">
      <header className="sticky top-0 z-20 border-b border-[var(--border)] bg-[var(--surface)] px-4 py-3 lg:hidden">
        <div className="flex items-center justify-between gap-3">
          <div className="min-w-0">
            <p className="text-[10px] uppercase tracking-[0.2em] text-[var(--muted)]">AI Agent Platform</p>
            <p className="truncate text-sm font-semibold">{title}</p>
          </div>
          <button className="rounded-lg border border-[var(--border)] px-3 py-1.5 text-xs" onClick={onLogout}>
            Logout
          </button>
        </div>
        <nav className="mt-3 flex flex-wrap gap-1">
          {links.map((link) => (
            <NavLink
              key={link.to}
              to={link.to}
              className={({ isActive }) =>
                `rounded-lg px-2.5 py-1.5 text-xs ${isActive ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--accent-soft)]'}`
              }
            >
              {link.label}
            </NavLink>
          ))}
        </nav>
      </header>

      <aside className="fixed inset-y-0 left-0 hidden w-64 border-r border-[var(--border)] bg-[var(--surface)] p-6 lg:block">
        <div className="mb-8">
          <p className="text-xs uppercase tracking-[0.2em] text-[var(--muted)]">AI Agent Platform</p>
          <h1 className="mt-2 text-xl font-semibold leading-tight">Autonomous Business Decision Agent</h1>
        </div>
        <nav className="space-y-2">
          {links.map((link) => (
            <NavLink
              key={link.to}
              to={link.to}
              className={({ isActive }) =>
                `flex items-center gap-2 rounded-lg px-3 py-2 text-sm ${isActive ? 'bg-[var(--accent-soft)]' : 'hover:bg-[var(--accent-soft)]'}`
              }
            >
              <link.icon size={16} />
              {link.label}
            </NavLink>
          ))}
        </nav>
        <div className="absolute bottom-6 left-6 right-6 space-y-3">
          <div className="rounded-lg border border-[var(--border)] p-3 text-xs text-[var(--muted)]">
            <ClipboardList size={14} className="mb-2" />
            Recommendations are decision support only and do not constitute approval.
          </div>
          <p className="text-sm font-medium">{username}</p>
          <button className="flex w-full items-center gap-2 rounded-lg border border-[var(--border)] px-3 py-2 text-sm" onClick={onLogout}>
            <LogOut size={14} />
            Logout
          </button>
        </div>
      </aside>

      <div className="lg:ml-64">
        <header className="hidden items-center justify-between border-b border-[var(--border)] bg-[var(--surface)] px-8 py-4 lg:flex">
          <div>
            <p className="text-xs uppercase tracking-[0.18em] text-[var(--muted)]">Current page</p>
            <h2 className="text-lg font-semibold">{title}</h2>
          </div>
          <div className="flex items-center gap-3">
            <button
              className="rounded-lg border border-[var(--border)] p-2"
              onClick={() => setDark((value) => !value)}
              aria-label={dark ? 'Switch to light mode' : 'Switch to dark mode'}
            >
              {dark ? <Sun size={16} /> : <Moon size={16} />}
            </button>
            <div className="rounded-lg border border-[var(--border)] px-3 py-2 text-sm">{username}</div>
          </div>
        </header>
        <main className="min-h-screen min-w-0 p-4 sm:p-6 lg:p-8">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
