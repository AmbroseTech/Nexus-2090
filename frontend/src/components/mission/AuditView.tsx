import type { ReactNode } from 'react'

import type { Audit } from '../../lib/api'
import { compact } from '../../lib/format'
import { AgentTag } from '../AgentTag'
import { Empty, Metric, Panel, Status } from '../ui'
import { CheckIcon } from './VerificationCard'

function List({ title, rows, none }: { title: string; rows: { key: string; title: string; agent?: string | null; note?: ReactNode }[]; none: string }) {
  return (
    <Panel title={title} flush>
      {rows.length ? <ul className="divide-y">{rows.map((r) => <li key={r.key} className="px-4 py-2.5"><div className="flex flex-wrap items-center gap-x-3"><span className="font-mono text-muted">{r.key}</span><span className="font-medium">{r.title}</span>{r.agent && <AgentTag id={r.agent} />}</div>{r.note && <div className="break-words text-muted">{r.note}</div>}</li>)}</ul> : <p className="p-4 text-muted">{none}</p>}
    </Panel>
  )
}

export function AuditView({ audit: a }: { audit: Audit }) {
  if (!a.totals) return <Panel><Empty title="The audit is written when the mission ends">It is computed from the stored records, so no model can influence it.</Empty></Panel>
  const t = a.totals
  return (
    <div className="space-y-4">
      <div className="panel grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-7">
        <Metric label="Model calls" value={t.model_calls} note={`${t.model_errors} errors`} />
        <Metric label="Tokens" value={compact(t.tokens)} />
        <Metric label="Tool calls" value={t.tool_calls} note={`${t.tool_errors} errors`} />
        <Metric label="Recovery actions" value={t.recoveries} />
        <Metric label="Injected faults" value={t.faults_injected} />
        <Metric label="Rejected work" value={t.rejections} />
        <Metric label="Recorded events" value={t.events} />
      </div>
      <p className="text-muted">Models used: <span className="font-mono text-text">{a.models?.join(', ') || 'none'}</span></p>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <List title="Completed and verified" none="No task was completed." rows={(a.completed ?? []).map((x) => ({ ...x, note: x.score !== null && `${Math.round(x.score * 100)}% of acceptance criteria met with evidence` }))} />
        <List title="Failed" none="No task failed for good." rows={(a.failed ?? []).map((x) => ({ ...x, note: x.error }))} />
        <List title="Retried" none="No task needed a second attempt." rows={(a.retried ?? []).map((x) => ({ ...x, note: `${x.attempts} attempts` }))} />
        <List title="Not finished" none="Nothing was left unfinished." rows={(a.incomplete ?? []).map((x) => ({ ...x, note: <Status value={x.status} /> }))} />
      </div>
      <Panel title="Claims and their evidence" flush>
        {a.claims?.length ? <ul className="divide-y">{a.claims.map((c, i) => <li key={i} className="flex gap-3 px-4 py-3"><CheckIcon status={c.status} /><div className="min-w-0"><p>{c.claim}</p>{c.quote && <p className="break-words text-muted">“{c.quote}”</p>}{c.sources.map((s) => <a key={s.ref} href={s.url} target="_blank" rel="noopener noreferrer nofollow" className="mr-3 text-cyan hover:underline">{s.ref} {s.title}</a>)}</div></li>)}</ul> : <p className="p-4 text-muted">No claim in this mission cites a source.</p>}
      </Panel>
      <Panel title="Stated limitations">{a.limitations?.length ? <ul className="list-disc space-y-1 pl-4">{a.limitations.map((l, i) => <li key={i}><span className="font-mono text-muted">{l.task}</span> {l.text}</li>)}</ul> : <p className="text-muted">The agents stated none.</p>}</Panel>
    </div>
  )
}
