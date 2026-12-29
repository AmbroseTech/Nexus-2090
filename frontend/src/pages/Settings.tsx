import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { googleMessage, GoogleLink } from '../components/Google'
import { Badge, Button, Failure, Field, Loading, Page, Panel } from '../components/ui'
import { client, useGet, useSend, type SystemInfo, type User } from '../lib/api'
import { bytes, day, sentence } from '../lib/format'
import { useTheme } from '../lib/theme'

function Admin({ me }: { me: User }) {
  const users = useGet<(User & { created_at: string })[]>('/auth/users')
  const log = useGet<{ id: number; action: string; target: string | null; user_id: string | null; at: string }[]>('/auth/audit')
  const role = useSend<unknown, { id: string; role: string }>((b) => `/auth/users/${b.id}/role`, 'PUT', [['auth', 'users']], (b) => ({ role: b.role }))
  return (
    <>
      <Panel title="Users" flush>
        <Failure error={role.error ?? users.error} />
        <ul className="divide-y">{users.data?.map((u) => (
          <li key={u.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"><span><span className="font-medium">{u.name}</span> <span className="text-muted">{u.email}</span></span>
            <select aria-label={`Role of ${u.name}`} className="field w-auto" disabled={u.id === me.id} value={u.role} onChange={(e) => role.mutate({ id: u.id, role: e.target.value })}>{['admin', 'operator', 'viewer'].map((r) => <option key={r} value={r}>{sentence(r)}</option>)}</select></li>
        ))}</ul>
      </Panel>
      <Panel title="Audit log" flush><ul className="max-h-80 divide-y overflow-y-auto" tabIndex={0}>{log.data?.map((l) => <li key={l.id} className="flex justify-between gap-3 px-4 py-2"><span className="font-mono">{l.action}</span><span className="truncate text-muted">{users.data?.find((u) => u.id === l.user_id)?.name ?? 'Unknown'}</span><span className="whitespace-nowrap text-xs text-muted">{day(l.at)}</span></li>)}</ul></Panel>
    </>
  )
}

export default function Settings({ user }: { user: User }) {
  const { theme, toggle } = useTheme()
  const sys = useGet<SystemInfo>('/system', 15_000)
  const [f, setF] = useState({ name: user.name, notes: user.preferences.notes ?? '' })
  const save = useSend<User, void>('/auth/me', 'PUT', [], () => f)
  const opts = useGet<{ google: boolean }>('/auth/options')
  const problem = googleMessage(useSearchParams()[0].get('google'))
  const s = sys.data
  return (
    <Page title="Settings" intro="Your profile, the models and the limits this installation runs with.">
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          <Panel title="Profile">
            <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined, { onSuccess: (u) => client.setQueryData(['me'], u) }) }}>
              <Field label="Name">{(id) => <input id={id} className="field" required maxLength={80} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />}</Field>
              <Field label="Working preferences" hint="Commander reads this before planning every mission.">{(id) => <textarea id={id} className="field" rows={3} maxLength={800} placeholder="Prefer low-cost options. Write for non-technical readers." value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} />}</Field>
              <Failure error={save.error} />
              <div className="flex items-center gap-3"><Button type="submit" variant="primary" busy={save.isPending}>Save profile</Button>{save.isSuccess && <span role="status" className="text-emerald">Saved</span>}</div>
            </form>
          </Panel>
          {opts.data?.google && (
            <Panel title="Google sign-in">
              {problem && <p role="alert" className="mb-3 text-red">{problem}</p>}
              {user.google ? <p>Connected. You can sign in to this account with Google.</p> : <GoogleLink href="/api/auth/google/link">Connect Google</GoogleLink>}
            </Panel>
          )}
          <Panel title="Appearance"><div className="flex items-center justify-between"><span>{sentence(theme)} theme</span><Button onClick={toggle}>Use {theme === 'dark' ? 'light' : 'dark'} theme</Button></div></Panel>
          {user.role === 'admin' && <Admin me={user} />}
        </div>
        <div className="space-y-4">
          <Panel title="Models">
            <Failure error={sys.error} retry={() => sys.refetch()} />
            {sys.isPending ? <Loading /> : s && (
              <div className="space-y-4">
                {s.providers.map((p) => <div key={p.provider}><div className="flex items-center justify-between"><span className="font-semibold capitalize">{p.provider}</span><Badge tone={p.ok ? 'emerald' : 'red'}>{p.ok ? 'Connected' : 'Unavailable'}</Badge></div><p className="text-muted">{p.detail}</p>{p.instructions && <p className="mt-1 text-amber">{p.instructions}</p>}
                  <ul className="mt-2 divide-y">{p.models.map((m) => <li key={m.name} className="flex flex-wrap justify-between gap-2 py-1.5"><span className="font-mono">{m.name}</span><span className="text-xs text-muted">{[m.parameters, m.quantization, m.size_bytes && bytes(m.size_bytes), m.capabilities.join(', ')].filter(Boolean).join(' · ')}</span></li>)}</ul></div>)}
                <div className="border-t pt-3"><h3 className="mb-2 font-semibold">Assigned models</h3><ul className="space-y-2">{s.models.map((m) => <li key={m.role} className="flex flex-wrap items-center justify-between gap-2"><span>{sentence(m.role)}</span><span className="font-mono">{m.model}</span>{m.fix && <span className="w-full text-amber">Not installed. Run <code className="font-mono">{m.fix}</code></span>}</li>)}</ul></div>
              </div>
            )}
          </Panel>
          {s && <>
            <Panel title="Services"><dl className="space-y-2">
              <div className="flex justify-between gap-4"><dt>Code sandbox</dt><dd className="text-right">{s.sandbox.ok ? `Ready, ${s.sandbox.slots_free} free slots` : s.sandbox.detail}</dd></div>
              <div className="flex justify-between gap-4"><dt>Research sources</dt><dd className="text-right">{s.research.map(sentence).join(', ') || 'None enabled'}</dd></div>
            </dl></Panel>
            <Panel title="Limits"><dl className="grid gap-x-8 gap-y-1.5 sm:grid-cols-2">{Object.entries(s.limits).map(([k, v]) => <div key={k} className="flex justify-between gap-3"><dt className="text-muted">{sentence(k.replace(/_s$/, ' seconds'))}</dt><dd className="tabular-nums">{v.toLocaleString('en')}</dd></div>)}</dl></Panel>
          </>}
        </div>
      </div>
    </Page>
  )
}
