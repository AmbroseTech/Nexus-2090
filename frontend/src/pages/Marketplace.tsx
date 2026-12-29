import { FlaskConical, Pencil, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { Badge, Button, Check, Dialog, Empty, Failure, Field, Loading, Page, Status } from '../components/ui'
import { useGet, useSend, type CustomAgent, type Mission } from '../lib/api'
import { sentence } from '../lib/format'

interface Market { agents: CustomAgent[]; capabilities: Record<string, string>; tools: string[] }
const BLANK = { name: '', role: '', instructions: '', capabilities: [] as string[], tools: [] as string[], model: '' }
const REFRESH = [['marketplace'], ['agents']]

function Editor({ market, agent, onDone }: { market: Market; agent: CustomAgent | null; onDone: () => void }) {
  const [f, setF] = useState(agent ? { ...BLANK, ...agent, model: agent.model ?? '' } : BLANK)
  const save = useSend<unknown, void>(agent ? `/marketplace/${agent.id}` : '/marketplace', agent ? 'PUT' : 'POST', REFRESH, () => ({
    name: f.name, role: f.role, instructions: f.instructions, capabilities: f.capabilities, tools: f.tools, model: f.model || null,
  }))
  const flip = (k: 'capabilities' | 'tools', v: string) => setF({ ...f, [k]: f[k].includes(v) ? f[k].filter((x) => x !== v) : [...f[k], v] })
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined, { onSuccess: onDone }) }}>
      <Field label="Name">{(id) => <input id={id} className="field" required minLength={2} maxLength={40} pattern="[A-Za-z][A-Za-z0-9 ]+" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Pricing analyst" />}</Field>
      <Field label="Role">{(id) => <input id={id} className="field" required minLength={5} maxLength={200} value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })} placeholder="Recommends prices from competitor evidence" />}</Field>
      <Field label="Instructions" hint="Tell the agent how to work and what to avoid.">{(id) => <textarea id={id} className="field" rows={4} required minLength={20} maxLength={2000} value={f.instructions} onChange={(e) => setF({ ...f, instructions: e.target.value })} />}</Field>
      <fieldset>
        <legend className="mb-2 font-medium">Skills (1 to 4)</legend>
        <div className="grid gap-2 sm:grid-cols-2">{Object.entries(market.capabilities).map(([k, v]) => <Check key={k} label={sentence(k)} hint={v} checked={f.capabilities.includes(k)} onChange={() => flip('capabilities', k)} />)}</div>
      </fieldset>
      <fieldset>
        <legend className="mb-2 font-medium">Permitted tools</legend>
        <div className="grid gap-2 font-mono text-sm sm:grid-cols-3">{market.tools.map((t) => <Check key={t} label={t} checked={f.tools.includes(t)} onChange={() => flip('tools', t)} />)}</div>
      </fieldset>
      <Field label="Model (optional)" hint="An installed Ollama model. Leave empty for the default.">{(id) => <input id={id} className="field" maxLength={120} value={f.model} onChange={(e) => setF({ ...f, model: e.target.value })} />}</Field>
      <Failure error={save.error} />
      <div className="flex justify-end"><Button type="submit" variant="primary" busy={save.isPending} disabled={!f.capabilities.length || f.capabilities.length > 4}>{agent ? 'Save changes' : 'Create agent'}</Button></div>
    </form>
  )
}

