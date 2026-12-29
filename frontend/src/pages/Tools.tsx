import { Link } from 'react-router-dom'

import { AgentTag } from '../components/AgentTag'
import { Badge, Empty, Failure, Loading, Page, Panel, Status } from '../components/ui'
import { useGet, type ToolCall, type ToolInfo } from '../lib/api'
import { clock, duration, percent } from '../lib/format'

export default function Tools() {
  const q = useGet<{ tools: ToolInfo[]; recent: ToolCall[] }>('/tools')
  return (
    <Page title="Tool registry" intro="Everything agents can do outside their own reasoning. Each call is validated, authorised and logged.">
      <Failure error={q.error} retry={() => q.refetch()} />
      {q.isPending ? <Loading /> : (
        <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
          <Panel title={`${q.data?.tools.length} tools`} flush>
            <div className="divide-y">
              {q.data?.tools.map((t) => (
                <details key={t.name} className="group">
                  <summary className="grid cursor-pointer gap-1 px-4 py-3 hover:bg-raised/60 sm:grid-cols-[150px_minmax(0,1fr)_110px] sm:items-center sm:gap-4">
                    <span className="font-mono font-semibold">{t.name}</span>
                    <span className="text-muted">{t.description}{t.needs_approval && <span className="ml-2"><Badge tone="amber">Needs your approval</Badge></span>}</span>
                    <span className="text-xs text-muted sm:text-right">{t.stats ? `${t.stats.calls} calls, ${percent(t.stats.ok, t.stats.calls)} ok` : 'Not used yet'}</span>
                  </summary>
                  <div className="grid gap-4 border-t bg-bg/40 px-4 py-4 sm:grid-cols-2">
                    <div>
                      <h3 className="mb-1 font-semibold">Input</h3>
                      {Object.entries(t.input_schema.properties ?? {}).length ? <ul className="space-y-1">{Object.entries(t.input_schema.properties!).map(([k, v]) => <li key={k}><span className="font-mono">{k}</span> <span className="text-muted">{v.type ?? 'value'}{t.input_schema.required?.includes(k) ? '' : ', optional'}{v.description && `. ${v.description}`}</span></li>)}</ul> : <p className="text-muted">None</p>}
                      <h3 className="mb-1 mt-3 font-semibold">Output</h3>
                      <p className="font-mono text-muted">{Object.keys(t.output_schema.properties ?? {}).join(', ')}</p>
                    </div>
                    <dl className="space-y-2">
                      <div><dt className="text-xs text-muted">Permission</dt><dd className="font-mono">{t.permission}</dd></div>
                      <div><dt className="text-xs text-muted">Time limit</dt><dd>{t.timeout_s} s{t.stats && `, ${duration(t.stats.avg_ms / 1000)} on average`}</dd></div>
                      <div><dt className="text-xs text-muted">Allowed agents</dt><dd className="flex flex-wrap gap-3">{t.agents.length ? t.agents.map((a) => <AgentTag key={a} id={a} />) : 'Only custom agents that are given it'}</dd></div>
                      {t.returns_untrusted_content && <div className="text-amber">Results come from outside and are always treated as data.</div>}
                    </dl>
                  </div>
                </details>
              ))}
            </div>
          </Panel>
          <Panel title="Latest calls" flush>
            {q.data?.recent.length ? <ul className="divide-y">{q.data.recent.map((c) => (
              <li key={c.id}><Link to={`/app/missions/${c.mission_id}?tab=trace`} className="block px-4 py-2.5 hover:bg-raised/60"><span className="flex items-center justify-between gap-2"><span className="font-mono">{c.tool}</span><Status value={c.status} /></span><span className="flex justify-between text-xs text-muted"><AgentTag id={c.agent} size={13} /><span>{duration(c.duration_ms / 1000)} at {clock(c.created_at)}</span></span></Link></li>
            ))}</ul> : <Empty title="No tool calls yet" />}
          </Panel>
        </div>
      )}
    </Page>
  )
}
