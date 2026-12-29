import { X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { useEffect, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react'

import { ApiError } from '../lib/api'
import { sentence } from '../lib/format'

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(' ')

type Tone = 'violet' | 'cyan' | 'emerald' | 'amber' | 'red' | 'muted'
const TONE: Record<Tone, string> = {
  violet: 'text-violet border-violet/40 bg-violet/10', cyan: 'text-cyan border-cyan/40 bg-cyan/10', emerald: 'text-emerald border-emerald/40 bg-emerald/10',
  amber: 'text-amber border-amber/40 bg-amber/10', red: 'text-red border-red/40 bg-red/10', muted: 'text-muted border-line bg-transparent',
}
const STATUS: Record<string, Tone> = {
  COMPLETED: 'emerald', ACCEPTED: 'emerald', ok: 'emerald', pass: 'emerald', APPROVED: 'emerald', USED: 'emerald', RUNNING: 'cyan', PLANNING: 'cyan', VERIFYING: 'violet', READY: 'cyan',
  RETRYING: 'amber', WAITING: 'amber', AWAITING_APPROVAL: 'amber', PARTIAL: 'amber', PAUSED: 'amber', unverified: 'amber', denied: 'amber', FAILED: 'red', REJECTED: 'red',
  error: 'red', fail: 'red', BLOCKED: 'red',
}
export const toneOf = (s: string): Tone => STATUS[s] ?? 'muted'

export function Badge({ children, tone = 'muted' }: { children: ReactNode; tone?: Tone }) {
  return <span className={cx('inline-flex items-center gap-1 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-xs font-medium', TONE[tone])}>{children}</span>
}
export const Status = ({ value }: { value: string }) => <Badge tone={toneOf(value)}>{sentence(value)}</Badge>

export function Button({ variant = 'ghost', className, busy, children, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'ghost' | 'danger'; busy?: boolean }) {
  return (
    <button
      type="button"
      {...p}
      disabled={p.disabled || busy}
      aria-busy={busy || undefined}
      className={cx(
        'inline-flex min-h-9 items-center justify-center gap-2 whitespace-nowrap rounded-lg px-3.5 text-sm font-medium transition-colors disabled:opacity-55',
        variant === 'primary' && 'bg-[var(--violet-fill)] text-on-violet hover:brightness-115',
        variant === 'ghost' && 'border border-line bg-raised/60 hover:border-violet/60 hover:bg-raised',
        variant === 'danger' && 'border border-red/40 text-red hover:bg-red/10',
        className,
      )}
    >
      {children}
    </button>
  )
}

export function Panel({ title, action, children, className, flush }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; flush?: boolean }) {
  return (
    <section className={cx('panel min-w-0', className)}>
      {title && (
        <header className="flex min-h-12 items-center justify-between gap-3 border-b px-4 py-2">
          <h2 className="text-[15px] font-semibold">{title}</h2>
          {action}
        </header>
      )}
      <div className={flush ? '' : 'p-4'}>{children}</div>
    </section>
  )
}

export function Page({ title, intro, action, children }: { title: string; intro?: string; action?: ReactNode; children: ReactNode }) {
  useEffect(() => {
    document.title = `${title} | NEXUS 2090`
  }, [title])
  return (
    <div className="mx-auto w-full max-w-[1500px] px-4 py-6 sm:px-6 lg:px-8">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-3xl font-semibold tracking-tight">{title}</h1>
          {intro && <p className="mt-1 max-w-2xl text-muted">{intro}</p>}
        </div>
        {action}
      </div>
      {children}
    </div>
  )
}

export function Metric({ label, value, note, tone }: { label: string; value: ReactNode; note?: string; tone?: Tone }) {
  return (
    <div className="min-w-0 px-4 py-3">
      <div className="text-xs text-muted">{label}</div>
      <div className={cx('font-display text-2xl font-semibold tabular-nums', tone && TONE[tone].split(' ')[0])}>{value}</div>
      {note && <div className="text-xs text-muted">{note}</div>}
    </div>
  )
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-10 text-center">
      <p className="font-medium">{title}</p>
      {children && <p className="max-w-md text-muted">{children}</p>}
      {action}
    </div>
  )
}

