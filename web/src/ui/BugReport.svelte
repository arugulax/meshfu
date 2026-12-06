<script lang="ts">
  // Report a bug (services/bugs.py): the person's words plus a log dump, kept on the server; nothing is sent anywhere.
  import { app, attempt, say } from '../lib/state.svelte'
  import { api } from '../lib/api'
  import { prefs, dateText, timeText } from '../lib/prefs.svelte'
  import { trouble } from '../lib/bug'

  let what = $state(''), steps = $state(''), expected = $state(''), hide = $state(true), busy = $state(false), made: any = $state(null), list: any = $state(null)
  const admin = $derived(app.me.role === 'admin')
  const load = async () => { list = (await api('/api/bugs').catch(() => null)) || list }
  load()
  const page = () => ({
    build: app.config?.build, url_path: location.pathname + location.hash.split('?')[0], screen: app.tab, settings_tab: app.settingsTab, theme: prefs.theme, language: (prefs as any).lang,
    browser: navigator.userAgent, browser_languages: navigator.languages, window: `${innerWidth}x${innerHeight}`, pixel_ratio: devicePixelRatio, secure: isSecureContext,
    online: app.online, stale: app.stale, dark: app.dark?.on, radios: app.radios.map((r: any) => ({ id: r.id, protocol: r.protocol, state: r.status?.state })), trouble,
  })
  async function send(e: Event) {
    e.preventDefault(); busy = true
    const out = await attempt(() => api('/api/bugs', 'POST', { what, steps, expected, hide_addresses: hide, page: page() }))
    busy = false
    if (out) { made = out; say('Report saved.'); load() }
  }
  const stamp = (t: number) => { const x = new Date(t * 1000); return dateText(x) + ' ' + timeText(x) }
  const close = () => (app.showBug = false)
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape') close() }} />
<div class="veil" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) close() }}>
  <div class="card box" role="dialog" aria-modal="true" aria-label="Report a bug">
    <div class="row"><h3 class="grow">Report a bug</h3><button class="plain" onclick={close} aria-label="Close">✕</button></div>
    {#if !made}
      <form onsubmit={send}>
        <label for="bw">What went wrong?</label><textarea id="bw" bind:value={what} rows="4" maxlength="6000" required placeholder="The map stayed blank after I added a second radio."></textarea>
        <label for="bs">What did you do just before? (optional)</label><textarea id="bs" bind:value={steps} rows="3" maxlength="6000"></textarea>
        <label for="be">What did you expect instead? (optional)</label><textarea id="be" bind:value={expected} rows="2" maxlength="6000"></textarea>
        <label class="row pick"><input type="checkbox" bind:checked={hide} /> Leave network addresses out of the report</label>
        <p class="small soft">With your words go: the server log, versions, the state of each radio, row counts and settings, and what this page knew (its build, your browser, the screen that was open, errors it ran into). Text that looks like a key, password, token, channel link or position is replaced first. No messages are included.</p>
        {#if admin}<p class="small soft">The log in memory starts again at every restart. To have the log from before a restart in a report, switch on the log file under Settings, Server.</p>{/if}
        <p class="small soft">The report is saved on this server{admin ? '' : ' for the administrator'}. MeshFu sends it nowhere.</p>
        <div class="row"><button class="primary" disabled={busy || what.trim().length < 10}>{busy ? 'Saving…' : 'Save the report'}</button><button type="button" onclick={close}>Cancel</button></div>
      </form>
    {:else}
      <p><strong>Report <span translate="no">{made.id}</span> is saved.</strong></p>
      <p class="small">1. <a class="button" href={`/api/bugs/${made.id}.zip`} download>Download the report</a> ({Math.max(1, Math.round(made.bytes / 1024))} KB) and read it: removal of secrets is by pattern and can miss things, and the log can name radios, nodes and people.</p>
      {#if admin}<p class="small">2. Send it to whoever is helping you. For the MeshFu project: <a href={made.issues} target="_blank" rel="noopener noreferrer">open an issue</a> (needs the internet and an account there) and attach the file.</p>
      {:else}<p class="small">2. Tell the administrator of this MeshFu: they find it under Settings, About, and can pass it on.</p>{/if}
      <div class="row"><button onclick={() => { made = null; what = steps = expected = '' }}>Another report</button><button class="primary" onclick={close}>Done</button></div>
    {/if}
    {#if list?.reports.length}
      <h3 style="margin-top:1em">{admin ? 'Reports on this server' : 'Your reports'}</h3>
      {#each list.reports as r (r.id)}
        <div class="row line small"><div class="grow"><span translate="no">{r.title}</span><div class="soft">{stamp(r.t)}{admin ? ' · ' + r.by : ''} · {Math.max(1, Math.round(r.bytes / 1024))} KB</div></div>
          <a class="button" href={`/api/bugs/${r.id}.zip`} download>Download</a>
          {#if admin}<button class="danger" onclick={async () => { if (confirm('Delete this report?')) list = (await attempt(() => api('/api/bugs/' + r.id, 'DELETE'))) ? await api('/api/bugs') : list }}>Delete</button>{/if}</div>
      {/each}
      <p class="small soft">The newest 30 are kept.</p>
    {/if}
  </div>
</div>

<style>
  .veil { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.45); display: grid; place-items: center; z-index: 70; padding: 0.6em; }
  .box { width: min(38em, 100%); max-height: 92vh; overflow-y: auto; }
  form { display: flex; flex-direction: column; gap: 0.25em; } form label { margin-top: 0.4em; }
  .pick { color: var(--ink); } .pick input { width: auto; }
  .line { padding: 0.35em 0; border-bottom: 1px solid var(--line); } .line button, .line a { padding: 0.15em 0.6em; }
</style>
