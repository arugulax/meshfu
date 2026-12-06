<script lang="ts">
  import { app, attempt, nodeName, radioLabel, radioColor, ago, clock, openConv, say, tagsOf, STANDARD_TAGS } from '../lib/state.svelte'
  import { api } from '../lib/api'
  import IconPicker from './IconPicker.svelte'
  import RemoteAdmin from './RemoteAdmin.svelte'

  const box = $derived(app.nodeBox!)
  const n = $derived((app.nodes[box.radio] || []).find((x) => x.node_id === box.node))
  const radio = $derived(app.radios.find((r) => r.id === box.radio))
  const mine = $derived(app.my[box.radio]?.id === box.node)
  const can = $derived(app.me.role !== 'viewer')
  const answers = $derived(app.answers.filter((a) => a.radio_id === box.radio && a.node_id === box.node).slice(0, 8))
  let nickname = $state(''), notes = $state(''), color = $state(''), pin = $state(''), loaded = ''
  $effect(() => {
    if (n && loaded !== box.radio + box.node) {
      loaded = box.radio + box.node
      nickname = n.nickname || ''; notes = n.notes || ''; color = n.color || ''
      pin = n.pin_lat != null ? `${n.pin_lat}, ${n.pin_lon}` : ''
    }
  })
  const path = $derived(`/api/radios/${box.radio}/nodes/${encodeURIComponent(box.node)}`)

  // readings over the last week, one small chart per kind
  const WORDS: Record<string, [string, string]> = { battery: ['Battery', '%'], voltage: ['Voltage', 'V'], snr: ['Signal (SNR)', 'dB'], rssi: ['Signal (RSSI)', 'dBm'], temperature: ['Temperature', '°C'],
    relative_humidity: ['Humidity', '%'], barometric_pressure: ['Air pressure', 'hPa'], channel_utilization: ['Channel utilization', '%'], air_util_tx: ['Transmit airtime', '%'] }
  let history = $state<any[]>([])
  $effect(() => { const p = path; attempt(async () => { const h = await api(p + '/history?hours=168'); if (p === path) history = h }) })
  const charts = $derived.by(() => {
    const keys = [...new Set(history.flatMap((r) => Object.keys(r).filter((k) => k !== 't')))].filter((k) => WORDS[k])
    return keys.map((k) => {
      const pts = history.filter((r) => r[k] != null).map((r) => [r.t, r[k]] as [number, number])
      if (pts.length < 2) return null
      const t0 = pts[0][0], t1 = pts[pts.length - 1][0], lo = Math.min(...pts.map((p) => p[1])), hi = Math.max(...pts.map((p) => p[1]))
      const x = (t: number) => ((t - t0) / (t1 - t0 || 1)) * 300, y = (v: number) => 46 - ((v - lo) / (hi - lo || 1)) * 42
      return { key: k, title: WORDS[k][0], unit: WORDS[k][1], lo, hi, last: pts[pts.length - 1][1], n: pts.length, d: pts.map((p, i) => (i ? 'L' : 'M') + x(p[0]).toFixed(1) + ' ' + y(p[1]).toFixed(1)).join(' ') }
    }).filter(Boolean) as any[]
  })

  async function save(e: Event) {
    e.preventDefault()
    let p: { lat: number; lon: number } | null = null
    if (pin.trim()) {
      const m = pin.split(/[,\s]+/).filter(Boolean).map(Number)
      if (m.length !== 2 || m.some(isNaN) || Math.abs(m[0]) > 90 || Math.abs(m[1]) > 180) return say('Enter the corrected position as latitude, longitude. Example: 46.5, 7.9')
      p = { lat: m[0], lon: m[1] }
    }
    if (await attempt(() => api(path, 'PATCH', { nickname: nickname.trim() || null, notes: notes.trim() || null, color: color || null, pin: p }))) say('Saved.')
  }
  // further abilities of the radio that concern this node: a repeater's or room's sign-in, state and command line; a store-and-forward catch-up
  const extras = $derived(new Set<string>(radio?.about?.extras || []))
  const remote = $derived(extras.has('remote_status') && n && ['repeater', 'room server', 'sensor'].includes(n.role || ''))
  let password = $state(''), command = $state('')
  const call = (method: string, args: object = {}) => attempt(async () => say(String((await api(`/api/radios/${box.radio}/call`, 'POST', { method, args: { node_id: box.node, ...args } })).result)))
  const ask = (name: string) => attempt(async () => say((await api(path + '/tool', 'POST', { name })).text))
  async function forget(alsoRadio: boolean) {
    if (!confirm(`Forget ${nodeName(box.radio, box.node)}? Its stored positions and telemetry are deleted; messages are kept.` + (alsoRadio ? ' It is also removed from the radio\'s own node list.' : ''))) return
    if (await attempt(() => api(path + (alsoRadio ? '?radio=1' : ''), 'DELETE'))) app.nodeBox = null
  }
</script>

