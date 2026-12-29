import { Lock, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'

import { useGet, useSend, type Agent, type MissionDetail } from '../../lib/api'
import { sentence } from '../../lib/format'
import { Button, Check, cx, Failure, Field } from '../ui'

const CAPS = ['research', 'strategy', 'analysis', 'architecture', 'engineering', 'security_review', 'documentation', 'synthesis']
interface Row { key: string; title: string; description: string; capability: string; depends_on: string[]; criteria: string; mode: 'solo' | 'debate'; priority: number; agent: string; locked: boolean }

export function PlanEditor({ m, onDone }: { m: MissionDetail; onDone: () => void }) {
  const agents = useGet<Agent[]>('/agents')
  const [rows, setRows] = useState<Row[]>(() => m.tasks.map((t) => ({
    key: t.key, title: t.title, description: t.description, capability: t.capability, depends_on: t.depends_on, criteria: t.acceptance.join('\n'), mode: t.mode, priority: t.priority,
    agent: t.pinned_agent ?? '', locked: t.attempts > 0 || !['PENDING', 'READY', 'BLOCKED'].includes(t.status),
  })))
  const send = useSend<unknown, void>(`/missions/${m.id}/plan`, 'PUT', [['missions', m.id]], () => ({
    tasks: rows.map((r) => ({ key: r.key, title: r.title.slice(0, 160), description: r.description, capability: r.capability, depends_on: r.depends_on, mode: r.mode, priority: r.priority, agent: r.agent || null, acceptance_criteria: r.criteria.split('\n').map((c) => c.trim()).filter(Boolean).slice(0, 6) })),
  }))
  const set = (key: string, p: Partial<Row>) => setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...p } : r)))
  const drop = (key: string) => setRows((rs) => rs.filter((r) => r.key !== key).map((r) => ({ ...r, depends_on: r.depends_on.filter((d) => d !== key) })))
  const add = () => setRows((rs) => [...rs, { key: `T${Math.max(0, ...rs.map((r) => +r.key.slice(1))) + 1}`, title: '', description: '', capability: 'research', depends_on: [], criteria: '', mode: 'solo', priority: 5, agent: '', locked: false }])
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); send.mutate(undefined, { onSuccess: onDone }) }}>
      <p className="text-muted">Tasks that already started are locked. Everything else can be changed, reordered by dependency, or removed.</p>
      {rows.map((r) => (
        <fieldset key={r.key} disabled={r.locked} className={cx('space-y-3 rounded-xl border p-4', r.locked && 'opacity-60')}>
          <legend className="flex items-center gap-2 px-2 font-mono font-semibold">{r.key}{r.locked && <Lock size={13} aria-label="Locked" />}</legend>
          <div className="grid gap-3 sm:grid-cols-[1fr_170px_170px]">
            <Field label="Title">{(id) => <input id={id} className="field" required minLength={3} value={r.title} onChange={(e) => set(r.key, { title: e.target.value })} />}</Field>
            <Field label="Skill">{(id) => <select id={id} className="field" value={r.capability} onChange={(e) => set(r.key, { capability: e.target.value })}>{CAPS.map((c) => <option key={c} value={c}>{sentence(c)}</option>)}</select>}</Field>
            <Field label="Agent">{(id) => <select id={id} className="field" value={r.agent} onChange={(e) => set(r.key, { agent: e.target.value })}><option value="">Automatic</option>{agents.data?.filter((a) => Object.keys(a.capabilities).length).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select>}</Field>
          </div>
          <Field label="What to do">{(id) => <textarea id={id} className="field" rows={2} required minLength={10} value={r.description} onChange={(e) => set(r.key, { description: e.target.value })} />}</Field>
          <Field label="Acceptance criteria" hint="One per line. Veritas checks each of them.">{(id) => <textarea id={id} className="field" rows={2} required value={r.criteria} onChange={(e) => set(r.key, { criteria: e.target.value })} />}</Field>
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <span className="font-medium">Waits for</span>
            {rows.filter((o) => o.key !== r.key).map((o) => <label key={o.key} className="flex items-center gap-1.5 font-mono"><input type="checkbox" checked={r.depends_on.includes(o.key)} onChange={(e) => set(r.key, { depends_on: e.target.checked ? [...r.depends_on, o.key] : r.depends_on.filter((d) => d !== o.key) })} className="size-4 accent-[var(--violet-fill)]" />{o.key}</label>)}
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Check checked={r.mode === 'debate'} onChange={(v) => set(r.key, { mode: v ? 'debate' : 'solo' })} label="Debate" hint="Several agents answer independently." />
            {!r.locked && <Button variant="danger" onClick={() => drop(r.key)}><Trash2 size={15} aria-hidden />Remove {r.key}</Button>}
          </div>
        </fieldset>
      ))}
      <Failure error={send.error} />
      <div className="flex flex-wrap justify-between gap-2"><Button onClick={add}><Plus size={15} aria-hidden />Add task</Button><Button type="submit" variant="primary" busy={send.isPending} disabled={!rows.length}>Save plan</Button></div>
    </form>
  )
}
