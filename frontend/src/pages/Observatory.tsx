import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from 'recharts'

import { agentInfo } from '../components/agents'
import { AgentTag } from '../components/AgentTag'
import { EventStream } from '../components/EventStream'
import { Empty, Failure, Loading, Metric, Page, Panel } from '../components/ui'
import { useGet, type ModelCall, type NexusEvent } from '../lib/api'
import { compact, duration, sentence } from '../lib/format'

interface Data {
  models: { provider: string; model: string; calls: number; errors: number; avg_ms: number; p95_ms: number; prompt_tokens: number; completion_tokens: number }[]
  calls: ModelCall[]
  event_counts: Record<string, number>
  incidents: NexusEvent[]
  dead_letters: { id: string; key: string; title: string; error: string; mission_id: string; mission: string; agent: string | null; attempts: number }[]
}
const TIP = { contentStyle: { background: 'var(--solid)', border: '1px solid var(--line)', borderRadius: 8, color: 'var(--text)' }, labelStyle: { color: 'var(--text)' }, itemStyle: { color: 'var(--text)' } }
const AXIS = { stroke: 'var(--muted)', tick: { fill: 'var(--muted)', fontSize: 12 }, tickLine: false }

export default function Observatory() {
  const [hours, setHours] = useState(168)
  const q = useGet<Data>(`/observatory?hours=${hours}`)
  const d = q.data
  const sum = (k: 'calls' | 'errors' | 'prompt_tokens' | 'completion_tokens') => d?.models.reduce((a, m) => a + m[k], 0) ?? 0
  const byAgent = Object.entries((d?.calls ?? []).reduce<Record<string, { tokens: number; seconds: number }>>((o, c) => {
    const r = (o[c.agent] ??= { tokens: 0, seconds: 0 })
    r.tokens += (c.prompt_tokens ?? 0) + (c.completion_tokens ?? 0)
    r.seconds += c.duration_ms / 1000
    return o
  }, {})).map(([a, v]) => ({ name: agentInfo(a).name, ...v })).sort((a, b) => b.tokens - a.tokens)
  const c = d?.event_counts ?? {}
  return (
    <Page title="Execution observatory" intro="Model use, latency, incidents and recovery across your missions." action={<select aria-label="Period" className="field !w-auto" value={hours} onChange={(e) => setHours(+e.target.value)}><option value={24}>Last 24 hours</option><option value={168}>Last 7 days</option><option value={720}>Last 30 days</option></select>}>
      <Failure error={q.error} retry={() => q.refetch()} />
      {q.isPending ? <Loading /> : (
        <div className="space-y-4">
          <div className="panel grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6">
            <Metric label="Model calls" value={sum('calls')} note={`${sum('errors')} errors`} />
            <Metric label="Tokens read" value={compact(sum('prompt_tokens'))} />
            <Metric label="Tokens written" value={compact(sum('completion_tokens'))} />
            <Metric label="Task failures" value={c['task.failed'] ?? 0} />
            <Metric label="Recovery decisions" value={c['recovery.decided'] ?? 0} />
            <Metric label="Actions blocked" value={(c['tool.denied'] ?? 0) + (c['guard.loop'] ?? 0)} note="permissions and loops" />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Tokens by agent, latest 200 calls">
              {byAgent.length ? <div className="h-64" role="img" aria-label={byAgent.map((x) => `${x.name} ${x.tokens} tokens`).join(', ')}><ResponsiveContainer><BarChart data={byAgent} layout="vertical" margin={{ left: 12, right: 12 }}><CartesianGrid stroke="var(--line)" horizontal={false} /><XAxis type="number" {...AXIS} tickFormatter={compact} /><YAxis type="category" dataKey="name" width={84} {...AXIS} /><Tooltip {...TIP} cursor={{ fill: 'var(--line)' }} formatter={(v) => [compact(Number(v)), 'Tokens']} /><Bar dataKey="tokens" fill="var(--violet)" radius={[0, 4, 4, 0]} maxBarSize={20} /></BarChart></ResponsiveContainer></div> : <Empty title="No model calls in this period" />}
            </Panel>
            <Panel title="Latency by size of answer">
              {d?.calls.length ? <div className="h-64" role="img" aria-label="Scatter chart of answer tokens against seconds"><ResponsiveContainer><ScatterChart margin={{ left: 0, right: 12 }}><CartesianGrid stroke="var(--line)" /><XAxis type="number" dataKey="x" name="Tokens written" {...AXIS} /><YAxis type="number" dataKey="y" name="Seconds" unit=" s" {...AXIS} /><Tooltip {...TIP} /><Scatter data={d.calls.filter((x) => x.ok).map((x) => ({ x: x.completion_tokens ?? 0, y: Math.round(x.duration_ms / 100) / 10 }))} fill="var(--cyan)" fillOpacity={0.65} /></ScatterChart></ResponsiveContainer></div> : <Empty title="No model calls in this period" />}
            </Panel>
          </div>
          <Panel title="Models" flush>
            <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Model table">
              <table className="w-full min-w-[640px] text-left">
                <thead className="text-xs text-muted"><tr>{['Model', 'Calls', 'Errors', 'Average', '95th percentile', 'Tokens in', 'Tokens out'].map((h) => <th key={h} className="px-4 py-2 font-medium">{h}</th>)}</tr></thead>
                <tbody className="divide-y border-t tabular-nums">{d?.models.map((m) => <tr key={m.provider + m.model}><td className="px-4 py-2.5 font-mono">{m.provider}/{m.model}</td><td className="px-4">{m.calls}</td><td className="px-4">{m.errors}</td><td className="px-4">{duration(m.avg_ms / 1000)}</td><td className="px-4">{duration(m.p95_ms / 1000)}</td><td className="px-4">{compact(m.prompt_tokens)}</td><td className="px-4">{compact(m.completion_tokens)}</td></tr>)}</tbody>
              </table>
            </div>
          </Panel>
          <div className="grid items-start gap-4 lg:grid-cols-2">
            <Panel title="Incidents and recovery" flush><EventStream events={[...(d?.incidents ?? [])].reverse()} className="max-h-[460px]" empty="Retries, blocked actions and replans are listed here." /></Panel>
            <div className="space-y-4">
              <Panel title="Dead letter queue" flush>
                {d?.dead_letters.length ? <ul className="divide-y">{d.dead_letters.map((t) => <li key={t.id}><Link to={`/app/missions/${t.mission_id}?tab=plan`} className="block px-4 py-3 hover:bg-raised/60"><span className="flex items-center justify-between gap-3 font-medium"><span className="min-w-0 truncate">{t.title}</span><AgentTag id={t.agent} /></span><span className="line-clamp-2 break-words text-muted">{t.error}</span><span className="text-xs text-muted">{t.mission}, {t.attempts} attempts</span></Link></li>)}</ul> : <Empty title="The queue is empty">Tasks that fail every attempt wait here. You can run them again from their mission.</Empty>}
              </Panel>
              <Panel title="Events by type"><ul className="grid gap-x-8 gap-y-1 sm:grid-cols-2">{Object.entries(c).sort((a, b) => b[1] - a[1]).map(([k, n]) => <li key={k} className="flex justify-between"><span className="text-muted">{sentence(k)}</span><span className="tabular-nums">{n}</span></li>)}</ul></Panel>
            </div>
          </div>
        </div>
      )}
    </Page>
  )
}
