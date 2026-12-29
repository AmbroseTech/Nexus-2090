import { CircleCheck, CircleHelp, CircleX } from 'lucide-react'
import { Link } from 'react-router-dom'

import type { Check, Task, Verification } from '../../lib/api'
import { day, sentence } from '../../lib/format'
import { AgentTag } from '../AgentTag'
import { Status } from '../ui'

export const CheckIcon = ({ status }: { status: Check['status'] }) =>
  status === 'pass' ? <CircleCheck size={16} className="mt-0.5 shrink-0 text-emerald" aria-label="Passed" />
  : status === 'fail' ? <CircleX size={16} className="mt-0.5 shrink-0 text-red" aria-label="Failed" />
  : <CircleHelp size={16} className="mt-0.5 shrink-0 text-amber" aria-label="Unverified" />

export function CheckRow({ c }: { c: Check }) {
  return (
    <li className="flex gap-3 py-2.5">
      <CheckIcon status={c.status} />
      <div className="min-w-0 flex-1">
        <div className="text-xs text-muted">{sentence(c.name)}{c.hard && ', required'}</div>
        <p className="whitespace-pre-wrap break-words">{c.detail}</p>
        {c.quote && <blockquote className="mt-1 break-words text-muted">Quoted evidence: “{c.quote}”</blockquote>}
        {c.sources?.map((s) => <a key={s.ref} href={s.url} target="_blank" rel="noopener noreferrer nofollow" className="mr-3 text-cyan hover:underline">{s.ref} {s.title}</a>)}
      </div>
    </li>
  )
}

export function VerificationCard({ v, task, link }: { v: Verification; task?: Task; link?: boolean }) {
  const passed = v.checks.filter((c) => c.status === 'pass').length
  return (
    <details className="panel group" open={!link && v.verdict === 'REJECTED' ? true : undefined}>
      <summary className="flex cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3">
        <Status value={v.verdict} />
        <span className="min-w-0 flex-1 basis-60 truncate font-medium"><span className="mr-2 font-mono text-muted">{task?.key ?? v.task_key}</span>{task?.title ?? v.task_title}</span>
        <span className="text-muted">Work by <AgentTag id={v.agent} />, attempt {v.attempt}</span>
        <span className="tabular-nums">{passed} of {v.checks.length} checks</span>
        <span className="text-xs text-muted">{day(v.created_at)}</span>
      </summary>
      <div className="border-t px-4 py-2">
        <ul className="divide-y">{v.checks.map((c, i) => <CheckRow key={i} c={c} />)}</ul>
        {link && <Link to={`/app/missions/${v.mission_id}?tab=verification`} className="my-2 inline-block text-cyan hover:underline">Open {v.mission_title}</Link>}
      </div>
    </details>
  )
}
