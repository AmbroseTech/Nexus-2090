import {
  Activity, Archive, Bot, Brain, FlaskConical, LayoutDashboard, LogOut, Menu, Moon, Network, Settings, Sun, Target, Wrench, X,
} from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom'

import { api, client, useGet, type User } from '../lib/api'
import { useLive } from '../lib/live'
import { useTheme } from '../lib/theme'
import { Logo } from './Logo'
import { cx } from './ui'

const NAV = [
  { to: '/app', label: 'Overview', icon: LayoutDashboard, end: true },
  { to: '/app/missions', label: 'Mission control', icon: Target },
  { to: '/app/network', label: 'Agent network', icon: Network },
  { to: '/app/marketplace', label: 'Agent marketplace', icon: Bot },
  { to: '/app/memory', label: 'Memory center', icon: Brain },
  { to: '/app/tools', label: 'Tool registry', icon: Wrench },
  { to: '/app/observatory', label: 'Observatory', icon: Activity },
  { to: '/app/verification', label: 'Verification lab', icon: FlaskConical },
  { to: '/app/archives', label: 'Mission archives', icon: Archive },
  { to: '/app/settings', label: 'Settings', icon: Settings },
]

interface Health { status: string; database: boolean; models: boolean; sandbox: boolean }

function SystemLine() {
  const { link } = useLive()
  const h = useGet<Health>('/health', 30_000)
  const bad = h.error ? 'Backend unreachable' : !h.data ? 'Checking systems' : !h.data.models ? 'No model available' : !h.data.sandbox ? 'Sandbox offline' : link === 'lost' ? 'Reconnecting' : null
  return (
    <Link to="/app/settings" className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-xs text-muted hover:text-text">
      <span className={cx('size-2 rounded-full', bad ? 'bg-amber' : 'bg-emerald')} aria-hidden />
      <span role="status">{bad ?? 'All systems operational'}</span>
    </Link>
  )
}

export function Shell({ user, children }: { user: User; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const { theme, toggle } = useTheme()
  const go = useNavigate()
  const { pathname } = useLocation()
  useEffect(() => {
    setOpen(false)
    scrollTo(0, 0)
  }, [pathname])
  const signOut = async () => {
    await api('/auth/logout', 'POST').catch(() => {})
    client.clear()
    client.setQueryData(['me'], null)
    go('/')
  }
  return (
    <div className="backdrop min-h-dvh">
      <a href="#main" className="sr-only z-50 focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:rounded-lg focus:bg-[var(--solid)] focus:p-3">Skip to content</a>
      <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b bg-bg/85 px-4 backdrop-blur-lg lg:hidden">
        <Link to="/app"><Logo /></Link>
        <button type="button" aria-label={open ? 'Close menu' : 'Open menu'} aria-expanded={open} aria-controls="nav" onClick={() => setOpen(!open)} className="grid size-11 place-items-center">
          {open ? <X size={20} /> : <Menu size={20} />}
        </button>
      </header>
      <aside
        id="nav"
        className={cx('fixed inset-y-0 left-0 z-20 w-60 flex-col border-r bg-[var(--solid)]/95 pt-14 backdrop-blur-xl lg:flex lg:bg-bg/60 lg:pt-0', open ? 'flex max-lg:w-full' : 'hidden')}
      >
        <Link to="/app" className="hidden h-16 items-center px-5 lg:flex"><Logo /></Link>
        <nav aria-label="Main" className="flex-1 space-y-0.5 overflow-y-auto px-3 py-3">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              className={({ isActive }) => cx('flex min-h-10 items-center gap-3 rounded-lg px-3 font-medium transition-colors', isActive ? 'bg-violet/14 text-text shadow-[inset_0_0_0_1px_color-mix(in_srgb,var(--violet)_38%,transparent)]' : 'text-muted hover:bg-raised/70 hover:text-text')}
            >
              <n.icon size={17} aria-hidden />
              {n.label}
            </NavLink>
          ))}
        </nav>
        <div className="space-y-1 border-t p-3">
          <SystemLine />
          <div className="flex items-center gap-1">
            <div className="min-w-0 flex-1 px-2">
              <div className="truncate font-medium">{user.name}</div>
              <div className="truncate text-xs capitalize text-muted">{user.role}</div>
            </div>
            <button type="button" onClick={toggle} aria-label={`Use ${theme === 'dark' ? 'light' : 'dark'} theme`} className="grid size-9 place-items-center rounded-lg hover:bg-raised">{theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}</button>
            <button type="button" onClick={signOut} aria-label="Sign out" className="grid size-9 place-items-center rounded-lg hover:bg-raised"><LogOut size={16} /></button>
          </div>
        </div>
      </aside>
      <main id="main" className="min-w-0 lg:pl-60">{children}</main>
    </div>
  )
}
