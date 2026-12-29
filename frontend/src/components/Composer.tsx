import { Rocket } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'

import { useGet, useMe, useSend, type Mission } from '../lib/api'
import { Button, Check, Failure } from './ui'

interface Template { id: string; title: string; objective: string; fault: boolean }

export function Composer() {
  const go = useNavigate()
  const me = useMe()
  const templates = useGet<Template[]>('/missions/templates')
  const [text, setText] = useState('')
  const [approve, setApprove] = useState(false)
  const [fault, setFault] = useState(false)
  const send = useSend<Mission, void>('/missions', 'POST', [['missions'], ['overview']], () => ({ objective: text, approve_plan: approve, fault_injection: fault }))
  const short = text.trim().length < 10
  if (me.data?.role === 'viewer') return <p className="text-muted">Your role can watch missions but not start them.</p>
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault()
        if (!short) send.mutate(undefined, { onSuccess: (m) => go(`/app/missions/${m.id}`) })
      }}
    >
      <label htmlFor="objective" className="block font-display text-lg font-semibold">What should the team deliver?</label>
      <textarea
        id="objective"
        className="field min-h-24 resize-y text-[15px]"
        maxLength={4000}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="Describe the goal, the limits and what a finished result looks like."
      />
      <div className="flex flex-wrap gap-2" aria-label="Example missions" role="group">
        {templates.data?.map((t) => (
          <button key={t.id} type="button" onClick={() => { setText(t.objective); setFault(t.fault) }} className="rounded-lg border px-2.5 py-1.5 text-xs font-medium text-muted transition-colors hover:border-violet/60 hover:text-text">
            {t.title}
          </button>
        ))}
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <Check checked={approve} onChange={setApprove} label="Review the plan first" hint="Edit tasks before anything runs." />
        <Check checked={fault} onChange={setFault} label="Inject a controlled failure" hint="Forces a search timeout to show recovery. It is labelled in the trace." />
      </div>
      <Failure error={send.error} />
      <Button type="submit" variant="primary" className="min-h-11 w-full sm:w-auto sm:px-6" disabled={short} busy={send.isPending}>
        <Rocket size={16} aria-hidden />
        {send.isPending ? 'Launching' : 'Launch mission'}
      </Button>
    </form>
  )
}
