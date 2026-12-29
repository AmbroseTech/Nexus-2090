import { useDeferredValue, useState } from 'react'

import { MissionList } from '../components/MissionList'
import { Empty, Failure, Loading, Page, Panel } from '../components/ui'
import { useGet, type Mission } from '../lib/api'

export default function Archives() {
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('COMPLETED,PARTIAL,FAILED,CANCELLED')
  const term = useDeferredValue(q)
  const list = useGet<Mission[]>(`/missions?limit=200&status=${status}&q=${encodeURIComponent(term)}`)
  return (
    <Page title="Mission archives" intro="Every finished mission keeps its trace, evidence and files.">
      <div className="mb-4 flex flex-wrap gap-3">
        <input type="search" aria-label="Search missions" placeholder="Search by title or objective" className="field max-w-md flex-1" value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label="Status" className="field w-auto" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="COMPLETED,PARTIAL,FAILED,CANCELLED">All results</option>
          <option value="COMPLETED">Completed</option>
          <option value="PARTIAL">Partial</option>
          <option value="FAILED">Failed</option>
          <option value="CANCELLED">Cancelled</option>
        </select>
      </div>
      <Failure error={list.error} retry={() => list.refetch()} />
      <Panel flush>{list.isPending ? <Loading /> : list.data?.length ? <MissionList missions={list.data} /> : <Empty title="No missions match">{q ? 'Try a different search.' : 'Finished missions are stored here.'}</Empty>}</Panel>
    </Page>
  )
}