function Card({ a, onEdit }: { a: CustomAgent; onEdit: () => void }) {
  const go = useNavigate()
  const [trial, setTrial] = useState(false)
  const [prompt, setPrompt] = useState('')
  const pub = useSend<unknown, { enabled: boolean; shared: boolean }>(`/marketplace/${a.id}/publish`, 'PUT', REFRESH)
  const del = useSend<unknown, void>(`/marketplace/${a.id}`, 'DELETE', REFRESH)
  const test = useSend<Mission, void>(`/marketplace/${a.id}/test`, 'POST', [['missions']], () => ({ prompt }))
  return (
    <article className="panel flex flex-col gap-3 p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0"><h2 className="text-lg font-semibold">{a.name}</h2><p className="text-muted">{a.role}</p></div>
        <Badge tone={a.enabled ? 'emerald' : 'muted'}>{a.enabled ? (a.shared ? 'Active, shared' : 'Active') : 'Draft'}</Badge>
      </div>
      <div className="flex flex-wrap gap-1.5">{a.capabilities.map((c) => <Badge key={c} tone="violet">{sentence(c)}</Badge>)}{a.tools.map((t) => <Badge key={t}>{t}</Badge>)}</div>
      <div className="text-muted">
        {a.last_test.at ? <span className="flex flex-wrap items-center gap-2">Last test <Status value={a.last_test.passed ? 'ACCEPTED' : 'REJECTED'} />{a.mine && <Link className="text-cyan hover:underline" to={`/app/missions/${a.last_test.mission_id}`}>See the evidence</Link>}</span> : 'Not tested yet. An agent joins missions only after Veritas accepts a test.'}
      </div>
      <Failure error={pub.error ?? del.error} />
      {a.mine ? (
        <div className="mt-auto flex flex-wrap gap-2 border-t pt-3">
          <Button onClick={() => setTrial(true)}><FlaskConical size={15} aria-hidden />Test</Button>
          <Button variant={a.enabled ? 'ghost' : 'primary'} disabled={!a.enabled && !a.last_test.passed} busy={pub.isPending} onClick={() => pub.mutate({ enabled: !a.enabled, shared: false })}>{a.enabled ? 'Deactivate' : 'Activate'}</Button>
          {a.enabled && <Button busy={pub.isPending} onClick={() => pub.mutate({ enabled: true, shared: !a.shared })}>{a.shared ? 'Stop sharing' : 'Share'}</Button>}
          <Button aria-label={`Edit ${a.name}`} onClick={onEdit}><Pencil size={15} /></Button>
          <Button variant="danger" aria-label={`Delete ${a.name}`} busy={del.isPending} onClick={() => confirm(`Delete ${a.name}?`) && del.mutate()}><Trash2 size={15} /></Button>
        </div>
      ) : <p className="mt-auto border-t pt-3 text-muted">Shared by another user. Commander can assign it to your missions.</p>}
      <Dialog open={trial} onClose={() => setTrial(false)} title={`Test ${a.name}`}>
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); test.mutate(undefined, { onSuccess: (m) => go(`/app/missions/${m.id}`) }) }}>
          <Field label="Test task" hint="Runs as a real mission with one task. Veritas decides whether it passes.">{(id) => <textarea id={id} className="field" rows={4} required minLength={10} maxLength={1500} value={prompt} onChange={(e) => setPrompt(e.target.value)} />}</Field>
          <Failure error={test.error} />
          <Button type="submit" variant="primary" busy={test.isPending}>Run test</Button>
        </form>
      </Dialog>
    </article>
  )
}

export default function Marketplace() {
  const q = useGet<Market>('/marketplace')
  const [edit, setEdit] = useState<CustomAgent | 'new' | null>(null)
  return (
    <Page title="Agent marketplace" intro="Create specialists, test them on real work and let Commander assign them." action={<Button variant="primary" onClick={() => setEdit('new')} disabled={!q.data}><Plus size={16} aria-hidden />New agent</Button>}>
      <Failure error={q.error} retry={() => q.refetch()} />
      {q.isPending ? <Loading /> : q.data?.agents.length ? <div className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">{q.data.agents.map((a) => <Card key={a.id} a={a} onEdit={() => setEdit(a)} />)}</div>
        : <div className="panel"><Empty title="No custom agents yet" action={<Button onClick={() => setEdit('new')}>Create the first one</Button>}>A specialist has its own instructions, skills, tools and model.</Empty></div>}
      <Dialog open={!!edit} onClose={() => setEdit(null)} title={edit === 'new' ? 'New agent' : 'Edit agent'} wide>{edit && q.data && <Editor market={q.data} agent={edit === 'new' ? null : edit} onDone={() => setEdit(null)} />}</Dialog>
    </Page>
  )
}
