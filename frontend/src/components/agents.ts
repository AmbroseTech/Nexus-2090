import { Blocks, BrainCircuit, Compass, Cpu, Hammer, Radar, Scale, ShieldCheck, Waypoints, type LucideIcon } from 'lucide-react'

import type { AgentState } from '../lib/activity'

export const AGENTS: Record<string, { name: string; icon: LucideIcon; color: string }> = {
  commander: { name: 'Commander', icon: Cpu, color: '#9a80ff' },
  oracle: { name: 'Oracle', icon: Radar, color: '#3fd8e8' },
  atlas: { name: 'Atlas', icon: Compass, color: '#6ea8ff' },
  forge: { name: 'Forge', icon: Hammer, color: '#f3b950' },
  sentinel: { name: 'Sentinel', icon: ShieldCheck, color: '#ff7a87' },
  veritas: { name: 'Veritas', icon: Scale, color: '#3ddba0' },
  evolve: { name: 'Evolve', icon: BrainCircuit, color: '#d58bff' },
  synapse: { name: 'Synapse', icon: Waypoints, color: '#7de3c8' },
}
export const agentInfo = (id: string | null | undefined) =>
  AGENTS[id ?? ''] ?? { name: id ? id.replace(/-[0-9a-f]{6}$/, '').replace(/-/g, ' ') : 'System', icon: Blocks, color: '#b6bed4' }

export const STATE_TEXT: Record<AgentState, string> = {
  idle: 'Idle', thinking: 'Thinking', tool: 'Using a tool', verifying: 'Verifying', recovering: 'Recovering', failed: 'Failed', waiting: 'Waiting for you',
}
export const STATE_COLOR: Record<AgentState, string> = {
  idle: '#7c8399', thinking: '#3fd8e8', tool: '#9a80ff', verifying: '#3ddba0', recovering: '#f3b950', failed: '#ff7a87', waiting: '#f3b950',
}
