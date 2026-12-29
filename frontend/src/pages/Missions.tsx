import { Composer } from '../components/Composer'
import { MissionList } from '../components/MissionList'
import { Empty, Failure, Loading, Page, Panel } from '../components/ui'
import { useGet, type Mission } from '../lib/api'

export default function Missions() {
  const q = useGet<Mission[]>('/missions')
  const active = q.data?.filter((m) => !['COMPLETED', 'PARTIAL', 'FAILED', 'CANCELLED'].includes(m.status)) ?? []
  const done = q.data?.filter((m) => !active.includes(m)).slice(0, 5) ?? []
  return (
    <Page title="Mission control" intro="Start a mission and follow the ones in progress.">
      <div className="space-y-5">
        <Panel><Composer /></Panel>
        <Failure error={q.error} retry={() => q.refetch()} />
        <Panel title="In progress" flush>{q.isPending ? <Loading /> : active.length ? <MissionList missions={active} /> : <Empty title="Nothing is running" />}</Panel>
        <Panel title="Recently finished" flush>{q.isPending ? <Loading /> : done.length ? <MissionList missions={done} /> : <Empty title="No finished missions yet" />}</Panel>
      </div>
    </Page>
  )
}
