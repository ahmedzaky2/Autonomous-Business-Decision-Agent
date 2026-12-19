import { NavLink, Outlet } from 'react-router-dom'
import { ClipboardList, LayoutDashboard, PlusCircle } from 'lucide-react'

const links = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/evaluations/new', label: 'New Evaluation', icon: PlusCircle },
  { to: '/tasks/new', label: 'New Task', icon: PlusCircle },
]

export default function Layout() {
  return (
    <div className="min-h-screen bg-[#f4f7fb] text-slate-900">
      <header className="sticky top-0 z-20 border-b border-white/10 bg-[#0f2744] px-4 py-3 text-white lg:hidden">
        <div className="flex items-center justify-between gap-3">
          <div className="min-w-0">
            <p className="text-[10px] uppercase tracking-[0.2em] text-sky-200">Decision Support</p>
            <p className="truncate text-sm font-semibold">Autonomous Business Decision Agent</p>
          </div>
          <nav className="flex shrink-0 gap-1">
            {links.map((link) => (
              <NavLink
                key={link.to}
                to={link.to}
                className={({ isActive }) =>
                  `rounded-lg px-2.5 py-1.5 text-xs ${isActive ? 'bg-white/15' : 'hover:bg-white/10'}`
                }
              >
                {link.label}
              </NavLink>
            ))}
          </nav>
        </div>
      </header>

      <aside className="fixed inset-y-0 left-0 hidden w-64 bg-[#0f2744] p-6 text-white lg:block">
        <div className="mb-8">
          <p className="text-xs uppercase tracking-[0.2em] text-sky-200">Decision Support</p>
          <h1 className="mt-2 text-xl font-semibold leading-tight">Autonomous Business Decision Agent</h1>
        </div>
        <nav className="space-y-2">
          {links.map((link) => (
            <NavLink
              key={link.to}
              to={link.to}
              className={({ isActive }) =>
                `flex items-center gap-2 rounded-lg px-3 py-2 text-sm ${isActive ? 'bg-white/15' : 'hover:bg-white/10'}`
              }
            >
              <link.icon size={16} />
              {link.label}
            </NavLink>
          ))}
        </nav>
        <div className="absolute bottom-6 left-6 right-6 rounded-lg bg-white/10 p-3 text-xs text-sky-100">
          <ClipboardList size={14} className="mb-2" />
          Recommendations are decision support only and do not constitute procurement approval.
        </div>
      </aside>

      <main className="min-h-screen min-w-0 p-4 sm:p-6 lg:ml-64 lg:p-8">
        <Outlet />
      </main>
    </div>
  )
}
