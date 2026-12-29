import { FileCode2, FileText, Globe } from 'lucide-react'
import { useState } from 'react'

import { useGet, type ArtifactMeta, type MissionDetail } from '../../lib/api'
import { Report } from '../Report'
import { Button, cx, Empty, Failure, Loading, Panel } from '../ui'

export function Deliverables({ m }: { m: MissionDetail }) {
  const latest = [...new Map(m.artifacts.map((a) => [a.path, a])).values()].sort((a, b) => rank(a) - rank(b) || a.path.localeCompare(b.path))
  const [pick, setPick] = useState<string | null>(null)
  const [source, setSource] = useState(false)
  const cur = latest.find((a) => a.path === pick) ?? latest[0]
  const doc = useGet<ArtifactMeta & { content: string }>(cur ? `/missions/${m.id}/artifacts/${cur.id}` : null)
  if (!cur) return <Panel><Empty title="No files yet">Reports, code and the final document appear here as agents write them.</Empty></Panel>
  const html = cur.path.endsWith('.html')
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[270px_minmax(0,1fr)]">
      <Panel title="Files" flush>
        <ul className="max-h-[70dvh] overflow-y-auto p-2">
          {latest.map((a) => {
            const Icon = a.path.endsWith('.html') ? Globe : a.path.endsWith('.md') ? FileText : FileCode2
            return (
              <li key={a.path}>
                <button type="button" aria-current={a.path === cur.path || undefined} onClick={() => { setPick(a.path); setSource(false) }} className={cx('flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left', a.path === cur.path ? 'bg-violet/14 font-medium' : 'text-muted hover:text-text')}>
                  <Icon size={15} className="shrink-0" aria-hidden /><span className="min-w-0 flex-1 break-all">{a.path}</span>{a.version > 1 && <span className="text-xs">v{a.version}</span>}
                </button>
              </li>
            )
          })}
        </ul>
      </Panel>
      <Panel title={<span className="break-all">{cur.path}</span>} action={html && <Button onClick={() => setSource(!source)}>{source ? 'Show page' : 'Show code'}</Button>}>
        {doc.isPending ? <Loading /> : !doc.data ? <Failure error={doc.error} retry={() => doc.refetch()} />
          : cur.path.endsWith('.md') ? <Report text={doc.data.content} sources={m.sources} />
          : html && !source ? <><p className="mb-3 text-xs text-muted">Generated page, running in an isolated frame without network access.</p><iframe title={cur.path} sandbox="allow-scripts" src={`/api/missions/${m.id}/preview/${cur.id}`} className="h-[65dvh] w-full rounded-lg border bg-white" /></>
          : <pre tabIndex={0} className="overflow-auto font-mono text-[13px] leading-relaxed">{doc.data.content}</pre>}
        <p className="mt-6 break-all border-t pt-3 font-mono text-xs text-muted">SHA-256 {cur.sha256}</p>
      </Panel>
    </div>
  )
}
const rank = (a: ArtifactMeta) => (a.path === 'FINAL_REPORT.md' ? 0 : a.path.endsWith('.html') ? 1 : a.path.startsWith('reports/') ? 3 : 2)
