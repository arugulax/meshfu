// The full emoji list, to choose from: an existing picker (emoji-picker-element) with its list kept among
// this page's own files, so it works without the internet. It is loaded the first time it is asked for.
let open: { el: HTMLElement; close: () => void } | null = null

/** Shows the picker beside `anchor`; `pick` gets the emoji chosen. A second call, a click elsewhere or Escape closes it. */
export async function chooseEmoji(anchor: HTMLElement, pick: (emoji: string) => void) {
  if (open) { const same = (open.el as any).anchor === anchor; open.close(); if (same) return }
  const [, list] = await Promise.all([import('emoji-picker-element'), import('emoji-picker-element-data/en/emojibase/data.json?url')])
  const el = document.createElement('emoji-picker') as HTMLElement
  el.setAttribute('data-source', list.default)
  el.setAttribute('translate', 'no')
  el.className = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'
  ;(el as any).anchor = anchor
  const r = anchor.getBoundingClientRect(), w = 340, h = 400
  el.style.cssText = `position:fixed;z-index:1000;width:${w}px;height:${h}px;max-width:96vw;max-height:80vh;box-shadow:0 4px 18px rgba(0,0,0,.45);border-radius:10px;` +
    `left:${Math.max(4, Math.min(innerWidth - w - 4, r.left))}px;top:${r.bottom + h + 6 < innerHeight ? r.bottom + 4 : Math.max(4, r.top - h - 4)}px;` +
    '--background:var(--panel);--border-color:var(--line);--input-border-color:var(--line);--input-font-color:var(--ink);--indicator-color:var(--accent);--button-hover-background:color-mix(in srgb, var(--accent) 18%, transparent);'
  const away = (e: Event) => { if (!el.contains(e.target as Node) && e.target !== anchor) close() }
  const key = (e: KeyboardEvent) => { if (e.key === 'Escape') close() }
  function close() { el.remove(); removeEventListener('pointerdown', away, true); removeEventListener('keydown', key, true); open = null }
  el.addEventListener('emoji-click', (e: any) => { const u = e.detail?.unicode; if (u) pick(u); close() })
  document.body.append(el)
  addEventListener('pointerdown', away, true); addEventListener('keydown', key, true)
  open = { el, close }
}
