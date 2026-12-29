import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { tasksAt } from '../components/mission/Replay'
import { Report } from '../components/Report'
import { currentState, readNetwork, STALE_MS } from './activity'
import type { NexusEvent, SourceDoc, Task } from './api'
import { mergeEvents } from './live'

const T0 = Date.parse('2026-01-01T00:00:00Z')
const ev = (id: number, type: string, x: Partial<NexusEvent> = {}): NexusEvent =>
  ({ id, type, mission_id: 'm', task_id: null, agent: null, message: type, data: {}, created_at: new Date(T0 + id * 1000).toISOString(), ...x })

describe('mergeEvents', () => {
  it('drops duplicates after a reconnect and keeps order', () => {
    expect(mergeEvents([ev(1, 'a'), ev(2, 'b')], [ev(2, 'b'), ev(3, 'c')]).map((e) => e.id)).toEqual([1, 2, 3])
  })
  it('keeps the newest events when capped', () => {
    expect(mergeEvents([ev(1, 'a'), ev(2, 'b')], [ev(3, 'c')], 2).map((e) => e.id)).toEqual([2, 3])
  })
})

describe('readNetwork', () => {
  it('shows only recorded activity', () => {
    const n = readNetwork([ev(1, 'tool.started', { agent: 'oracle' }), ev(2, 'message.sent', { data: { from: 'oracle', to: 'atlas', kind: 'handoff' } })])
    expect(n.agents.oracle.state).toBe('tool')
    expect(n.agents.forge).toBeUndefined()
    expect(n.links).toEqual({ 'atlas|oracle': 1 })
  })
  it('returns agents to idle when the mission ends or they go silent', () => {
    const started = ev(1, 'model.started', { agent: 'forge' })
    expect(readNetwork([started, ev(2, 'mission.completed')]).agents.forge.state).toBe('idle')
    const a = readNetwork([started]).agents.forge
    expect(currentState(a, a.at + 1000)).toBe('thinking')
    expect(currentState(a, a.at + STALE_MS + 1)).toBe('idle')
  })
})

it('replay rebuilds the task state at a point in time', () => {
  const task = { id: 't', status: 'COMPLETED', agent: 'atlas' } as Task
  const log = [ev(1, 'task.assigned', { task_id: 't', agent: 'oracle' }), ev(2, 'recovery.decided', { task_id: 't', data: { action: 'reassign' } }), ev(3, 'task.completed', { task_id: 't' })]
  expect(tasksAt([task], [])[0]).toMatchObject({ status: 'PENDING', agent: null })
  expect(tasksAt([task], log.slice(0, 1))[0]).toMatchObject({ status: 'RUNNING', agent: 'oracle' })
  expect(tasksAt([task], log.slice(0, 2))[0].status).toBe('RETRYING')
  expect(tasksAt([task], log)[0].status).toBe('COMPLETED')
})

it('links known citations, leaves unknown ones and never renders raw HTML', () => {
  const { container } = render(<Report text={'Fact [S1], rumour S9. <img src=x onerror=alert(1)>'} sources={[{ ref: 'S1', url: 'https://example.com/a' } as SourceDoc]} />)
  expect(screen.getByRole('link', { name: 'S1' }).getAttribute('href')).toBe('https://example.com/a')
  expect(screen.queryByRole('link', { name: 'S9' })).toBeNull()
  expect(container.querySelector('img')).toBeNull()
})
