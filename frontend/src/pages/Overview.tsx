import { Expand } from 'lucide-react'
import { useEffect } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { AgentNetwork } from '../components/AgentNetwork'
import { Composer } from '../components/Composer'
import { EventStream } from '../components/EventStream'
import { TaskGraph } from '../components/TaskGraph'
import { Empty, Failure, Loading, Metric, Panel, Status } from '../components/ui'
import { useGet, type MissionDetail, type Overview, type SystemInfo } from '../lib/api'
import { duration, percent } from '../lib/format'
import { useLive } from '../lib/live'

function Meter({ label, value, detail }: { label: string; value: number; detail: string }) {
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs"><span className="text-muted">{label}</span><span className="tabular-nums">{detail}</span></div>
      <div role="meter" aria-label={label} aria-valuenow={Math.round(value)} aria-valuemin={0} aria-valuemax={100} className="h-1.5 overflow-hidden rounded-full bg-line">
        <div className="h-full rounded-full bg-cyan transition-[width] duration-700" style={{ width: `${Math.min(100, value)}%` }} />
      </div>
    </div>
  )
}

export default function OverviewPage() {
  const go = useNavigate()
  const { events } = useLive()
  const o = useGet<Overview>('/overview')
  const sys = useGet<SystemInfo>('/system', 10_000)
  const current = o.data?.active[0]
  const m = useGet<MissionDetail>(current ? `/missions/${current.id}` : null)
  useEffect(() => {
    document.title = 'Overview | NEXUS 2090'
  }, [])
  const n = o.data?.missions ?? {}
  const total = Object.values(n).reduce((a, b) => a + b, 0)
  const running = (n.RUNNING ?? 0) + (n.PLANNING ?? 0) + (n.QUEUED ?? 0)
  const r = sys.data?.resources
  return (
    <div className="mx-auto w-full max-w-[1700px] space-y-4 p-4 lg:p-5">
      <h1 className="sr-only">Overview</h1>
      <Failure error={o.error} retry={() => o.refetch()} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <section aria-label="Command area" className="relative flex min-w-0 flex-col overflow-hidden rounded-2xl border bg-[radial-gradient(ellipse_at_50%_30%,color-mix(in_srgb,var(--violet)_16%,transparent),transparent_65%)]">
          <div className="absolute inset-x-0 top-0 z-10 flex items-start justify-between gap-4 p-4 sm:p-5">
            <div className="min-w-0">
              {current ? (
                <Link to={`/app/missions/${current.id}`} className="group block">
                  <span className="mb-1 flex items-center gap-2"><Status value={current.status} />{current.active_seconds > 0 && <span className="text-xs tabular-nums text-muted">{duration(current.active_seconds)} active</span>}</span>
                  <span className="line-clamp-2 max-w-lg font-display text-xl font-semibold group-hover:text-cyan">{current.title}</span>
                </Link>
              ) : (
                <div><div className="font-display text-xl font-semibold">The team is standing by</div><div className="text-muted">Launch a mission to put the agents to work.</div></div>
              )}
            </div>
            <Link to="/app/network" aria-label="Open the agent network" className="grid size-10 shrink-0 place-items-center rounded-lg border bg-raised/60 hover:border-violet/60"><Expand size={16} /></Link>
          </div>
          <div className="h-[420px] pt-14 sm:h-[500px]"><AgentNetwork events={events} onSelect={(id) => go(`/app/agents/${id}`)} /></div>
          <div className="relative border-t bg-[var(--surface)] p-4 backdrop-blur-xl sm:p-5"><Composer /></div>
        </section>
        <div className="flex min-w-0 flex-col gap-4">
          <Panel title="Recent events" flush className="flex min-h-0 flex-1 flex-col">
            <EventStream events={events} className="h-[420px] xl:h-[560px]" empty="Launch a mission and every step the agents take is listed here." />
          </Panel>
          <Panel title="Resources">
            {r ? (
              <div className="space-y-3">
                <Meter label="Processor" value={r.cpu_percent} detail={`${Math.round(r.cpu_percent)}% of ${r.cpu_count} cores`} />
                <Meter label="Memory" value={r.memory_percent} detail={`${Math.round(r.memory_percent)}%`} />
                <p className="text-xs text-muted">Loaded models: {sys.data?.loaded.map((x) => x.name).join(', ') || 'none'}</p>
              </div>
            ) : <Loading rows={2} />}
          </Panel>
        </div>
      </div>
      <section aria-label="Metrics" className="panel grid grid-cols-2 divide-line max-sm:divide-y sm:grid-cols-5 sm:divide-x">
        <Metric label="Missions" value={total} note={`${running} running now`} />
        <Metric label="Fully verified" value={n.COMPLETED ?? 0} note={`${n.PARTIAL ?? 0} partial, ${n.FAILED ?? 0} failed`} />
        <Metric label="Tasks completed" value={o.data?.tasks.COMPLETED ?? 0} note={`${o.data?.tasks.FAILED ?? 0} in the dead letter queue`} />
        <Metric label="Accepted by Veritas" value={percent(o.data?.verification.accepted ?? 0, o.data?.verification.total ?? 0)} note={`of ${o.data?.verification.total ?? 0} reviews`} />
        <Metric label="Recovered tasks" value={percent(o.data?.recovery.recovered ?? 0, o.data?.recovery.disrupted ?? 0)} note={`of ${o.data?.recovery.disrupted ?? 0} disrupted`} />
      </section>
      <Panel title={current ? 'Current task graph' : 'Task graph'} flush action={current && <Link className="text-cyan hover:underline" to={`/app/missions/${current.id}`}>Open mission</Link>}>
        {m.data?.tasks.length ? <div className="h-[340px]"><TaskGraph tasks={m.data.tasks} onSelect={() => go(`/app/missions/${current!.id}`)} /></div>
          : <Empty title={current ? 'Commander is planning' : 'No mission is running'}>{current ? 'The dependency graph appears when the plan is ready.' : 'The dependency graph of a running mission is shown here.'}</Empty>}
      </Panel>
    </div>
  )
}
