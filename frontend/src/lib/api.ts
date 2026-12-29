import { QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

export type MissionStatus =
  | 'QUEUED' | 'PLANNING' | 'AWAITING_APPROVAL' | 'RUNNING' | 'PAUSED' | 'COMPLETED' | 'PARTIAL' | 'FAILED' | 'CANCELLED'
export type TaskStatus =
  | 'PENDING' | 'READY' | 'RUNNING' | 'WAITING' | 'BLOCKED' | 'VERIFYING' | 'FAILED' | 'RETRYING' | 'COMPLETED' | 'CANCELLED'

export interface User {
  id: string
  email: string
  name: string
  role: 'admin' | 'operator' | 'viewer'
  preferences: { notes?: string }
  google: boolean
}
export interface NexusEvent {
  id: number
  mission_id: string
  task_id: string | null
  agent: string | null
  type: string
  message: string
  // Event payloads differ by type and are only displayed.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  data: Record<string, any>
  created_at: string
}
export interface Finding { claim: string; sources: string[] }
export interface Task {
  id: string
  key: string
  title: string
  description: string
  capability: string
  mode: 'solo' | 'debate'
  priority: number
  depends_on: string[]
  acceptance: string[]
  status: TaskStatus
  agent: string | null
  worker: string | null
  pinned_agent: string | null
  attempts: number
  dead_letter: boolean
  gap_accepted: boolean
  output: { summary?: string; report?: string; findings?: Finding[]; files?: string[]; limitations?: string[] }
  error: string | null
  started_at: string | null
  finished_at: string | null
}
export interface Check {
  name: string
  status: 'pass' | 'fail' | 'unverified'
  hard: boolean
  detail: string
  quote?: string
  reason?: string
  sources?: { ref: string; url: string; title: string }[]
}
export interface Verification {
  id: string
  mission_id: string
  task_id: string
  agent: string
  verifier: string
  attempt: number
  verdict: 'ACCEPTED' | 'REJECTED'
  score: number
  checks: Check[]
  summary: string
  created_at: string
  task_key?: string
  task_title?: string
  mission_title?: string
}
export interface Approval {
  id: string
  task_id: string | null
  agent: string
  kind: 'tool' | 'plan'
  action: { tool?: string; args?: Record<string, unknown>; tasks?: number }
  reason: string
  status: string
}
export interface ArtifactMeta { id: string; path: string; kind: string; version: number; sha256: string; task_id: string | null; created_at: string }
export interface SourceDoc { id: string; ref: string; url: string; title: string; excerpt: string; provider: string; flagged: boolean }
interface TaskRef { key: string; title: string; agent: string | null }
export interface Audit {
  requested?: string
  objectives?: string[]
  completed?: (TaskRef & { score: number | null })[]
  failed?: (TaskRef & { error: string | null })[]
  retried?: (TaskRef & { attempts: number })[]
  incomplete?: (TaskRef & { status: string })[]
  verified?: { task: string; verdict: string; passed: number; total: number }[]
  claims?: { claim: string; status: Check['status']; quote: string; sources: { ref: string; url: string; title: string }[]; task: string }[]
  limitations?: { task: string; text: string }[]
  models?: string[]
  totals?: Record<string, number>
}
export interface Mission {
  id: string
  title: string
  objective: string
  status: MissionStatus
  plan: { complexity?: string; objectives?: string[]; constraints?: string[] }
  context: string[]
  error: string | null
  tokens: number
  active_seconds: number
  options: { fault?: { tool: string; times: number; used?: number }; approve_plan?: boolean; agent_test?: string }
  created_at: string
  started_at: string | null
  finished_at: string | null
  tasks_total?: number
  tasks_done?: number
}
export interface MissionDetail extends Mission {
  audit: Audit
  tasks: Task[]
  approvals: Approval[]
  verifications: Verification[]
  artifacts: ArtifactMeta[]
  sources: SourceDoc[]
}
export interface ToolCall {
  id: string; task_id: string | null; agent: string; tool: string; args: Record<string, unknown>; status: string
  output: Record<string, unknown>; error: string | null; duration_ms: number; created_at: string; mission_id: string
}
export interface ModelCall {
  id: string; task_id: string | null; mission_id: string; agent: string; provider: string; model: string; purpose: string; ok: boolean
  error: string | null; prompt_tokens: number | null; completion_tokens: number | null; duration_ms: number; created_at: string
}
export interface AgentMessage { id: string; task_id: string | null; sender: string; recipient: string; kind: string; body: Record<string, unknown>; created_at: string }
export interface Trace { messages: AgentMessage[]; tool_calls: ToolCall[]; model_calls: ModelCall[] }
export interface Agent {
  id: string; name: string; title: string; role: string; capabilities: Record<string, number>; tools: string[]; builtin: boolean
  model: string; reliability: number | null
  stats: null | {
    completed: number; failed: number; accepted: number; reviewed: number; model_calls: number; tokens: number; tool_calls: number
    tool_errors: number; current: null | { task: string; title: string; mission_id: string; mission: string }
  }
}
export interface Overview {
  missions: Partial<Record<MissionStatus, number>>
  tasks: Partial<Record<TaskStatus, number>>
  verification: { total: number; accepted: number }
  recovery: { disrupted: number; recovered: number }
  events: NexusEvent[]
  active: Mission[]
}
export interface SystemInfo {
  providers: { provider: string; ok: boolean; detail: string; instructions: string | null; models: { name: string; size_bytes: number | null; parameters: string | null; quantization: string | null; capabilities: string[] }[] }[]
  models: { role: string; model: string; installed: boolean; fix: string | null }[]
  loaded: { name: string; size: number }[]
  sandbox: { ok: boolean; detail?: string; slots_free?: number; isolated_uids?: boolean }
  research: string[]
  resources: { cpu_percent: number; cpu_count: number; memory_percent: number; memory_used: number; memory_total: number }
  limits: Record<string, number>
}
export interface MemoryItem { id: string; layer: string; content: string; agent: string | null; similarity?: number | null; mission_id: string | null; uses?: number; created_at?: string; evidence?: Record<string, unknown> }
export interface CustomAgent {
  id: string; name: string; role: string; instructions: string; capabilities: string[]; tools: string[]; model: string | null; enabled: boolean
  shared: boolean; mine: boolean; last_test: { mission_id?: string; passed?: boolean; at?: string; detail?: string }
}
export interface ToolInfo {
  name: string; description: string; permission: string; timeout_s: number; needs_approval: boolean; returns_untrusted_content: boolean
  input_schema: { properties?: Record<string, { type?: string; description?: string }>; required?: string[] }
  output_schema: { properties?: Record<string, { type?: string }> }; agents: string[]
  stats: null | { calls: number; ok: number; denied: number; avg_ms: number }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const form = body instanceof FormData
  let r: Response
  try {
    r = await fetch(`/api${path}`, {
      method,
      credentials: 'same-origin',
      headers: { 'X-Nexus-Client': 'web', ...(body && !form ? { 'Content-Type': 'application/json' } : {}) },
      body: form ? body : body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError(0, 'NEXUS is not reachable. Check your connection and try again.')
  }
  if (r.status === 204) return undefined as T
  const data = await r.json().catch(() => null)
  if (!r.ok) {
    const d = data?.detail
    const msg = Array.isArray(d) ? d.map((x: { msg: string }) => x.msg.replace('Value error, ', '')).join('. ') : d
    if (r.status === 401 && !path.startsWith('/auth')) client.setQueryData(['me'], null)
    throw new ApiError(r.status, msg || `Request failed (${r.status})`)
  }
  return data as T
}

export const client = new QueryClient({
  defaultOptions: { queries: { retry: (n, e) => n < 2 && !(e instanceof ApiError && e.status >= 400 && e.status < 500), staleTime: 4000 } },
})

export const useGet = <T,>(path: string | null, every?: number) =>
  useQuery({ queryKey: path ? path.slice(1).split(/[/?]/) : ['none'], queryFn: () => api<T>(path!), enabled: !!path, refetchInterval: every })

export const useMe = () =>
  useQuery({
    queryKey: ['me'],
    queryFn: () => api<User>('/auth/me').catch((e) => { if (e instanceof ApiError && e.status === 401) return null; throw e }),
    staleTime: 60_000,
  })

export function useSend<T = unknown, B = unknown>(path: string | ((b: B) => string), method = 'POST', refresh: string[][] = [], pick?: (b: B) => unknown) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (b: B) => api<T>(typeof path === 'function' ? path(b) : path, method, pick ? pick(b) : b),
    onSuccess: () => Promise.all(refresh.map((queryKey) => qc.invalidateQueries({ queryKey }))),
  })
}
