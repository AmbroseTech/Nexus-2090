import { useEffect, useRef, useState } from 'react'

import type { NexusEvent } from '../lib/api'
import { clock } from '../lib/format'
import { AgentTag } from './AgentTag'
import { cx, Empty } from './ui'

const color = (t: string) =>
  /failed|rejected|dead_letter|blocked|injection/.test(t) ? 'bg-red'
  : /retry|recovery|fault|guard|denied|approval|adapted|partial|refused|paused/.test(t) ? 'bg-amber'
  : /completed|accepted|stored/.test(t) ? 'bg-emerald'
  : /message|debate|conflict/.test(t) ? 'bg-violet' : 'bg-cyan'

export function EventStream({ events, className, empty = 'Events appear here when a mission runs.' }: { events: NexusEvent[]; className?: string; empty?: string }) {
  const box = useRef<HTMLDivElement>(null)
  const [stick, setStick] = useState(true)
  useEffect(() => {
    if (stick && box.current) box.current.scrollTop = box.current.scrollHeight
  }, [events, stick])
  if (!events.length) return <Empty title="No activity yet">{empty}</Empty>
  return (
    <div
      ref={box}
      tabIndex={0}
      role="log"
      aria-label="Event stream"
      onScroll={(e) => setStick(e.currentTarget.scrollHeight - e.currentTarget.scrollTop - e.currentTarget.clientHeight < 40)}
      className={cx('overflow-y-auto', className)}
    >
      <ol>
        {events.slice(-400).map((e) => (
          <li key={e.id} className="flex gap-3 border-b px-4 py-2 last:border-0">
            <span className={cx('mt-2 size-1.5 shrink-0 rounded-full', color(e.type))} aria-hidden />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-x-3 text-xs text-muted">
                <AgentTag id={e.agent} size={13} />
                <span className="font-mono">{e.type}</span>
                <time dateTime={e.created_at} className="ml-auto font-mono">{clock(e.created_at)}</time>
              </div>
              <p className="break-words">{e.message}</p>
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}
