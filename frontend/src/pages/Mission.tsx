import { Download, FastForward, Hand, Pause, Pencil, Play, Square, Trash2, Upload } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { AgentTag } from '../components/AgentTag'
import { EventStream } from '../components/EventStream'
import { AuditView } from '../components/mission/AuditView'
import { Deliverables } from '../components/mission/Deliverables'
import { PlanEditor } from '../components/mission/PlanEditor'
import { Replay } from '../components/mission/Replay'
import { TaskPanel } from '../components/mission/TaskPanel'
import { TraceView } from '../components/mission/TraceView'
import { VerificationCard } from '../components/mission/VerificationCard'
import { TaskGraph } from '../components/TaskGraph'
import { Badge, Button, Dialog, Empty, Failure, Json, Loading, Panel, Status, Tabs } from '../components/ui'
import { useGet, useMe, useSend, type Approval, type MissionDetail } from '../lib/api'
import { compact, duration } from '../lib/format'
import { useMissionEvents } from '../lib/live'

const DONE = ['COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED']
type Tab = 'plan' | 'live' | 'trace' | 'verification' | 'deliverables' | 'replay' | 'audit'

function ApprovalCard({ a, mission, onEdit }: { a: Approval; mission: string; onEdit: () => void }) {
  const [note, setNote] = useState('')
  const send = useSend<unknown, boolean>(`/missions/${mission}/approvals/${a.id}`, 'PUT', [['missions', mission]], (approve) => ({ approve, note: note || null }))
  return (
    <motion.div layout initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="rounded-xl border border-amber/50 bg-amber/8 p-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-2 font-semibold"><Hand size={16} className="text-amber" aria-hidden />{a.kind === 'plan' ? 'The plan needs your approval' : `Approval needed: ${a.action.tool}`}</p>
          <div className="mt-1 text-muted">{a.kind === 'plan' ? `${a.action.tasks} tasks are ready. Edit them first if something is missing.` : <><AgentTag id={a.agent} /> wants to do this. {a.reason}.</>}</div>
          {a.kind === 'tool' && <div className="mt-3"><Json value={a.action.args} /></div>}
          <input aria-label="Note for the agent" placeholder="Note for the agent (optional)" className="field mt-3 max-w-lg" value={note} onChange={(e) => setNote(e.target.value)} />
        </div>
        <div className="flex flex-wrap gap-2">
          {a.kind === 'plan' && <Button onClick={onEdit}><Pencil size={15} aria-hidden />Edit plan</Button>}
          <Button variant="danger" busy={send.isPending} onClick={() => send.mutate(false)}>{a.kind === 'plan' ? 'Reject and cancel' : 'Reject'}</Button>
          <Button variant="primary" busy={send.isPending} onClick={() => send.mutate(true)}>Approve</Button>
        </div>
      </div>
      <Failure error={send.error} />
    </motion.div>
  )
}

function ContextBox({ m }: { m: MissionDetail }) {
  const [text, setText] = useState('')
  const file = useRef<HTMLInputElement>(null)
  const add = useSend<unknown, void>(`/missions/${m.id}/context`, 'PUT', [['missions', m.id]], () => ({ text }))
  const up = useSend<unknown, FormData>(`/missions/${m.id}/files`, 'PUT', [['missions', m.id]])
  return (
    <Panel title="Your context">
      {m.context.length > 0 && <ul className="mb-3 list-disc space-y-1 pl-4">{m.context.map((c, i) => <li key={i}>{c}</li>)}</ul>}
      {DONE.includes(m.status) ? !m.context.length && <p className="text-muted">No context was added.</p> : (
        <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); add.mutate(undefined, { onSuccess: () => setText('') }) }}>
          <textarea aria-label="Add context" className="field" rows={2} maxLength={1000} placeholder="Tell the team something new. Tasks that start later will see it." value={text} onChange={(e) => setText(e.target.value)} />
          <div className="flex gap-2">
            <Button type="submit" disabled={text.trim().length < 2} busy={add.isPending}>Add context</Button>
            <Button busy={up.isPending} onClick={() => file.current?.click()}><Upload size={15} aria-hidden />Upload data</Button>
            <input ref={file} type="file" hidden accept=".csv,.json,.txt,.md" onChange={(e) => { const f = e.target.files?.[0]; if (f) { const d = new FormData(); d.append('file', f); up.mutate(d) } e.target.value = '' }} />
          </div>
          <Failure error={add.error ?? up.error} />
        </form>
      )}
    </Panel>
  )
}

