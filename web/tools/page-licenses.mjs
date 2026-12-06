// Lists what is built into the page: every package of the page's dependencies (not the build tools), with its
// license and the license text it ships. Written to ../meshfu/page_licenses.json, which the server hands out under
// Settings > Data > About. Run before a release:  node tools/page-licenses.mjs
import { readFileSync, writeFileSync, readdirSync, existsSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const web = join(dirname(fileURLToPath(import.meta.url)), '..')
const lock = JSON.parse(readFileSync(join(web, 'package-lock.json'), 'utf8'))
// Svelte is a build tool here, but the page carries its runtime, so it is listed with what ships
const also = ['node_modules/svelte']
const out = []
for (const [path, p] of Object.entries(lock.packages)) {
  if (!path || (p.dev && !also.includes(path))) continue
  const dir = join(web, path)
  let text = ''
  if (existsSync(dir)) {
    const file = readdirSync(dir).find((f) => /^(licen[sc]e|copying)(\.|-|$)/i.test(f) && !/\.(js|ts)$/.test(f))
    if (file) text = readFileSync(join(dir, file), 'utf8').trim()
    const notice = readdirSync(dir).find((f) => /^notice/i.test(f))
    if (notice) text += '\n\n' + readFileSync(join(dir, notice), 'utf8').trim()
  }
  let home = ''
  try { const pj = JSON.parse(readFileSync(join(dir, 'package.json'), 'utf8')); home = (typeof pj.repository === 'string' ? pj.repository : pj.repository?.url) || pj.homepage || '' } catch { /* not installed here */ }
  out.push({ name: path.replace(/^.*node_modules\//, ''), version: p.version || '', license: p.license || 'unknown', home: home.replace(/^git\+/, '').replace(/\.git$/, ''), text })
}
out.sort((a, b) => a.name.localeCompare(b.name))
writeFileSync(join(web, '..', 'meshfu', 'page_licenses.json'), JSON.stringify(out, null, 1) + '\n')
console.log(`${out.length} packages, ${out.filter((p) => !p.text).length} without a license text in their folder`)
