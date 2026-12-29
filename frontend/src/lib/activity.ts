import type { NexusEvent } from './api'

export type AgentState = 'idle' | 'thinking' | 'tool' | 'verifying' | 'recovering' | 'failed' | 'waiting'
export interface Activity { state: AgentState; text: string; at: number; task: string | null; mission: string }
export interface Packet { id: number; from: string; to: string; kind: string; at: number }
export interface Network { agents: Record<string, Activity>; links: Record<string, number>; packets: Packet[] }

const STATE: Record<string, AgentState> = {
  'model.started': 'thinking', 'agent.step': 'thinking', 'task.assigned': 'thinking', 'mission.planning': 'thinking', 'debate.started': 'thinking',
  'tool.started': 'tool', 'task.verifying': 'verifying', 'tool.retry': 'recovering', 'tool.failed': 'recovering', 'fault.injected': 'recovering',
  'approval.requested': 'waiting', 'tool.completed': 'thinking',
  'task.failed': 'failed', 'mission.failed': 'failed',
  'task.completed': 'idle', 'plan.created': 'idle', 'verification.accepted': 'idle', 'verification.rejected': 'idle', 'memory.stored': 'idle',
  'memory.recalled': 'idle', 'task.paused': 'idle', 'conflict.none': 'idle', 'conflict.detected': 'idle', 'recovery.decided': 'idle', 'task.dead_letter': 'idle', 'plan.adapted': 'idle',
}
const ENDS = new Set(['mission.completed', 'mission.partial', 'mission.failed', 'mission.cancelled', 'mission.paused'])

/** Derives what every agent is doing from backend events alone. Nothing here is simulated. */
export function readNetwork(events: NexusEvent[]): Network {
  const agents: Record<string, Activity> = {}
  const links: Record<string, number> = {}
  const packets: Packet[] = []
  for (const e of events) {
    const at = Date.parse(e.created_at)
    if (e.type === 'message.sent') {
      const { from, to, kind } = e.data as { from: string; to: string; kind: string }
      const key = [from, to].sort().join('|')
      links[key] = (links[key] ?? 0) + 1
      packets.push({ id: e.id, from, to, kind, at })
      if (to === 'veritas') agents.veritas = { state: 'verifying', text: e.message, at, task: e.task_id, mission: e.mission_id }
      continue
    }
    if (ENDS.has(e.type)) {
      for (const [k, a] of Object.entries(agents)) if (a.mission === e.mission_id) agents[k] = { ...a, state: 'idle' }
    }
    const state = STATE[e.type]
    if (e.agent && state) agents[e.agent] = { state, text: e.message, at, task: e.task_id, mission: e.mission_id }
  }
  return { agents, links, packets: packets.slice(-24) }
}

/** An agent whose last sign of life is older than a model call can take is shown as idle. */
export const STALE_MS = 11 * 60_000
export const currentState = (a: Activity | undefined, now = Date.now()): AgentState =>
  !a || now - a.at > STALE_MS ? 'idle' : a.state
