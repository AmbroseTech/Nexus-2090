import { RotateCcw } from 'lucide-react'
import { useState } from 'react'

import { useGet, useSend, type Agent, type MissionDetail, type Task } from '../../lib/api'
import { duration, sentence } from '../../lib/format'
import { AgentTag } from '../AgentTag'
import { Report } from '../Report'
import { Badge, Button, Dialog, Failure, Field, Panel, Status } from '../ui'

export function TaskPanel({ task: t, mission, canAct }: { task: Task; mission: MissionDetail; canAct: boolean }) {
  const agents = useGet<Agent[]>('/agents')
  const [agent, setAgent] = useState('')
  const [note, setNote] = useState('')
  const [read, setRead] = useState(false)
  const send = useSend<unknown, void>(`/missions/${mission.id}/tasks/${t.id}/requeue`, 'PUT', [['missions', mission.id]], () => ({ agent: agent || null, note: note || null }))
  const v = mission.verifications.filter((x) => x.task_id === t.id).at(-1)
  const secs = t.started_at ? ((t.finished_at ? Date.parse(t.finished_at) : Date.now()) - Date.parse(t.started_at)) / 1000 : null
  const movable = canAct && mission.status !== 'CANCELLED' && ['FAILED', 'RETRYING', 'PENDING', 'READY', 'BLOCKED'].includes(t.status)
  return (
    <Panel title={<span><span className="mr-2 font-mono text-muted">{t.key}</span>{t.title}</span>} className="self-start">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <Status value={t.status} />
          <Badge>{sentence(t.capability)}</Badge>
          {t.mode === 'debate' && <Badge tone="violet">Debate</Badge>}
          {t.dead_letter && <Badge tone="red">Dead letter queue</Badge>}
          {t.gap_accepted && <Badge tone="amber">Gap accepted</Badge>}
        </div>
        <p>{t.description}</p>
        <dl className="grid grid-cols-2 gap-3">
          <div><dt className="text-xs text-muted">Agent</dt><dd>{t.agent ? <AgentTag id={t.agent} /> : 'Not assigned'}{t.worker && !t.worker.endsWith('#1') && <span className="text-xs text-muted"> worker {t.worker.split('#')[1]}</span>}</dd></div>
          <div><dt className="text-xs text-muted">Attempts</dt><dd className="tabular-nums">{t.attempts}</dd></div>
          <div><dt className="text-xs text-muted">Waits for</dt><dd className="font-mono">{t.depends_on.join(', ') || 'Nothing'}</dd></div>
          <div><dt className="text-xs text-muted">Elapsed</dt><dd>{secs === null ? 'Not started' : duration(secs)}</dd></div>
        </dl>
        <div>
          <h3 className="mb-1 font-semibold">Acceptance criteria</h3>
          <ul className="list-disc space-y-1 pl-4 text-muted">{t.acceptance.map((a) => <li key={a}>{a}</li>)}</ul>
        </div>
        {t.error && t.status !== 'COMPLETED' && <div className="rounded-lg border border-red/40 bg-red/8 p-3"><h3 className="font-semibold text-red">Last failure</h3><p className="max-h-40 overflow-auto whitespace-pre-wrap break-words text-xs">{t.error}</p></div>}
        {t.output.summary && (
          <div>
            <h3 className="mb-1 font-semibold">{t.status === 'COMPLETED' ? 'Result' : 'Last submission, not verified'}</h3>
            <p className="text-muted">{t.output.summary}</p>
            {t.output.report && <Button className="mt-2" onClick={() => setRead(true)}>Read the full report</Button>}
          </div>
        )}
        {v && <p className="text-muted">Veritas {v.verdict === 'ACCEPTED' ? 'accepted' : 'rejected'} attempt {v.attempt}: {v.checks.filter((c) => c.status === 'pass').length} of {v.checks.length} checks passed.</p>}
        {movable && (
          <form className="space-y-3 border-t pt-4" onSubmit={(e) => { e.preventDefault(); send.mutate() }}>
            <Field label={t.dead_letter ? 'Run this task again' : 'Reassign this task'}>
              {(id) => (
                <select id={id} className="field" value={agent} onChange={(e) => setAgent(e.target.value)}>
                  <option value="">Let Commander choose</option>
                  {agents.data?.filter((a) => Object.keys(a.capabilities).length).map((a) => <option key={a.id} value={a.id}>{a.name}{t.capability in a.capabilities ? '' : ' (not a specialist)'}</option>)}
                </select>
              )}
            </Field>
            {t.dead_letter && <input aria-label="Advice for the next attempt" className="field" placeholder="Advice for the next attempt (optional)" value={note} onChange={(e) => setNote(e.target.value)} />}
            <Failure error={send.error} />
            <Button type="submit" busy={send.isPending} disabled={!t.dead_letter && !agent}><RotateCcw size={15} aria-hidden />{t.dead_letter ? 'Run again' : 'Reassign'}</Button>
          </form>
        )}
      </div>
      <Dialog open={read} onClose={() => setRead(false)} title={t.title} wide><Report text={t.output.report ?? ''} sources={mission.sources} /></Dialog>
    </Panel>
  )
}
