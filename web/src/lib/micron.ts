// Reads the page markup that Reticulum page nodes serve ("micron") into plain parts the page can draw safely.
// Only what matters for reading is kept: headings, dividers, bold, italic, underline, colors and links.
export type Part = { text: string; bold?: boolean; italic?: boolean; under?: boolean; color?: string; link?: string }
export type Line = { kind: 'text' | 'heading' | 'rule'; level?: number; align?: string; parts: Part[] }

const hex3 = (c: string) => (/^[0-9a-fA-F]{3}$/.test(c) ? '#' + c : undefined)

export function micron(source: string): Line[] {
  const out: Line[] = []
  let literal = false, bold = false, italic = false, under = false, color: string | undefined, align = ''
  for (const raw of source.replace(/\r/g, '').split('\n').slice(0, 4000)) {
    if (raw === '`=') { literal = !literal; continue }
    if (literal) { out.push({ kind: 'text', parts: [{ text: raw }] }); continue }
    if (raw.startsWith('#')) continue                       // a comment
    let line = raw, kind: Line['kind'] = 'text', level = 0
    if (line.startsWith('-') && line.length <= 2) { out.push({ kind: 'rule', parts: [] }); continue }
    if (line.startsWith('>')) { while (line.startsWith('>')) { level++; line = line.slice(1) } kind = line.trim() ? 'heading' : 'text' }
    const parts: Part[] = []
    let text = ''
    const flush = (link?: string) => { if (text || link) parts.push({ text, bold, italic, under, color, link }); text = '' }
    for (let i = 0; i < line.length; i++) {
      const ch = line[i]
      if (ch === '\\' && i + 1 < line.length) { text += line[++i]; continue }
      if (ch !== '`') { text += ch; continue }
      const next = line[i + 1]
      if (next === undefined) break
      if (next === '!') { flush(); bold = !bold; i++ }
      else if (next === '*') { flush(); italic = !italic; i++ }
      else if (next === '_') { flush(); under = !under; i++ }
      else if (next === 'F') { flush(); color = hex3(line.slice(i + 2, i + 5)); i += 4 }
      else if (next === 'f') { flush(); color = undefined; i++ }
      else if (next === 'B') { i += 4 }                    // background colors are not drawn
      else if (next === 'b') { i++ }
      else if (next === 'c' || next === 'l' || next === 'r') { align = next === 'c' ? 'center' : next === 'r' ? 'right' : ''; i++ }
      else if (next === 'a') { align = ''; i++ }
      else if (next === '`') { flush(); bold = italic = under = false; color = undefined; i++ }
      else if (next === '[') {
        const end = line.indexOf(']', i)
        if (end < 0) { text += line.slice(i + 2); break }
        const body = line.slice(i + 2, end), cut = body.indexOf('`')
        const label = cut < 0 ? body : body.slice(0, cut), target = (cut < 0 ? body : body.slice(cut + 1)).split('`')[0]
        flush(); text = label || target; flush(target); i = end
      } else if (next === '<') { const end = line.indexOf('>', i); i = end < 0 ? line.length : end }      // input fields are left out
      else i++
    }
    flush()
    out.push({ kind, level, align, parts })
  }
  return out
}

/** Where a link on a page leads: the node (its own when none is named) and the path. Anything else is not followed. */
export function linkTarget(link: string, node: string): { node: string; path: string } | null {
  const m = /^([0-9a-fA-F]{32})?:?(\/(?:page|file)\/[A-Za-z0-9_.\/ -]{1,200})$/.exec(link.trim())
  return m && !m[2].includes('..') ? { node: (m[1] || node).toLowerCase(), path: m[2] } : null
}
