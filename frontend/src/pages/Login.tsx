import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, Navigate, useLocation, useSearchParams } from 'react-router-dom'

import { googleMessage, GoogleLink } from '../components/Google'
import { Logo } from '../components/Logo'
import { Button, Failure, Field } from '../components/ui'
import { useGet, useMe, useSend, type User } from '../lib/api'

export default function Login() {
  const me = useMe()
  const qc = useQueryClient()
  const loc = useLocation()
  const [params] = useSearchParams()
  const back = (loc.state as { from?: string } | null)?.from ?? '/app'
  const problem = googleMessage(params.get('google'))
  const opts = useGet<{ registration: boolean; demo: boolean; google: boolean }>('/auth/options')
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [form, setForm] = useState({ name: '', email: '', password: '' })
  const send = useSend<User, string>((p) => `/auth/${p}`, 'POST', [], (p) => (p === 'demo' ? undefined : p === 'login' ? { email: form.email, password: form.password } : form))
  const open = (p: string) => send.mutate(p, { onSuccess: (u) => qc.setQueryData(['me'], u) })
  if (me.data) return <Navigate to={back} replace />
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value })
  return (
    <div className="backdrop grid min-h-dvh place-items-center px-4 py-10">
      <main className="w-full max-w-md">
        <Link to="/" className="mb-8 flex justify-center"><Logo /></Link>
        <div className="panel p-6 sm:p-8">
          <h1 className="text-2xl font-semibold">{mode === 'login' ? 'Sign in' : 'Create your account'}</h1>
          {problem && <p role="alert" className="mt-4 rounded-lg border border-red/40 bg-red/10 px-3 py-2 text-red">{problem}</p>}
          {opts.data?.demo && (
            <div className="mt-5 border-b pb-6">
              <Button variant="primary" className="min-h-11 w-full" busy={send.isPending && send.variables === 'demo'} onClick={() => open('demo')}>Enter with the demo account</Button>
              <p className="mt-2 text-xs text-muted">No sign-up needed. Everyone using the demo account sees the same missions.</p>
            </div>
          )}
          {opts.data?.google && <div className="mt-5 border-b pb-6"><GoogleLink href={`/api/auth/google/start?next=${encodeURIComponent(back)}`}>Continue with Google</GoogleLink></div>}
          <form className="mt-5 space-y-4" onSubmit={(e) => { e.preventDefault(); open(mode) }}>
            {mode === 'register' && <Field label="Name">{(id) => <input id={id} required maxLength={80} autoComplete="name" className="field" value={form.name} onChange={set('name')} />}</Field>}
            <Field label="Email">{(id) => <input id={id} type="email" required autoComplete="email" className="field" value={form.email} onChange={set('email')} />}</Field>
            <Field label="Password" hint={mode === 'register' ? 'At least 10 characters.' : undefined}>
              {(id) => <input id={id} type="password" required minLength={mode === 'register' ? 10 : 1} autoComplete={mode === 'login' ? 'current-password' : 'new-password'} className="field" value={form.password} onChange={set('password')} />}
            </Field>
            <Failure error={send.error} />
            <Button type="submit" className="min-h-11 w-full" busy={send.isPending && send.variables !== 'demo'}>{mode === 'login' ? 'Sign in' : 'Create account'}</Button>
          </form>
          {opts.data?.registration && (
            <button type="button" className="mt-5 text-cyan hover:underline" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); send.reset() }}>
              {mode === 'login' ? 'Create an account' : 'I already have an account'}
            </button>
          )}
        </div>
      </main>
    </div>
  )
}
