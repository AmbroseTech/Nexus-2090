import { ChevronRight, TriangleAlert } from 'lucide-react'
import { Link } from 'react-router-dom'

import type { Mission } from '../lib/api'
import { day, duration } from '../lib/format'
import { Status } from './ui'

export function MissionList({ missions }: { missions: Mission[] }) {
  return (
    <ul>
      {missions.map((m) => (
        <li key={m.id} className="border-b last:border-0">
          <Link to={`/app/missions/${m.id}`} className="grid gap-2 px-4 py-3.5 transition-colors hover:bg-raised/60 sm:grid-cols-[1fr_auto_auto] sm:items-center sm:gap-5">
            <div className="min-w-0">
              <div className="flex items-center gap-2 font-medium"><span className="truncate">{m.title}</span>{m.options.fault && <TriangleAlert size={14} className="shrink-0 text-amber" aria-label="Has a controlled failure" />}</div>
              <div className="line-clamp-1 text-muted">{m.objective}</div>
            </div>
            <div className="text-xs text-muted sm:text-right">
              <div>{m.tasks_total ? `${m.tasks_done} of ${m.tasks_total} tasks verified` : 'No tasks yet'}</div>
              <div>{day(m.created_at)}, {duration(m.active_seconds)} active</div>
            </div>
            <div className="flex items-center gap-2 sm:w-40 sm:justify-end"><Status value={m.status} /><ChevronRight size={16} className="text-muted max-sm:hidden" aria-hidden /></div>
          </Link>
        </li>
      ))}
    </ul>
  )
}