<div class="veil" role="presentation" onclick={(e) => { if (e.target === e.currentTarget) app.nodeBox = null }}>
  <div class="card box" role="dialog" aria-label="Node details">
    <div class="row">
      <span class="chip" style="background:{radioColor(box.radio)}">{radioLabel(box.radio)}</span>
      <h2 class="grow ellipsis" style="margin:0">{nodeName(box.radio, box.node)}</h2>
      <button onclick={() => (app.nodeBox = null)} aria-label="Close">×</button>
    </div>
    {#if !n}
      <p class="soft">This node is no longer in the node list.</p>
    {:else}
      <table class="small">
        <tbody>
          <tr><th>ID</th><td class="id">{n.node_id}</td></tr>
          {#if n.long_name}<tr><th>Reported name</th><td>{n.long_name}{n.short_name ? ` (${n.short_name})` : ''}</td></tr>{/if}
          {#if n.hw || n.role}<tr><th>Type</th><td>{[n.hw, n.role].filter(Boolean).join(' · ')}</td></tr>{/if}
          <tr><th>Heard</th><td>{ago(n.last_heard)}{n.hops != null ? (n.hops === 0 ? ', direct' : `, ${n.hops} hop${n.hops > 1 ? 's' : ''} away`) : ''}{n.via === 'mqtt' ? ', via MQTT' : ''}</td></tr>
          {#if n.snr != null}<tr><th>Signal</th><td>SNR {n.snr} dB{n.rssi != null ? `, RSSI ${n.rssi} dBm` : ''}</td></tr>{/if}
          {#if n.battery != null}<tr><th>Battery</th><td class:bad={n.battery <= 15}>{Math.round(n.battery)} %{n.voltage ? `, ${n.voltage.toFixed(2)} V` : ''}</td></tr>{/if}
          <tr><th>Position</th><td>{n.lat != null ? `${n.lat.toFixed(5)}, ${n.lon.toFixed(5)} (${ago(n.pos_time)}${n.precision != null && n.precision < 32 ? ', approximate' : ''})` : 'Not reported'}</td></tr>
        </tbody>
      </table>
      {#if can && !mine}
        <div class="row tools">
          <button onclick={() => { app.tab = 'inbox'; openConv({ radio: box.radio, channel: null, peer: box.node }); app.nodeBox = null }}>Message</button>
          {#each radio?.about?.node_tools || [] as [name, label]}<button onclick={() => ask(name)} disabled={radio?.status?.state !== 'connected'}>{label}</button>{/each}
        </div>
      {/if}
      {#if can && !mine && extras.has('store_forward_history') && radio?.status?.state === 'connected'}
        <div class="row tools"><button onclick={() => attempt(async () => say(String((await api(`/api/radios/${box.radio}/call`, 'POST', { method: 'store_forward_history', args: { server_id: box.node } })).result)))}>Request missed messages from this node (store and forward)</button></div>
      {/if}
      {#if can && remote && radio?.status?.state === 'connected'}
        <h3>{n.role === 'room server' ? 'Room server' : 'Repeater'}</h3>
        <div class="row tools">
          <button onclick={() => call('remote_status')}>Request status</button><button onclick={() => call('remote_neighbours')}>Request neighbors</button>
        </div>
        {#if app.me.role === 'admin'}
          <form class="row small" onsubmit={(e) => { e.preventDefault(); call('remote_login', { password }); password = '' }}>
            <input type="password" bind:value={password} placeholder={n.role === 'room server' ? 'Room password (leave empty for guest access)' : 'Admin password'} autocomplete="off" aria-label="Password" /><button>Sign in</button><button type="button" onclick={() => call('remote_logout')}>Sign out</button>
          </form>
          <form class="row small" onsubmit={(e) => { e.preventDefault(); if (!/^(reboot|erase|password|set |clear)/i.test(command) || confirm(`Send “${command}” to ${nodeName(box.radio, box.node)}?`)) { call('remote_command', { command }); command = '' } }} style="margin-top:0.3em">
            <input bind:value={command} placeholder="Command, for example: get name" maxlength="160" aria-label="Command" />
            {#each ['ver', 'get radio', 'neighbors', 'clock'] as c}<button type="button" onclick={() => call('remote_command', { command: c })}>{c}</button>{/each}<button class="primary">Send</button>
          </form>
        {/if}
        {#if n.role === 'room server'}<p class="small soft">After you sign in, the room's posts appear in the chat with this node, and messages you send there are posted to the room.</p>{/if}
      {/if}
      {#if app.me.role === 'admin' && !mine && extras.has('remote_settings') && radio?.status?.state === 'connected'}
        <details><summary>Manage this node remotely via {radio?.label}</summary><RemoteAdmin radio={box.radio} node={box.node} /></details>
      {/if}
      {#if answers.length}
        <h3>Responses</h3>
        {#each answers as a}
          <div class="small" class:bad={!a.ok}><span class="soft">{clock(a.t || Date.now() / 1000)}</span>
            {#if a.rows && a.tool !== 'telemetry'}{#each a.rows as r}<span class="kv">{r.label}: {r.value}</span>{/each}{:else if a.hops}{a.hops.map((h: any) => nodeName(box.radio, h.id) + (h.snr != null ? ` (${h.snr} dB)` : '')).join(' → ')}{:else}{a.text}{/if}</div>
        {/each}
      {/if}
      {#if charts.length}
        <h3>Last 7 days</h3>
        {#each charts as c (c.key)}
          <div class="chart small"><div class="row"><span class="grow">{c.title}</span><span class="soft">{+c.lo.toFixed(2)} to {+c.hi.toFixed(2)} {c.unit} · latest {+c.last.toFixed(2)} {c.unit}</span></div>
            <svg viewBox="0 0 300 50" preserveAspectRatio="none" role="img" aria-label={c.title + ' over the last week'}><path d={c.d} fill="none" stroke="var(--accent)" stroke-width="1.5" vector-effect="non-scaling-stroke" /></svg></div>
        {/each}
      {/if}
      {#if can}
        <form onsubmit={save}>
          <label for="nb-n">Nickname</label><input id="nb-n" bind:value={nickname} maxlength="40" />
          <span class="lbl">Tags</span>
          <div class="tags">
            {#each [...STANDARD_TAGS, ...tagsOf(n).filter((x) => !STANDARD_TAGS.includes(x))] as t}
              <button type="button" class="tagb" class:on={tagsOf(n).includes(t)} onclick={() => attempt(() => api(path, 'PATCH', { tags: tagsOf(n).includes(t) ? tagsOf(n).filter((x) => x !== t) : [...tagsOf(n), t] }))}>{t}</button>
            {/each}
            <input placeholder="+ custom tag" maxlength="24" aria-label="Custom tag" style="width:9em" onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); const v = e.currentTarget.value.trim(); if (v) attempt(() => api(path, 'PATCH', { tags: [...tagsOf(n), v] })); e.currentTarget.value = '' } }} />
          </div>
          <span class="lbl">Icon and picture</span>
          <IconPicker icon={n.icon || ''} picture={n.picture || ''} canEdit={true} uploadTo={path + '/picture'}
            onIcon={(i) => attempt(() => api(path, 'PATCH', { icon: i || null }))} onPicture={(name) => { if (name === null) attempt(() => api(path + '/picture', 'DELETE')) }} />
          <label for="nb-o">Notes</label><textarea id="nb-o" bind:value={notes} rows="2"></textarea>
          <label for="nb-p">Corrected position (latitude, longitude). Leave empty to use the position the node reports.</label><input id="nb-p" bind:value={pin} placeholder="46.5, 7.9" />
          <div class="row" style="margin-top:0.7em">
            <label class="row" style="margin:0"><input type="checkbox" checked={!!n.owned} onchange={(e) => attempt(() => api(path, 'PATCH', { owned: e.currentTarget.checked ? 1 : 0 }))} style="width:auto" /> Personal node</label>
            <label class="row" style="margin:0"><input type="checkbox" checked={!!n.team} onchange={(e) => attempt(() => api(path, 'PATCH', { team: e.currentTarget.checked ? 1 : 0 }))} style="width:auto" /> Team member</label>
            <label class="row" style="margin:0">Color <input type="color" value={color || radioColor(box.radio)} onchange={(e) => (color = e.currentTarget.value)} style="width:3em;padding:0" /></label>
            {#if color}<button type="button" onclick={() => (color = '')}>Default color</button>{/if}
            <span class="grow"></span><button class="primary">Save</button>
          </div>
        </form>
        <div class="row" style="margin-top:0.8em">
          <button class="danger" onclick={() => forget(false)}>Forget this node…</button>
          {#if radio?.protocol === 'meshcore' || radio?.protocol === 'meshtastic'}<button class="danger" onclick={() => forget(true)}>Forget and remove from radio…</button>{/if}
        </div>
      {/if}
    {/if}
  </div>
</div>

<style>
  .tags { display: flex; flex-wrap: wrap; gap: 0.3em; align-items: center; } .tagb { border-radius: 999px; padding: 0.1em 0.7em; font-size: 0.9em; } .tagb.on { background: var(--accent); border-color: var(--accent); color: #fff; }
  .lbl { display: block; font-size: 0.9em; color: var(--soft); margin: 0.7em 0 0.2em; }
  .veil { position: fixed; inset: 0; background: rgba(0, 0, 0, 0.45); display: grid; place-items: center; z-index: 40; padding: 0.6em; }
  .box { width: min(34em, 100%); max-height: 92vh; overflow-y: auto; }
  table { border-collapse: collapse; margin: 0.6em 0; } th { text-align: left; color: var(--soft); font-weight: normal; padding: 0.1em 0.8em 0.1em 0; vertical-align: top; white-space: nowrap; }
  .id { overflow-wrap: anywhere; font-family: ui-monospace, monospace; }
  .tools { flex-wrap: wrap; margin: 0.4em 0; }
  .kv { display: inline-block; margin-right: 0.8em; }
  .chart svg { width: 100%; height: 3.2em; background: var(--bg); border: 1px solid var(--line); border-radius: 4px; }
</style>
