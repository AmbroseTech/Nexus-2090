export const duration = (s: number) => {
  if (s < 1) return `${Math.round(s * 1000)} ms`
  if (s < 60) return `${s < 10 ? s.toFixed(1) : Math.round(s)} s`
  const m = Math.floor(s / 60)
  return m < 60 ? `${m} min ${Math.round(s % 60)} s` : `${Math.floor(m / 60)} h ${m % 60} min`
}
export const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
export const day = (iso: string) => new Date(iso).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })
export const compact = (n: number) => Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 }).format(n)
export const bytes = (n: number) => `${(n / 1024 ** 3).toFixed(1)} GB`
export const percent = (a: number, b: number) => (b ? `${Math.round((100 * a) / b)}%` : 'No data')
export const words = (s: string) => s.replace(/[._]/g, ' ').toLowerCase()
export const sentence = (s: string) => { const w = words(s); return w.charAt(0).toUpperCase() + w.slice(1) }
