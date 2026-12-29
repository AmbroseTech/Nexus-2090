import { useState } from 'react'
import { Link } from 'react-router-dom'

import { AgentNetwork } from '../components/AgentNetwork'
import { agentInfo, STATE_COLOR, STATE_TEXT } from '../components/agents'
import { AgentTag } from '../components/AgentTag'
import { EventStream } from '../components/EventStream'
import { Failure, Loading, Page, Panel } from '../components/ui'
import { currentState, readNetwork } from '../lib/activity'
import { useGet, type Agent } from '../lib/api'
import { percent } from '../lib/format'
import { useLive } from '../lib/live'

export default function NetworkPage() {
  const { events } = useLive()
  const agents = useGet<Agent[]>('/agents')
  const [sel, setSel] = useState<string>('commander')
  const net = readNetwork(events)
  const a = agents.data?.find((x) => x.id === sel)
  const act = net.agents[sel]
  const state = currentState(act)
  const extra = agents.data?.filter((x) => !x.builtin).map((x) => x.id) ?? []
  const peers = Object.entries(net.links).filter(([k]) => k.split('|').includes(sel)).map(([k, n]) => [k.split('|').find((x) => x !== sel) ?? sel, n] as const)
  return (
    <Page title="Agent network" intro="Lines are messages agents really exchanged in recent missions. Select an agent to inspect it.">
      <Failure error={agents.error} retry={() => agents.refetch()} />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="panel h-[440px] overflow-hidden sm:h-[600px]"><AgentNetwork events={events} extra={extra} selected={sel} onSelect={setSel} /></div>
        <Panel title={<AgentTag id={sel} size={18} />} action={<Link to={`/app/agents/${sel}`} className="text-cyan hover:underline">Full profile</Link>}>
          {agents.isPending ? <Loading /> : a && (
            <div className="space-y-4">
              <p className="text-muted">{a.role}</p>
              <p className="flex items-center gap-2 font-medium"><span className="size-2 rounded-full" style={{ background: STATE_COLOR[state] }} aria-hidden />{STATE_TEXT[state]}</p>
              {act && <p className="break-words text-muted">Last activity: {act.text}</p>}
              <dl className="grid grid-cols-2 gap-3">
                <div><dt className="text-xs text-muted">Tasks completed</dt><dd className="font-display text-xl font-semibold">{a.stats?.completed ?? 0}</dd></div>
                <div><dt className="text-xs text-muted">Accepted work</dt><dd className="font-display text-xl font-semibold">{percent(a.stats?.accepted ?? 0, a.stats?.reviewed ?? 0)}</dd></div>
              </dl>
              <div>
                <h3 className="mb-1.5 text-sm font-semibold">Recent message partners</h3>
                {peers.length ? <ul className="space-y-1">{peers.map(([p, n]) => <li key={p} className="flex justify-between"><button type="button" className="hover:text-cyan" onClick={() => setSel(p)}>{agentInfo(p).name}</button><span className="tabular-nums text-muted">{n}</span></li>)}</ul> : <p className="text-muted">None in recent events</p>}
              </div>
            </div>
          )}
        </Panel>
      </div>
      <Panel title="Network activity" flush className="mt-4"><EventStream events={events.filter((e) => e.type === 'message.sent' || e.agent === sel)} className="max-h-96" /></Panel>
    </Page>
  )
}
