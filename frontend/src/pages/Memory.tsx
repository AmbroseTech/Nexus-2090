import { Trash2 } from 'lucide-react'
import { useDeferredValue, useState } from 'react'
import { Link } from 'react-router-dom'

import { AgentTag } from '../components/AgentTag'
import { Badge, Button, cx, Empty, Failure, Field, Loading, Page, Panel } from '../components/ui'
import { useGet, useSend, type MemoryItem } from '../lib/api'
import { day, sentence } from '../lib/format'

const LAYERS: Record<string, string> = {
  knowledge: 'Claims that were checked against a source', lesson: 'Failures and what resolved them', mission: 'How earlier missions were organised', agent: 'Private notes of single agents', preference: 'Rules you gave the team',
}

export default function MemoryPage() {
  const [layer, setLayer] = useState('')
  const [text, setText] = useState('')
  const [add, setAdd] = useState({ layer: 'preference', content: '' })
  const term = useDeferredValue(text.trim())
  const q = useGet<{ counts: Record<string, number>; items: MemoryItem[]; method: string | null }>(`/memory?${new URLSearchParams({ ...(layer && { layer }), ...(term.length > 1 && { q: term }) })}`)
  const save = useSend<unknown, void>('/memory', 'POST', [['memory']], () => add)
  const del = useSend<unknown, string>((id) => `/memory/${id}`, 'DELETE', [['memory']], () => undefined)
  return (
    <Page title="Memory center" intro="What the team remembers between missions. Commander recalls relevant entries before it plans.">
      <div className="grid items-start gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Panel title="Layers" flush>
            <div className="p-2">
              {[['', 'Everything'], ...Object.keys(LAYERS).map((l) => [l, sentence(l)])].map(([k, label]) => (
                <button key={k} type="button" aria-pressed={layer === k} onClick={() => setLayer(k)} className={cx('block w-full rounded-lg px-3 py-2 text-left', layer === k ? 'bg-violet/14' : 'hover:bg-raised/60')}>
                  <span className="flex justify-between font-medium"><span>{label}</span><span className="tabular-nums text-muted">{k ? (q.data?.counts[k] ?? 0) : Object.values(q.data?.counts ?? {}).reduce((a, b) => a + b, 0)}</span></span>
                  {k && <span className="text-xs text-muted">{LAYERS[k]}</span>}
                </button>
              ))}
            </div>
          </Panel>
          <Panel title="Teach the team">
            <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined, { onSuccess: () => setAdd({ ...add, content: '' }) }) }}>
              <Field label="Layer">{(id) => <select id={id} className="field" value={add.layer} onChange={(e) => setAdd({ ...add, layer: e.target.value })}>{['preference', 'knowledge', 'lesson'].map((l) => <option key={l} value={l}>{sentence(l)}</option>)}</select>}</Field>
              <Field label="What to remember">{(id) => <textarea id={id} className="field" rows={3} required minLength={5} maxLength={2000} value={add.content} onChange={(e) => setAdd({ ...add, content: e.target.value })} />}</Field>
              <Failure error={save.error} />
              <Button type="submit" busy={save.isPending}>Save memory</Button>
            </form>
          </Panel>
        </div>
        <div className="min-w-0 space-y-3">
          <input type="search" aria-label="Search memories" placeholder="Search by meaning" className="field" value={text} onChange={(e) => setText(e.target.value)} />
          {q.data?.method && <p className="text-xs text-muted">Search method: {q.data.method}</p>}
          <Failure error={q.error ?? del.error} />
          <Panel flush>
            {q.isPending ? <Loading /> : q.data?.items.length ? (
              <ul className="divide-y">{q.data.items.map((m) => (
                <li key={m.id} className="flex gap-3 px-4 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-muted"><Badge tone="violet">{sentence(m.layer)}</Badge>{m.agent && <AgentTag id={m.agent} size={13} />}{m.similarity != null && <span>{Math.round(m.similarity * 100)}% similar</span>}{m.created_at && <span>{day(m.created_at)}</span>}{!!m.uses && <span>recalled {m.uses} times</span>}{m.mission_id && <Link className="text-cyan hover:underline" to={`/app/missions/${m.mission_id}`}>Origin mission</Link>}</div>
                    <p className="break-words">{m.content}</p>
                  </div>
                  <button type="button" aria-label="Forget this memory" className="grid size-9 shrink-0 place-items-center rounded-lg text-muted hover:bg-raised hover:text-red" onClick={() => del.mutate(m.id)}><Trash2 size={15} /></button>
                </li>
              ))}</ul>
            ) : <Empty title={term ? 'Nothing similar was found' : 'No memories yet'}>{term ? 'Try other words.' : 'Evolve writes memories when a mission ends.'}</Empty>}
          </Panel>
        </div>
      </div>
    </Page>
  )
}
