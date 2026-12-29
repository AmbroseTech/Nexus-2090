import '@xyflow/react/dist/style.css'

import dagre from '@dagrejs/dagre'
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Node, type NodeProps } from '@xyflow/react'
import { memo, useMemo } from 'react'

import type { Task } from '../lib/api'
import { useTheme } from '../lib/theme'
import { AgentTag } from './AgentTag'
import { cx, Status } from './ui'

type TaskNode = Node<{ task: Task; selected: boolean }, 'task'>
const W = 232
const H = 104

const Card = memo(({ data: { task: t, selected } }: NodeProps<TaskNode>) => {
  const live = t.status === 'RUNNING' || t.status === 'VERIFYING'
  return (
    <div
      style={{ width: W, height: H }}
      className={cx('flex flex-col justify-between rounded-xl border bg-[var(--solid)] p-3 text-left transition-shadow', selected ? 'border-violet ring-2 ring-violet/40' : live ? 'border-cyan/70' : 'border-line')}
    >
      <Handle type="target" position={Position.Left} className="!bg-[var(--muted)]" />
      <div className="line-clamp-2 text-[13px] font-medium leading-snug"><span className="mr-1.5 font-mono text-muted">{t.key}</span>{t.title}</div>
      <div className="flex items-center justify-between gap-2 text-xs">
        {t.agent ? <AgentTag id={t.agent} size={13} /> : <span className="text-muted">Unassigned</span>}
        <Status value={t.status} />
      </div>
      <Handle type="source" position={Position.Right} className="!bg-[var(--muted)]" />
    </div>
  )
})
const types = { task: Card }

export function TaskGraph({ tasks, selected, onSelect }: { tasks: Task[]; selected?: string | null; onSelect?: (id: string) => void }) {
  const { theme } = useTheme()
  const shape = tasks.map((t) => `${t.key}<${t.depends_on.join()}`).join()
  const place = useMemo(() => {
    const g = new dagre.graphlib.Graph().setGraph({ rankdir: 'LR', nodesep: 26, ranksep: 64 }).setDefaultEdgeLabel(() => ({}))
    for (const part of tasks) g.setNode(part.key, { width: W, height: H })
    for (const t of tasks) for (const d of t.depends_on) if (g.hasNode(d)) g.setEdge(d, t.key)
    dagre.layout(g)
    return Object.fromEntries(tasks.map((t) => [t.key, { x: g.node(t.key).x - W / 2, y: g.node(t.key).y - H / 2 }]))
    // Positions depend only on the shape of the graph, not on task status.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape])
  const nodes: TaskNode[] = tasks.map((t) => ({ id: t.key, type: 'task', position: place[t.key] ?? { x: 0, y: 0 }, data: { task: t, selected: selected === t.id }, ariaLabel: `${t.key} ${t.title}, ${t.status}` }))
  const by = Object.fromEntries(tasks.map((t) => [t.key, t]))
  const edges = tasks.flatMap((t) =>
    t.depends_on.filter((d) => by[d]).map((d) => {
      const c = by[d].status === 'COMPLETED' ? 'var(--emerald)' : by[d].dead_letter ? 'var(--red)' : 'var(--muted)'
      return { id: `${d}-${t.key}`, source: d, target: t.key, animated: t.status === 'RUNNING', style: { stroke: c }, markerEnd: { type: MarkerType.ArrowClosed, color: c } }
    }),
  )
  return (
    <ReactFlow
      key={shape}
      nodes={nodes}
      edges={edges}
      nodeTypes={types}
      forceColorMode={theme}
      fitView
      fitViewOptions={{ padding: 0.12, maxZoom: 1 }}
      minZoom={0.25}
      nodesDraggable={false}
      nodesConnectable={false}
      preventScrolling={false}
      zoomOnScroll={false}
      onNodeClick={(_, n) => onSelect?.((n.data as TaskNode['data']).task.id)}
    >
      <Background gap={24} color="var(--line)" />
      <Controls showInteractive={false} />
    </ReactFlow>
  )
}
