<script lang="ts">
  // The Wardrive plugin's pane: start and stop a session, see what was logged, show it on the map, export it.
  import { onMount, onDestroy } from 'svelte'
  import { app, attempt, say, clock, taps } from '../lib/state.svelte'
  import { api } from '../lib/api'
  import { prefs, dist } from '../lib/prefs.svelte'

  let w = $state<any>(null), name = $state('')
  const can = $derived(app.me.role !== 'viewer')
  async function load() { w = (await attempt(() => api('/api/wardrive'))) || w }
  onMount(load)
  const timer = setInterval(() => { if (w?.on) load() }, 10000)
  const tap = (e: { kind: string }) => { if (e.kind === 'wardrive') load() }
  taps.add(tap)
  onDestroy(() => { clearInterval(timer); taps.delete(tap) })
  async function flip() {
    const out = await attempt(() => api('/api/wardrive', 'POST', { on: !w.on, name }))
    if (out) { w = out; name = ''; say(out.on ? 'Session started.' : 'Session stopped.') }
  }
  async function show(session: string) {
    const data = await attempt(() => api('/api/wardrive/points?session=' + encodeURIComponent(session)))
    if (!data) return
    app.overlays['wardrive'] = data
    const f = data.features[0]
    if (f) app.spot = { lat: f.geometry.coordinates[1], lon: f.geometry.coordinates[0], name: session, n: Date.now() }
    app.tab = 'map'
  }
  async function remove(session: string) {
    if (!confirm(`Delete the session "${session}" and its logged points?`)) return
    w = (await attempt(() => api('/api/wardrive?session=' + encodeURIComponent(session), 'DELETE'))) || w
  }
</script>

<div class="page">
  <h2>Wardrive</h2>
  <p class="small soft">While a session runs, every packet heard is logged with this server's position at that moment and how strongly it was heard. Move the server along a route to map where the mesh reaches. Receive only: nothing is transmitted.</p>
  {#if w}
    <div class="card">
      <div class="row">
        <span class="lamp" class:on={w.on}></span>
        <strong class="grow">{w.on ? `Recording: ${w.session}` : 'Not recording'}</strong>
        {#if can}
          {#if !w.on}<input bind:value={name} placeholder="Session name (optional)" maxlength="60" style="max-width:16em" aria-label="Session name" />{/if}
          <button class="primary" onclick={flip}>{w.on ? 'Stop' : 'Start session'}</button>
        {/if}
      </div>
      {#if w.on}<p class="small soft">Started {clock(w.since)}.{w.skipped ? ` ${w.skipped} packets were not logged because the server had no fresh position.` : ''}</p>{/if}
      {#if !w.has_position}<p class="bad small">This server has no fresh position, so nothing can be logged. Enable a position source (GPS, modem or a radio's GPS) under the location button on the top bar. A fixed location logs every packet at the same place.</p>{/if}
    </div>
    <div class="card">
      <h3>Sessions</h3>
      {#each w.sessions as s (s.session)}
        <div class="row line">
          <div class="grow"><strong>{s.session}</strong>
            <div class="small soft">{clock(s.first)} to {clock(s.last)} · {s.points.toLocaleString('en-US')} packets · {s.nodes} nodes · {dist(s.km * 1000)}{s.snr != null ? ` · average SNR ${s.snr} dB` : ''}</div></div>
          <button onclick={() => show(s.session)}>Show on map</button>
          <a class="button" href={'/api/wardrive/points?format=csv&session=' + encodeURIComponent(s.session)} download={'wardrive-' + s.session.replace(/[^A-Za-z0-9_-]+/g, '_') + '.csv'}>CSV</a>
          <a class="button" href={'/api/wardrive/points?session=' + encodeURIComponent(s.session)} download={'wardrive-' + s.session.replace(/[^A-Za-z0-9_-]+/g, '_') + '.geojson'}>GeoJSON</a>
          {#if can}<button class="danger" onclick={() => remove(s.session)}>Delete</button>{/if}
        </div>
      {:else}<p class="soft">No sessions yet.</p>{/each}
    </div>
    <div class="card">
      <h3>Coverage heatmap</h3>
      <p class="small soft">Draws every logged point from all sessions as a heatmap on the map, weighted by signal quality. It can also be switched from "Layers" on the map.</p>
      <label class="row check"><input type="checkbox" checked={prefs.heat === 'coverage'} onchange={(e) => (prefs.heat = e.currentTarget.checked ? 'coverage' : 'off')} /> Show the coverage heatmap on the map</label>
      <p class="small soft">Point colors on the map: green SNR 5 dB or better, light green 0 to 5, orange −7 to 0, red below −7.</p>
    </div>
  {:else}<p class="soft">Loading…</p>{/if}
</div>

<style>
  .page { flex: 1; overflow-y: auto; padding: 1em; display: flex; flex-direction: column; gap: 0.8em; max-width: 60em; }
  .lamp { width: 0.9em; height: 0.9em; border-radius: 50%; background: var(--soft); } .lamp.on { background: var(--bad); box-shadow: 0 0 6px var(--bad); }
  .line { padding: 0.4em 0; border-bottom: 1px solid var(--line); flex-wrap: wrap; }
  .button { border: 1px solid var(--line); border-radius: 6px; padding: 0.35em 0.7em; text-decoration: none; color: var(--ink); background: var(--panel); }
  .check { color: var(--ink); } .check input { width: auto; }
</style>
