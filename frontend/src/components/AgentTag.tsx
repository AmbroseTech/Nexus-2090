import { agentInfo } from './agents'

export function AgentTag({ id, size = 15 }: { id: string | null; size?: number }) {
  const a = agentInfo(id)
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap font-medium capitalize">
      <a.icon size={size} aria-hidden style={{ color: `color-mix(in srgb, ${a.color} 78%, var(--text))` }} />
      {a.name}
    </span>
  )
}