export const Loading = ({ rows = 4 }: { rows?: number }) => (
  <div role="status" aria-label="Loading" className="space-y-3 p-4">
    {Array.from({ length: rows }, (_, i) => <div key={i} className="skeleton h-10" style={{ width: `${100 - i * 9}%` }} />)}
  </div>
)

export function Failure({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null
  const msg = error instanceof ApiError ? error.message : 'Something went wrong.'
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red/40 bg-red/10 px-3 py-2 text-red">
      <span>{msg}</span>
      {retry && <Button onClick={retry}>Try again</Button>}
    </div>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: (id: string) => ReactNode }) {
  const id = useId()
  return (
    <div>
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium">{label}</label>
      {children(id)}
      {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
    </div>
  )
}

export function Check({ checked, onChange, label, hint }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <label className="flex cursor-pointer items-start gap-2.5">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-1 size-4 accent-[var(--violet-fill)]" />
      <span>
        <span className="font-medium">{label}</span>
        {hint && <span className="block text-xs text-muted">{hint}</span>}
      </span>
    </label>
  )
}

export function Tabs<T extends string>({ value, onChange, items, label }: { value: T; onChange: (v: T) => void; items: { id: T; label: string; count?: number }[]; label: string }) {
  const move = (d: number) => {
    const i = items.findIndex((x) => x.id === value)
    const next = items[(i + d + items.length) % items.length]
    onChange(next.id)
    document.getElementById(`tab-${next.id}`)?.focus()
  }
  return (
    <div
      role="tablist"
      aria-label={label}
      className="flex gap-1 overflow-x-auto border-b"
      onKeyDown={(e) => (e.key === 'ArrowRight' ? move(1) : e.key === 'ArrowLeft' ? move(-1) : undefined)}
    >
      {items.map((t) => (
        <button
          key={t.id}
          id={`tab-${t.id}`}
          role="tab"
          aria-selected={value === t.id}
          tabIndex={value === t.id ? 0 : -1}
          onClick={() => onChange(t.id)}
          className={cx('relative whitespace-nowrap px-3.5 py-2.5 text-sm font-medium transition-colors', value === t.id ? 'text-text' : 'text-muted hover:text-text')}
        >
          {t.label}
          {t.count !== undefined && <span className="ml-1.5 text-xs tabular-nums text-muted">{t.count}</span>}
          {value === t.id && <motion.span layoutId={`tab-${label}`} className="absolute inset-x-2 -bottom-px h-0.5 bg-violet" />}
        </button>
      ))}
    </div>
  )
}

export function Dialog({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = ref.current
    if (open && d && !d.open) d.showModal()
    if (!open && d?.open) d.close()
  }, [open])
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && onClose()}
      aria-label={title}
      className={cx('m-auto max-h-[88dvh] w-[calc(100%-2rem)] overflow-y-auto rounded-xl border bg-[var(--solid)] p-0 text-text shadow-2xl backdrop:bg-black/65 backdrop:backdrop-blur-sm', wide ? 'max-w-4xl' : 'max-w-xl')}
    >
      <AnimatePresence>
        {open && (
          <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
            <header className="sticky top-0 z-10 flex items-center justify-between border-b bg-[var(--solid)] px-5 py-3">
              <h2 className="text-lg font-semibold">{title}</h2>
              <button type="button" onClick={onClose} aria-label="Close" className="grid size-9 place-items-center rounded-lg hover:bg-raised"><X size={18} /></button>
            </header>
            <div className="p-5">{children}</div>
          </motion.div>
        )}
      </AnimatePresence>
    </dialog>
  )
}

export const Json = ({ value }: { value: unknown }) => (
  <pre tabIndex={0} className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-lg border bg-bg/60 p-3 font-mono text-xs leading-relaxed">
    {typeof value === 'string' ? value : JSON.stringify(value, null, 2)}
  </pre>
)
