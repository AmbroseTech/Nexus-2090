import { useState } from 'react'

import { useGet, type Task, type Trace } from '../../lib/api'
import { clock, compact, duration, sentence } from '../../lib/format'
import { AgentTag } from '../AgentTag'
import { Empty, Failure, Json, Loading, Panel, Status, Tabs } from '../ui'

type Kind = 'tools' | 'models' | 'messages'
export function TraceView({ id, tasks }: { id: string; tasks: Task[] }) {
  const q = useGet<Trace>(`/missions/${id}/trace`)
  const [kind, setKind] = useState<Kind>('tools')
  const [task, setTask] = useState('')
  if (q.isPending) return <Loading />
  if (!q.data) return <Failure error={q.error} retry={() => q.refetch()} />
  const key = (t: string | null) => tasks.find((x) => x.id === t)?.key ?? 'Mission'
  const f = <T extends { task_id: string | null }>(x: T[]) => (task ? x.filter((r) => r.task_id === task) : x)
  const { tool_calls, model_calls, messages } = q.data
  const row = 'flex cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5 hover:bg-raised/60'
  return (
    <Panel flush>
      <div className="flex flex-wrap items-end justify-between gap-3 px-2 pt-1">
        <Tabs<Kind> label="Trace type" value={kind} onChange={setKind} items={[{ id: 'tools', label: 'Tool calls', count: tool_calls.length }, { id: 'models', label: 'Model calls', count: model_calls.length }, { id: 'messages', label: 'Agent messages', count: messages.length }]} />
        <select aria-label="Filter by task" className="field mb-2 w-auto" value={task} onChange={(e) => setTask(e.target.value)}><option value="">All tasks</option>{tasks.map((t) => <option key={t.id} value={t.id}>{t.key} {t.title.slice(0, 40)}</option>)}</select>
      </div>
      <div className="divide-y border-t">
        {kind === 'tools' && f(tool_calls).map((c) => (
          <details key={c.id}>
            <summary className={row}><Status value={c.status} /><span className="font-mono">{c.tool}</span><AgentTag id={c.agent} /><span className="text-muted">{key(c.task_id)}</span><span className="ml-auto tabular-nums text-muted">{duration(c.duration_ms / 1000)}</span><time className="font-mono text-xs text-muted">{clock(c.created_at)}</time></summary>
            <div className="grid gap-3 px-4 pb-4 lg:grid-cols-2"><div className="min-w-0"><h3 className="mb-1 text-xs text-muted">Input</h3><Json value={c.args} /></div><div className="min-w-0"><h3 className="mb-1 text-xs text-muted">{c.error ? 'Error' : 'Output'}</h3><Json value={c.error ?? c.output} /></div></div>
          </details>
        ))}
        {kind === 'models' && f(model_calls).map((c) => (
          <div key={c.id} className={row.replace('cursor-pointer ', '')}>
            <Status value={c.ok ? 'ok' : 'error'} /><AgentTag id={c.agent} /><span>{sentence(c.purpose)}</span><span className="font-mono text-muted">{c.provider}/{c.model}</span><span className="text-muted">{key(c.task_id)}</span>
            <span className="ml-auto tabular-nums text-muted">{c.ok ? `${compact(c.prompt_tokens ?? 0)} in, ${compact(c.completion_tokens ?? 0)} out` : c.error}</span><span className="tabular-nums text-muted">{duration(c.duration_ms / 1000)}</span><time className="font-mono text-xs text-muted">{clock(c.created_at)}</time>
          </div>
        ))}
        {kind === 'messages' && f(messages).map((c) => (
          <details key={c.id}>
            <summary className={row}><AgentTag id={c.sender} /><span className="text-muted">sent {c.kind} to</span><AgentTag id={c.recipient} /><span className="text-muted">{key(c.task_id)}</span><time className="ml-auto font-mono text-xs text-muted">{clock(c.created_at)}</time></summary>
            <div className="px-4 pb-4"><Json value={c.body} /></div>
          </details>
        ))}
      </div>
      {!{ tools: f(tool_calls), models: f(model_calls), messages: f(messages) }[kind].length && <Empty title="Nothing recorded yet" />}
    </Panel>
  )
}
