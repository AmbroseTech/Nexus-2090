import { ArrowRight, FileCheck2, GitFork, RotateCcw, ShieldCheck } from 'lucide-react'
import { motion } from 'motion/react'
import { lazy, Suspense, useEffect } from 'react'
import { Link } from 'react-router-dom'

import { AGENTS } from '../components/agents'
import { Logo } from '../components/Logo'
import { useMe } from '../lib/api'

const Scene = lazy(() => import('../components/LandingScene'))

const ROLES: Record<string, string> = {
  commander: 'Plans the mission, assigns work and decides how to recover.',
  oracle: 'Searches real sources and cites them.',
  atlas: 'Turns findings into strategy and architecture.',
  forge: 'Writes code and tests in a sandbox.',
  sentinel: 'Checks permissions and scans produced code.',
  veritas: 'Re-runs tests and rejects claims without evidence.',
  evolve: 'Stores lessons and recalls them for new missions.',
  synapse: 'Routes messages, finds conflicts, writes the final report.',
}
const PROOF = [
  { icon: FileCheck2, title: 'Citations are checked', text: 'A source counts only if it was retrieved during the mission. Veritas looks for the quote in the stored text.' },
  { icon: RotateCcw, title: 'Tests are run twice', text: 'Forge runs its tests. Veritas runs them again on its own and uses only its own result.' },
  { icon: GitFork, title: 'Failures stay visible', text: 'Retries, reassignments and abandoned tasks are recorded and appear in the final report.' },
  { icon: ShieldCheck, title: 'Code runs in isolation', text: 'Generated code has no network, no secrets and no access to the host.' },
]

export default function Landing() {
  const me = useMe()
  const to = me.data ? '/app' : '/login'
  useEffect(() => {
    document.title = 'NEXUS 2090 | The Autonomous Intelligence Operating System'
  }, [])
  return (
    <div className="backdrop min-h-dvh overflow-x-clip">
      <header className="mx-auto flex max-w-7xl items-center justify-between px-5 py-5 sm:px-8">
        <Logo />
        <nav className="flex items-center gap-5 font-medium">
          <a href="#proof" className="text-muted hover:text-text max-sm:hidden">How it is verified</a>
          <Link to={to} className="hover:text-cyan">{me.data ? 'Open NEXUS' : 'Sign in'}</Link>
        </nav>
      </header>
      <main>
        <section className="relative mx-auto grid max-w-7xl items-center px-5 pb-10 sm:px-8 lg:min-h-[calc(100dvh-5.5rem)] lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
          <motion.div initial={{ opacity: 0, y: 18 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.7, ease: [0.16, 1, 0.3, 1] }} className="relative z-10 pt-8 lg:pt-0">
            <p className="mb-4 font-medium text-cyan">The Autonomous Intelligence Operating System</p>
            <h1 className="text-[clamp(2.6rem,6vw,4.6rem)] font-semibold leading-[1.02] tracking-tight">Deploy an intelligent workforce</h1>
            <p className="mt-5 max-w-md text-lg text-muted">Give NEXUS a mission. Eight agents plan it, do the work with real tools, and prove what was actually done.</p>
            <div className="mt-8 flex flex-wrap items-center gap-5">
              <Link to={to} className="inline-flex min-h-12 items-center gap-2 rounded-lg bg-[var(--violet-fill)] px-6 text-base font-semibold text-on-violet transition hover:brightness-115">Launch a mission <ArrowRight size={18} aria-hidden /></Link>
              <a href="#team" className="font-medium underline decoration-line underline-offset-8 hover:decoration-cyan">Meet the agents</a>
            </div>
          </motion.div>
          <div className="h-[340px] sm:h-[460px] lg:-mr-24 lg:h-[640px]" aria-hidden>
            <Suspense fallback={null}><Scene /></Suspense>
          </div>
        </section>
        <section id="team" className="border-y bg-bg/50">
          <div className="mx-auto max-w-7xl px-5 py-20 sm:px-8">
            <h2 className="max-w-xl text-3xl font-semibold tracking-tight sm:text-4xl">One mission, eight specialists</h2>
            <ul className="mt-10 grid gap-x-10 sm:grid-cols-2">
              {Object.entries(AGENTS).map(([id, a]) => (
                <li key={id} className="flex items-baseline gap-4 border-t py-4">
                  <a.icon size={18} aria-hidden className="translate-y-0.5" style={{ color: `color-mix(in srgb, ${a.color} 78%, var(--text))` }} />
                  <span className="w-28 shrink-0 font-display text-lg font-semibold">{a.name}</span>
                  <span className="text-muted">{ROLES[id]}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>
        <section id="proof" className="mx-auto max-w-7xl px-5 py-20 sm:px-8">
          <h2 className="max-w-2xl text-3xl font-semibold tracking-tight sm:text-4xl">Agents claim. Veritas checks.</h2>
          <p className="mt-3 max-w-2xl text-lg text-muted">The agent that verifies a result never produced it and never sees the author's reasoning.</p>
          <div className="mt-12 grid gap-10 md:grid-cols-2">
            {PROOF.map((p) => (
              <div key={p.title} className="flex gap-4">
                <p.icon size={22} className="mt-1 shrink-0 text-emerald" aria-hidden />
                <div>
                  <h3 className="font-display text-xl font-semibold">{p.title}</h3>
                  <p className="mt-1 max-w-md text-muted">{p.text}</p>
                </div>
              </div>
            ))}
          </div>
        </section>
        <section className="border-t">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-6 px-5 py-14 sm:px-8">
            <p className="max-w-xl font-display text-2xl font-semibold">Runs on open models through Ollama. No paid API key is needed.</p>
            <Link to={to} className="inline-flex min-h-12 items-center rounded-lg border border-violet/60 px-6 font-semibold hover:bg-violet/10">Open the command center</Link>
          </div>
        </section>
      </main>
      <footer className="border-t px-5 py-6 text-center text-xs text-muted">NEXUS 2090. Generated content can be wrong; check the verification record.</footer>
    </div>
  )
}
