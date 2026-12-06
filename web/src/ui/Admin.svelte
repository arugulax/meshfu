<script lang="ts">
  import { onMount } from 'svelte'
  import { app, attempt, clock, say } from '../lib/state.svelte'
  import { api } from '../lib/api'

  let accounts = $state<any[]>([]), audit = $state<any[]>([])
  let name = $state(''), role = $state('operator'), password = $state('')
  const levels: [string, string][] = [['viewer', 'Viewer: read-only'], ['operator', 'Operator: chat, node requests, map'], ['admin', 'Administrator: radios, keys, accounts']]

  async function load() {
    accounts = (await attempt(() => api('/api/accounts'))) || []
    audit = (await attempt(() => api('/api/audit'))) || []
  }
  onMount(load)

  async function add(e: Event) {
    e.preventDefault()
    const out = await attempt(() => api('/api/accounts', 'POST', { name, role, password }))
    if (out) { accounts = out; name = ''; password = ''; say('Account added.') }
  }
  async function change(a: any, body: object) {
    const out = await attempt(() => api('/api/accounts/' + a.id, 'PATCH', body))
    if (out) accounts = out
    else await load()
  }

  let placeNames = $state<any>(null)
  onMount(async () => { placeNames = await attempt(() => api('/api/places')) })
</script>

<div class="page">
  <h2>Accounts</h2>
  <div class="card">
    {#each accounts as a (a.id)}
      <div class="row acct">
        <strong class="grow" class:soft={a.disabled}>{a.name}{a.disabled ? ' (disabled)' : ''}</strong>
        <select value={a.role} onchange={(e) => change(a, { role: e.currentTarget.value })} style="width:auto">
          {#each levels as [id, title]}<option value={id}>{title}</option>{/each}
        </select>
        <button onclick={() => change(a, { disabled: !a.disabled })}>{a.disabled ? 'Enable' : 'Disable'}</button>
      </div>
    {/each}
  </div>
  <form class="card" onsubmit={add}>
    <h3>Add account</h3>
    <label for="an">Name</label><input id="an" bind:value={name} required autocomplete="off" />
    <label for="ar">Role</label>
    <select id="ar" bind:value={role}>{#each levels as [id, title]}<option value={id}>{title}</option>{/each}</select>
    <label for="ap">Password (at least 8 characters)</label><input id="ap" type="password" bind:value={password} required minlength="8" autocomplete="new-password" />
    <p><button class="primary">Add</button></p>
  </form>

  <h2>Plugins</h2>
  <div class="card"><p>Plugins are managed on a separate page. <button onclick={() => (app.tab = 'plugins')}>Open plugin manager</button></p></div>

  <h2>Place names</h2>
  <div class="card">
    {#if placeNames?.places}
      <p>{placeNames.places.toLocaleString()} places are stored on this server for the Town locator and other plugins. No lookups are made over the internet.</p>
      <div class="small soft">{#each placeNames.sources as s}{s.name}: {s.rows.toLocaleString()}{s.credit ? ' · ' + s.credit : ''}<br />{/each}</div>
    {:else}
      <p>No place names are stored yet. On the server, run <code>meshfu places fetch us</code> (United States) or <code>meshfu places fetch world</code> (cities worldwide) once, while it has internet access.</p>
    {/if}
  </div>

  <h2>Server backup</h2>
  <div class="card">
    <p class="small soft">A single file containing the database, the key that encrypts stored secrets, installed plugins and the radio backups. <strong>It contains keys and password hashes: protect it like a key.</strong> To restore it, run <code>meshfu restore FILE</code> on the server while the server is stopped.</p>
    <p><a class="button" href="/api/backup" download>Download backup</a></p>
  </div>

  <h2>Audit log</h2>
  <p class="small soft">Changes to radios, accounts and keys, and every use of emergency access. Newest first.</p>
  <div class="card audit small">
    {#each audit as a (a.id)}
      <div class="row" class:glass={a.what.includes('BREAK GLASS')}><span class="soft when">{clock(a.t)}</span><span class="who">{a.who}</span><span class="grow">{a.what}{a.detail ? ': ' + a.detail : ''}</span></div>
    {:else}<span class="soft">No entries yet.</span>{/each}
  </div>
</div>

<style>
  .page { flex: 1; overflow-y: auto; padding: 1em; display: flex; flex-direction: column; gap: 0.8em; max-width: 52em; }
  .acct { padding: 0.3em 0; border-bottom: 1px solid var(--line); }
  .acct:last-child { border: 0; }
  .audit .row { padding: 0.2em 0; align-items: baseline; }
  .when { width: 8.5em; flex: none; } .who { width: 9em; flex: none; overflow: hidden; text-overflow: ellipsis; }
  .glass { color: var(--bad); font-weight: 600; }
  .button { display: inline-block; border: 1px solid var(--line); border-radius: 6px; padding: 0.4em 0.8em; text-decoration: none; color: var(--ink); background: var(--panel); }
</style>
