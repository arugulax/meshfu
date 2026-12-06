// What the page ran into, kept for a bug report: its own errors and the server's refusals, the last few of each.
export const trouble: { t: number; kind: string; text: string }[] = []
export function noteTrouble(kind: string, text: string) {
  trouble.push({ t: Math.round(Date.now() / 1000), kind, text: String(text).slice(0, 400) })
  if (trouble.length > 30) trouble.shift()
}
export function watchTrouble() {
  addEventListener('error', (e) => noteTrouble('error', `${e.message} (${String(e.filename || '').split('/').pop()}:${e.lineno})`))
  addEventListener('unhandledrejection', (e) => noteTrouble('rejection', String((e.reason && (e.reason.stack || e.reason.message)) || e.reason)))
}