export default function MissionPage() {
  const { id = '' } = useParams()
  const go = useNavigate()
  const [params, setParams] = useSearchParams()
  const me = useMe()
  const q = useGet<MissionDetail>(`/missions/${id}`)
  const { events, link } = useMissionEvents(id)
  const [sel, setSel] = useState<string | null>(null)
  const [edit, setEdit] = useState(false)
  const [ask, setAsk] = useState<'cancel' | 'delete' | null>(null)
  const act = useSend<unknown, string>((a) => `/missions/${id}/${a}`, 'POST', [['missions', id], ['overview']], () => undefined)
  const del = useSend<unknown, void>(`/missions/${id}`, 'DELETE', [['missions'], ['overview']])
  const m = q.data
  useEffect(() => {
    if (m) document.title = `${m.title} | NEXUS 2090`
  }, [m])
  if (q.isPending) return <Loading rows={7} />
  if (!m) return <div className="p-6"><Failure error={q.error} retry={() => q.refetch()} /></div>
  const done = DONE.includes(m.status)
  const tab = (params.get('tab') as Tab) || (done ? 'deliverables' : 'plan')
  const canAct = me.data?.role !== 'viewer'
  const live = m.tasks.filter((t) => t.status !== 'CANCELLED')
  const ok = live.filter((t) => t.status === 'COMPLETED').length
  const pending = m.approvals.filter((a) => a.status === 'PENDING')
  const task = m.tasks.find((t) => t.id === sel) ?? m.tasks.find((t) => ['RUNNING', 'VERIFYING'].includes(t.status)) ?? m.tasks[0]
  const paused = m.status === 'PAUSED'
  return (
    <div className="mx-auto w-full max-w-[1700px] px-4 py-5 sm:px-6">
      <header className="mb-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 max-w-3xl">
            <div className="mb-1.5 flex flex-wrap items-center gap-2">
              <Status value={m.status} />
              {m.options.fault && <Badge tone="amber">Controlled failure: {m.options.fault.used ?? 0} of {m.options.fault.times} used</Badge>}
              {!done && link === 'lost' && <Badge tone="amber">Reconnecting to live events</Badge>}
            </div>
            <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{m.title}</h1>
            <p className="mt-1.5 text-muted">{m.objective}</p>
          </div>
          {canAct && (
            <div className="flex flex-wrap gap-2">
              {m.status === 'RUNNING' && <Button busy={act.isPending} onClick={() => act.mutate('pause')}><Pause size={15} aria-hidden />Pause</Button>}
              {paused && <Button onClick={() => setEdit(true)}><Pencil size={15} aria-hidden />Edit plan</Button>}
              {paused && <Button variant="primary" busy={act.isPending} onClick={() => act.mutate('resume')}><Play size={15} aria-hidden />Resume</Button>}
              {!done && <Button variant="danger" onClick={() => setAsk('cancel')}><Square size={14} aria-hidden />Cancel</Button>}
              {done && <a href={`/api/missions/${id}/export`} download className="inline-flex min-h-9 items-center gap-2 rounded-lg border bg-raised/60 px-3.5 font-medium hover:border-violet/60"><Download size={15} aria-hidden />Download all</a>}
              {done && <Button variant="danger" aria-label="Delete mission" onClick={() => setAsk('delete')}><Trash2 size={15} /></Button>}
            </div>
          )}
        </div>
        <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-2">
          {[['Verified tasks', `${ok} of ${live.length}`], ['Active time', duration(m.active_seconds)], ['Tokens', compact(m.tokens)], ['Sources', String(m.sources.length)], ['Complexity', (m.plan.complexity ?? 'planning').replace(/^./, (c) => c.toUpperCase())]].map(([k, v]) => (
            <div key={k} className="flex items-baseline gap-2"><dt className="text-muted">{k}</dt><dd className="font-semibold tabular-nums">{v}</dd></div>
          ))}
        </dl>
        <div className="mt-3 h-1 overflow-hidden rounded-full bg-line" role="progressbar" aria-label="Verified tasks" aria-valuenow={ok} aria-valuemin={0} aria-valuemax={live.length || 1}>
          <motion.div className="h-full bg-emerald" animate={{ width: `${live.length ? (100 * ok) / live.length : 0}%` }} />
        </div>
      </header>
      <div className="mb-4 space-y-3">
        <Failure error={act.error} />
        {m.error && <p role="alert" className="rounded-lg border border-red/40 bg-red/10 px-3 py-2 text-red">{m.error}</p>}
        <AnimatePresence>{canAct && pending.map((a) => <ApprovalCard key={a.id} a={a} mission={id} onEdit={() => setEdit(true)} />)}</AnimatePresence>
      </div>
      <Tabs<Tab>
        label="Mission views"
        value={tab}
        onChange={(t) => setParams({ tab: t }, { replace: true })}
        items={[
          { id: 'plan', label: 'Plan', count: m.tasks.length }, { id: 'live', label: 'Events', count: events.length }, { id: 'trace', label: 'Trace' },
          { id: 'verification', label: 'Verification', count: m.verifications.length }, { id: 'deliverables', label: 'Deliverables', count: new Set(m.artifacts.map((a) => a.path)).size },
          { id: 'replay', label: 'Replay' }, { id: 'audit', label: 'Audit' },
        ]}
      />
      <div role="tabpanel" aria-labelledby={`tab-${tab}`} className="pt-4">
        {tab === 'plan' && (
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_420px]">
            <div className="min-w-0 space-y-4">
              <Panel title="Task graph" flush>
                {m.tasks.length ? <div className="h-[440px]"><TaskGraph tasks={m.tasks} selected={task?.id} onSelect={setSel} /></div>
                  : <Empty title={m.status === 'QUEUED' ? 'Waiting for a free slot' : done ? 'No plan was created' : 'Commander is planning'}>{!done && 'Planning can take a few minutes on a small local model.'}</Empty>}
              </Panel>
              <div className="grid gap-4 lg:grid-cols-2">
                <Panel title="Objectives">{m.plan.objectives?.length ? <ul className="list-disc space-y-1 pl-4">{m.plan.objectives.map((o) => <li key={o}>{o}</li>)}</ul> : <p className="text-muted">Set during planning.</p>}{!!m.plan.constraints?.length && <><h3 className="mb-1 mt-3 font-semibold">Constraints</h3><ul className="list-disc space-y-1 pl-4">{m.plan.constraints.map((o) => <li key={o}>{o}</li>)}</ul></>}</Panel>
                <ContextBox m={m} />
              </div>
            </div>
            {task && <TaskPanel key={task.id} task={task} mission={m} canAct={canAct} />}
          </div>
        )}
        {tab === 'live' && <Panel flush><EventStream events={events} className="h-[70dvh]" /></Panel>}
        {tab === 'trace' && <TraceView id={id} tasks={m.tasks} />}
        {tab === 'verification' && (m.verifications.length ? <div className="space-y-4">{m.verifications.toReversed().map((v) => <VerificationCard key={v.id} v={v} task={m.tasks.find((t) => t.id === v.task_id)} />)}</div> : <Panel><Empty title="Nothing has been verified yet">Veritas checks each task when its agent submits it.</Empty></Panel>)}
        {tab === 'deliverables' && <Deliverables m={m} />}
        {tab === 'replay' && (events.length ? <Replay events={events} tasks={m.tasks} /> : <Loading />)}
        {tab === 'audit' && <AuditView audit={m.audit} />}
      </div>
      <Dialog open={edit} onClose={() => setEdit(false)} title="Edit the plan" wide>{edit && <PlanEditor m={m} onDone={() => setEdit(false)} />}</Dialog>
      <Dialog open={!!ask} onClose={() => setAsk(null)} title={ask === 'cancel' ? 'Cancel this mission?' : 'Delete this mission?'}>
        <p className="mb-5 text-muted">{ask === 'cancel' ? 'Running work stops now. Finished tasks and the trace are kept, but the mission cannot be resumed. To stop for a while, pause it.' : 'The trace, evidence and files are removed for good. Memories stay in the memory center.'}</p>
        <Failure error={del.error} />
        <div className="flex justify-end gap-2">
          <Button onClick={() => setAsk(null)}>Keep it</Button>
          <Button variant="danger" busy={act.isPending || del.isPending} onClick={() => (ask === 'cancel' ? act.mutate('cancel', { onSettled: () => setAsk(null) }) : del.mutate(undefined, { onSuccess: () => go('/app/archives') }))}>
            {ask === 'cancel' ? 'Cancel mission' : 'Delete mission'}
          </Button>
        </div>
      </Dialog>
      {!done && events.length > 0 && tab !== 'live' && (
        <button type="button" onClick={() => setParams({ tab: 'live' }, { replace: true })} className="panel mt-4 flex w-full items-center gap-3 px-4 py-2.5 text-left hover:border-violet/60">
          <FastForward size={14} className="shrink-0 text-cyan" aria-hidden /><span className="truncate"><span className="text-muted">Latest: </span>{events.at(-1)?.message}</span>
        </button>
      )}
    </div>
  )
}
