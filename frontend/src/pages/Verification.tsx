import { useState } from 'react'

import { VerificationCard } from '../components/mission/VerificationCard'
import { Empty, Failure, Loading, Metric, Page, Tabs } from '../components/ui'
import { useGet, type Verification } from '../lib/api'
import { percent } from '../lib/format'

type F = 'all' | 'REJECTED' | 'ACCEPTED'
export default function Lab() {
  const q = useGet<Verification[]>('/verifications')
  const [f, setF] = useState<F>('all')
  const all = q.data ?? []
  const checks = all.flatMap((v) => v.checks)
  const claims = checks.filter((c) => c.name === 'claim_supported')
  const n = (s: string) => all.filter((v) => v.verdict === s).length
  const list = all.filter((v) => f === 'all' || v.verdict === f)
  return (
    <Page title="Verification laboratory" intro="Veritas never sees how an agent reasoned. It gets the assignment and the result, and looks for evidence.">
      <Failure error={q.error} retry={() => q.refetch()} />
      {q.isPending ? <Loading /> : (
        <div className="space-y-4">
          <div className="panel grid grid-cols-2 lg:grid-cols-5">
            <Metric label="Reviews" value={all.length} />
            <Metric label="Rejected" value={n('REJECTED')} note="sent back for correction" />
            <Metric label="Checks passed" value={percent(checks.filter((c) => c.status === 'pass').length, checks.length)} note={`of ${checks.length}`} />
            <Metric label="Claims with evidence" value={percent(claims.filter((c) => c.status === 'pass').length, claims.length)} note={`of ${claims.length} sourced claims`} />
            <Metric label="Tests re-run" value={checks.filter((c) => c.name === 'tests_pass').length} />
          </div>
          <Tabs<F> label="Verdict" value={f} onChange={setF} items={[{ id: 'all', label: 'All', count: all.length }, { id: 'REJECTED', label: 'Rejected', count: n('REJECTED') }, { id: 'ACCEPTED', label: 'Accepted', count: n('ACCEPTED') }]} />
          {list.length ? list.map((v) => <VerificationCard key={v.id} v={v} link />) : <div className="panel"><Empty title="No reviews here yet">Launch a mission. Every task is checked before it counts as done.</Empty></div>}
        </div>
      )}
    </Page>
  )
}
