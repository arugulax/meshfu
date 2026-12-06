// Languages. The page is written in US English; that text is also the key. A language file gives, for an English
// sentence, the sentence in that language; a sentence it does not have stays English. Files ship in meshfu/lang/
// and can be added on a server in <data folder>/lang/, so a language needs no rebuild.
// The sentences are swapped where they are shown (translate-dom.ts), so screens are written once, in English.
// The list of every sentence, for a translator, is made by tools/lang/strings.py.
import { api } from './api'
import { prefs } from './prefs.svelte'
import { translator } from './translate-dom'

let onPage: ReturnType<typeof translator> | null = null

export const lang = $state({ list: [{ code: 'en-US', name: 'English (United States)' }] as { code: string; name: string }[], words: {} as Record<string, string>, n: 0 })

/** The sentence in the chosen language. {name} places are filled from `fill`. */
export function t(text: string, fill?: Record<string, string | number>): string {
  void lang.n
  let out = lang.words[text] || text                // (a sentence with {name} places is looked up as written, then filled)
  if (fill) for (const k in fill) out = out.split('{' + k + '}').join(String(fill[k]))
  return out
}

export async function loadLanguages() {
  try { lang.list = await api('/api/lang') } catch { /* English only */ }
  await useLanguage(prefs.lang)
}

export async function useLanguage(code: string) {
  let words: Record<string, string> = {}
  if (code !== 'en-US') { try { words = await api('/api/lang/' + encodeURIComponent(code)) } catch { code = 'en-US' } }
  prefs.lang = code
  lang.words = words
  document.documentElement.lang = code
  if (onPage) onPage.use(words); else if (Object.keys(words).length) onPage = translator(document, words)
  lang.n++
}
