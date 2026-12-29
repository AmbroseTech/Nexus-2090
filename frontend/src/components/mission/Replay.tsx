import { Pause, Play, SkipBack, SkipForward } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import type { NexusEvent, Task, TaskStatus } from '../../lib/api'
import { clock } from '../../lib/format'
import { AgentNetwork } from '../AgentNetwork'
import { AgentTag } from '../AgentTag'
import { TaskGraph } from '../TaskGraph'
import { Button, Json, Panel } from '../ui'

const TO: Record<string, TaskStatus> = {
  'task.ready': 'READY', 'task.assigned': 'RUNNING', 'task.verifying': 'VERIFYING', 'task.completed': 'COMPLETED', 'task.failed': 'FAILED', 'task.blocked': 'BLOCKED',
  'task.dead_letter': 'FAILED', 'task.requeued': 'READY', 'task.paused': 'READY',
}

/** Rebuilds the state of the task graph at one point of the recorded history. */
export function tasksAt(tasks: Task[], events: NexusEvent[]): Task[] {
  const st: Record<string, Partial<Task>> = {}
  for (const e of events) {
    if (!e.task_id) continue
    const s = (st[e.task_id] ??= {})
    if (TO[e.type]) s.status = TO[e.type]
    if (e.type === 'task.assigned') s.agent = e.agent
    if (e.type === 'approval.requested') s.status = 'WAITING'
    if (e.type === 'recovery.decided' && e.data.action !== 'dead_letter') s.status = 'RETRYING'
    if (e.type === 'task.dead_letter') s.dead_letter = true
  }
  return tasks.map((t) => ({ ...t, status: 'PENDING', agent: null, dead_letter: false, ...st[t.id] }))
}

export function Replay({ events, tasks }: { events: NexusEvent[]; tasks: Task[] }) {
  const [i, setI] = useState(0)
  const [play, setPlay] = useState(false)
  const [speed, setSpeed] = useState(3)
  const end = events.length - 1
  useEffect(() => {
    if (!play) return
    const t = setInterval(() => setI((x) => Math.min(end, x + 1)), 1000 / speed)
    return () => clearInterval(t)
  }, [play, speed, end])
  useEffect(() => {
    if (i >= end) setPlay(false)
  }, [i, end])
  const shown = useMemo(() => events.slice(0, i + 1), [events, i])
  const state = useMemo(() => tasksAt(tasks, shown), [tasks, shown])
  const e = events[Math.min(i, end)]
  return (
    <div className="space-y-4">
      <Panel>
        <div className="flex flex-wrap items-center gap-3">
          <Button aria-label="Previous event" onClick={() => setI(Math.max(0, i - 1))}><SkipBack size={15} /></Button>
          <Button variant="primary" onClick={() => { if (i >= end) setI(0); setPlay(!play) }}>{play ? <Pause size={15} aria-hidden /> : <Play size={15} aria-hidden />}{play ? 'Pause' : 'Play'}</Button>
          <Button aria-label="Next event" onClick={() => setI(Math.min(end, i + 1))}><SkipForward size={15} /></Button>
          <input type="range" aria-label="Position in the recording" min={0} max={end} value={i} onChange={(x) => setI(+x.target.value)} className="min-w-40 flex-1 accent-[var(--violet-fill)]" />
          <span className="tabular-nums text-muted">{i + 1} of {events.length}</span>
          <select aria-label="Speed" className="field !w-auto" value={speed} onChange={(x) => setSpeed(+x.target.value)}>{[1, 3, 8, 20].map((s) => <option key={s} value={s}>{s} per second</option>)}</select>
        </div>
      </Panel>
      <div className="grid gap-4 xl:grid-cols-2">
        <div className="panel h-[380px] overflow-hidden"><AgentNetwork events={shown} now={Date.parse(e.created_at)} /></div>
        <Panel flush className="overflow-hidden"><div className="h-[380px]">{i >= events.findIndex((x) => x.type === 'plan.created') && tasks.length ? <TaskGraph tasks={state} /> : <p className="p-6 text-muted">The plan does not exist yet at this point.</p>}</div></Panel>
      </div>
      <Panel title={<span className="font-mono text-sm">{e.type}</span>} action={<time className="font-mono text-xs text-muted">{clock(e.created_at)}</time>}>
        <div className="mb-3 flex flex-wrap items-center gap-3"><AgentTag id={e.agent} /><p className="min-w-0 break-words">{e.message}</p></div>
        {Object.keys(e.data).length > 0 && <Json value={e.data} />}
      </Panel>
    </div>
  )
}
