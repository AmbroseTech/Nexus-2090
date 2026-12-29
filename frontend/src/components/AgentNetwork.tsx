import { Component, lazy, Suspense, useEffect, useMemo, useState, type ReactNode } from 'react'

import { currentState, readNetwork, type Network } from '../lib/activity'
import type { NexusEvent } from '../lib/api'
import { AGENTS, agentInfo, STATE_COLOR } from './agents'

const Scene = lazy(() => import('./AgentScene'))

class Boundary extends Component<{ fallback: ReactNode; children: ReactNode }, { bad: boolean }> {
  state = { bad: false }
  static getDerivedStateFromError() {
    return { bad: true }
  }
  render() {
    return this.state.bad ? this.props.fallback : this.props.children
  }
}

const hasWebGL = () => {
  try {
    return !!document.createElement('canvas').getContext('webgl2')
  } catch {
    return false
  }
}

export interface Props { events: NexusEvent[]; now?: number; extra?: string[]; selected?: string | null; onSelect?: (id: string) => void }

/** The agent ecosystem. A 3D scene where WebGL exists, otherwise a flat drawing of the same data. */
export function AgentNetwork({ events, now, extra = [], selected = null, onSelect }: Props) {
  const net = useMemo(() => readNetwork(events), [events])
  const [webgl] = useState(hasWebGL)
  const [tick, setTick] = useState(Date.now)
  useEffect(() => {
    const t = setInterval(() => setTick(Date.now()), 5000)
    return () => clearInterval(t)
  }, [])
  const ids = [...Object.keys(AGENTS), ...extra]
  const at = now ?? tick
  const flat = <Flat net={net} ids={ids} now={at} selected={selected} onSelect={onSelect} />
  return (
    <div className="relative size-full overflow-hidden" role="group" aria-label="Agent network">
      {webgl ? (
        <Boundary fallback={flat}>
          <Suspense fallback={flat}>
            <Scene net={net} ids={ids} now={at} replay={now !== undefined} selected={selected} onSelect={onSelect} />
          </Suspense>
        </Boundary>
      ) : flat}
    </div>
  )
}

function Flat({ net, ids, now, selected, onSelect }: { net: Network; ids: string[]; now: number; selected: string | null; onSelect?: (id: string) => void }) {
  const ring = ids.filter((i) => i !== 'commander')
  const pos: Record<string, [number, number]> = { commander: [300, 170] }
  ring.forEach((id, i) => {
    const a = (i / ring.length) * Math.PI * 2 - Math.PI / 2 + Math.PI / ring.length
    pos[id] = [300 + Math.cos(a) * 215, 170 + Math.sin(a) * 118]
  })
  return (
    <svg viewBox="0 0 600 340" className="size-full">
      {Object.keys(net.links).map((k) => {
        const [a, b] = k.split('|')
        return pos[a] && pos[b] ? <line key={k} x1={pos[a][0]} y1={pos[a][1]} x2={pos[b][0]} y2={pos[b][1]} stroke="var(--violet)" strokeOpacity={0.45} /> : null
      })}
      {ids.map((id) => {
        const s = currentState(net.agents[id], now)
        const [x, y] = pos[id]
        return (
          <g key={id} transform={`translate(${x} ${y})`} onClick={() => onSelect?.(id)} className={onSelect && 'cursor-pointer'}>
            <circle r={18} fill="var(--solid)" stroke={s === 'idle' ? 'var(--muted)' : STATE_COLOR[s]} strokeWidth={selected === id ? 4 : 2} />
            <circle r={5} fill={agentInfo(id).color} />
            <text y={33} textAnchor="middle" fill="var(--text)" fontSize={12}>{agentInfo(id).name}</text>
          </g>
        )
      })}
    </svg>
  )
}
