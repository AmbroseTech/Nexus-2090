import { Link, useParams } from 'react-router-dom'

import { agentInfo, STATE_TEXT } from '../components/agents'
import { EventStream } from '../components/EventStream'
import { Badge, Empty, Failure, Loading, Metric, Page, Panel, Status } from '../components/ui'
import { currentState, readNetwork } from '../lib/activity'
import { useGet, type Agent, type MemoryItem, type NexusEvent, type Task } from '../lib/api'
import { compact, percent, sentence } from '../lib/format'
import { useLive } from '../lib/live'

interface History { tasks: (Pick<Task, 'id' | 'key' | 'title' | 'status' | 'attempts' | 'capability'> & { mission_id: string; mission: string })[]; events: NexusEvent[]; memories: MemoryItem[] }

export default function AgentPage() {
  const { id = '' } = useParams()
  const { events } = useLive()
  const agents = useGet<Agent[]>('/agents')
  const h = useGet<History>(`/agents/${id}/history`)
  if (agents.isPending) return <Loading />
  const a = agents.data?.find((x) => x.id === id)
  if (!a) return <div className="p-6"><Failure error={agents.error} /><Empty title="Agent not found" action={<Link to="/app/network" className="text-cyan underline">Back to the network</Link>} /></div>
  const s = a.stats
  const state = currentState(readNetwork(events).agents[id])
  const Icon = agentInfo(id).icon
  return (
    <Page title={a.name} intro={a.role} action={<span className="flex items-center gap-2 text-muted"><Icon size={20} style={{ color: agentInfo(id).color }} aria-hidden />{a.title}. {STATE_TEXT[state]}.</span>}>
      {s?.current && (
        <Link to={`/app/missions/${s.current.mission_id}`} className="panel mb-4 block border-cyan/50 px-4 py-3 hover:bg-raised">
          <span className="text-cyan">Working on {s.current.task}</span> {s.current.title} <span className="text-muted">in {s.current.mission}</span>
        </Link>
      )}
      <div className="panel mb-4 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6">
        <Metric label="Tasks completed" value={s?.completed ?? 0} />
        <Metric label="Failed attempts" value={s?.failed ?? 0} />
        <Metric label="Accepted by Veritas" value={percent(s?.accepted ?? 0, s?.reviewed ?? 0)} note={`${s?.reviewed ?? 0} reviews`} />
        <Metric label="Routing reliability" value={a.reliability?.toFixed(2) ?? 'New'} note="Used to assign work" />
        <Metric label="Model calls" value={s?.model_calls ?? 0} note={`${compact(s?.tokens ?? 0)} tokens`} />
        <Metric label="Tool calls" value={s?.tool_calls ?? 0} note={`${s?.tool_errors ?? 0} errors`} />
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-4">
          <Panel title="Assigned tasks" flush>
            {h.isPending ? <Loading /> : h.data?.tasks.length ? (
              <ul>{h.data.tasks.map((t) => (
                <li key={t.id} className="border-b last:border-0"><Link to={`/app/missions/${t.mission_id}`} className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-raised/60"><span className="min-w-0"><span className="block truncate font-medium">{t.title}</span><span className="block truncate text-xs text-muted">{t.mission}{t.attempts > 1 && `, ${t.attempts} attempts`}</span></span><Status value={t.status} /></Link></li>
              ))}</ul>
            ) : <Empty title="No assigned tasks">{Object.keys(a.capabilities).length ? 'Commander has not chosen this agent yet.' : 'This agent supports every mission and is not assigned single tasks.'}</Empty>}
          </Panel>
          <Panel title="Activity" flush><EventStream events={[...(h.data?.events ?? [])].reverse()} className="max-h-[480px]" empty="This agent has not acted yet." /></Panel>
        </div>
        <div className="min-w-0 space-y-4">
          <Panel title="Configuration">
            <dl className="space-y-3">
              <div><dt className="text-xs text-muted">Model</dt><dd className="font-mono">{a.model}</dd></div>
              <div><dt className="mb-1 text-xs text-muted">Skills</dt><dd className="flex flex-wrap gap-1.5">{Object.entries(a.capabilities).map(([c, v]) => <Badge key={c}>{sentence(c)} {v.toFixed(1)}</Badge>)}{!Object.keys(a.capabilities).length && 'Coordination role'}</dd></div>
              <div><dt className="mb-1 text-xs text-muted">Permitted tools</dt><dd className="flex flex-wrap gap-1.5">{a.tools.length ? a.tools.map((t) => <Badge key={t} tone="cyan">{t}</Badge>) : 'None'}</dd></div>
            </dl>
          </Panel>
          <Panel title="Own memories">{h.data?.memories.length ? <ul className="space-y-3">{h.data.memories.map((m) => <li key={m.id}>{m.content}</li>)}</ul> : <p className="text-muted">No memories yet. Evolve writes one when a task needed several attempts.</p>}</Panel>
        </div>
      </div>
    </Page>
  )
}
