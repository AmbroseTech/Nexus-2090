import { useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'

import { api, type NexusEvent, type Overview } from './api'

export type Link = 'connecting' | 'live' | 'lost'
const QUIET = new Set(['model.started', 'agent.step', 'tool.started'])

export function mergeEvents(old: NexusEvent[], add: NexusEvent[], cap = Infinity): NexusEvent[] {
  if (!add.length) return old
  const last = old.at(-1)?.id ?? 0
  const fresh = add[0].id > last ? [...old, ...add] : [...new Map([...old, ...add].map((e) => [e.id, e])).values()].sort((a, b) => a.id - b.id)
  return fresh.length > cap ? fresh.slice(-cap) : fresh
}

/** Subscribes to the server event stream. The browser reconnects by itself and sends the last id it saw. */
function useStream(url: string | null, onEvents: (e: NexusEvent[]) => void): Link {
  const [link, setLink] = useState<Link>('connecting')
  const cb = useRef(onEvents)
  useEffect(() => {
    cb.current = onEvents
  })
  useEffect(() => {
    if (!url) return
    const es = new EventSource(url)
    let batch: NexusEvent[] = []
    let timer = 0
    es.onopen = () => setLink('live')
    es.onerror = () => setLink('lost')
    es.onmessage = (m) => {
      batch.push(JSON.parse(m.data))
      timer ||= window.setTimeout(() => {
        cb.current(batch)
        batch = []
        timer = 0
      }, 80)
    }
    return () => {
      es.close()
      clearTimeout(timer)
    }
  }, [url])
  return link
}

function useRefresher() {
  const qc = useQueryClient()
  const timer = useRef(0)
  const missions = useRef(new Set<string>())
  return (events: NexusEvent[]) => {
    const loud = events.filter((e) => !QUIET.has(e.type))
    if (!loud.length) return
    loud.forEach((e) => missions.current.add(e.mission_id))
    timer.current ||= window.setTimeout(() => {
      timer.current = 0
      const ids = [...missions.current]
      missions.current.clear()
      for (const key of ['overview', 'agents', 'verifications', 'observatory', 'memory', 'tools', 'marketplace']) qc.invalidateQueries({ queryKey: [key] })
      qc.invalidateQueries({ queryKey: ['missions'], exact: true })
      ids.forEach((id) => qc.invalidateQueries({ queryKey: ['missions', id] }))
    }, 600)
  }
}

const Ctx = createContext<{ events: NexusEvent[]; link: Link }>({ events: [], link: 'connecting' })
export const useLive = () => useContext(Ctx)

/** Events of all of the user's missions, shared by every page. */
export function LiveProvider({ children }: { children: ReactNode }) {
  const [events, setEvents] = useState<NexusEvent[]>([])
  const refresh = useRefresher()
  useEffect(() => {
    api<Overview>('/overview').then((o) => setEvents((old) => mergeEvents(o.events.toReversed(), old, 400))).catch(() => {})
  }, [])
  const link = useStream('/api/events/stream', (e) => {
    setEvents((old) => mergeEvents(old, e, 400))
    refresh(e)
  })
  const value = useMemo(() => ({ events, link }), [events, link])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

/** The full event history of one mission, continued live. */
export function useMissionEvents(id: string) {
  const [state, setState] = useState<{ id: string; events: NexusEvent[] }>({ id, events: [] })
  const link = useStream(`/api/missions/${id}/stream`, (e) =>
    setState((s) => ({ id, events: mergeEvents(s.id === id ? s.events : [], e) })),
  )
  return { events: state.id === id ? state.events : [], link }
}
