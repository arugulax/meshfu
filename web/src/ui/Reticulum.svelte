<script lang="ts">
  // The Reticulum plugin's pane: files, pages and the node that holds messages. All of it goes through the chosen
  // Reticulum radio; nothing here reaches the internet by itself.
  import { onDestroy } from 'svelte'
  import { app, attempt, say, nodeName, ago, taps } from '../lib/state.svelte'
  import { api } from '../lib/api'
  import { micron, linkTarget, type Line } from '../lib/micron'

  const radios = $derived(app.radios.filter((r) => r.protocol === 'reticulum'))
  let rid = $state('')
  $effect(() => { if (!radios.some((r) => r.id === rid)) rid = radios[0]?.id || '' })
  const up = $derived(radios.find((r) => r.id === rid)?.status?.state === 'connected')
  const can = $derived(app.me.role !== 'viewer')
  let view = $state<'pages' | 'files' | 'hold'>('pages')
  const call = async (method: string, args: object = {}) => (await api(`/api/radios/${rid}/call`, 'POST', { method, args })).result

  // ---- pages
  let hosts = $state<any[]>([]), at = $state<{ node: string; path: string } | null>(null), lines = $state<Line[]>([]), waiting = $state(0), trouble = $state(''), back = $state<{ node: string; path: string }[]>([])
  async function loadHosts() { if (rid && up && can) hosts = (await attempt(() => call('page_nodes'))) || [] }
  async function open(node: string, path = '/page/index.mu', keep = true) {
    trouble = ''
    const out = await attempt(() => call('page_ask', { node, path }))
    if (!out) return
    if (keep && at) back.push(at)
    waiting = out.ask; at = { node, path }
    if (path.startsWith('/page/')) lines = []
    if (early[out.ask]) { const d = early[out.ask]; delete early[out.ask]; got(d) }      // on a fast link the answer can be here already
  }
  function follow(link: string) {
    const t = at && linkTarget(link, at.node)
    if (t) open(t.node, t.path, t.path.startsWith('/page/')); else say('This link type is not supported.')
  }
  let early: Record<number, any> = {}
  function got(d: any) {
    waiting = 0
    if (!d.ok) trouble = d.error || 'No response.'
    else if (d.file) { say(`Downloaded "${d.file.name}". Find it under Files.`); loadFiles(); at = back.pop() || at }
    else lines = micron(d.text)
  }
  // ---- files
  let files = $state<any[]>([]), peer = $state(''), note = $state(''), picker = $state<HTMLInputElement>(), sending = $state(false)
  async function loadFiles() { if (rid && up) files = (await attempt(() => api(`/api/radios/${rid}/files`))) || [] }
  const peers = $derived((app.nodes[rid] || []).filter((n) => n.node_id !== app.my[rid]?.id).sort((a, b) => (b.last_heard || 0) - (a.last_heard || 0)))
  async function send() {
    const f = picker?.files?.[0]
    if (!f || !peer) return
    if (f.size > 512 * 1024) { say('Files can be up to 512 KB.'); return }
    sending = true
    const bytes = new Uint8Array(await f.arrayBuffer())
    let bin = ''
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
    if (await attempt(() => api(`/api/radios/${rid}/files`, 'POST', { peer, name: f.name, data_b64: btoa(bin), text: note }))) { say('Sent. The chat shows when it is delivered.'); note = ''; if (picker) picker.value = '' }
    sending = false
  }
  const size = (n: number) => (n < 1024 ? n + ' bytes' : n < 1048576 ? Math.round(n / 1024) + ' KB' : (n / 1048576).toFixed(1) + ' MB')
  // ---- the holding node
  let hold = $state<any>(null), manual = $state('')
  async function loadHold() { if (rid && up && can) hold = await attempt(() => call('propagation')) }
  const choose = async (node: string | null) => { hold = (await attempt(() => call('set_propagation', { node }))) || hold }

  $effect(() => { void rid; void up; at = null; lines = []; back = []; loadHosts(); loadFiles(); loadHold() })
  const tap = (e: { radio: string | null; kind: string; data: any }) => {
    if (e.radio !== rid) return
    if (e.kind === 'page_nodes') loadHosts()
    else if (e.kind === 'files') { loadFiles(); say('File received from ' + nodeName(rid, e.data.peer)) }
    else if (e.kind === 'page') { if (e.data.ask === waiting) got(e.data); else early[e.data.ask] = e.data }
  }
  taps.add(tap)
  onDestroy(() => taps.delete(tap))
</script>

<div class="page">
  <div class="row">
    <h2 style="margin:0">Reticulum</h2>
    {#if radios.length > 1}<select bind:value={rid} style="width:auto" aria-label="Radio">{#each radios as r}<option value={r.id}>{r.label}</option>{/each}</select>{/if}
    <span class="grow"></span>
    {#each [['pages', 'Pages'], ['files', 'Files'], ['hold', 'Propagation node']] as [id, title]}<button class:primary={view === id} onclick={() => (view = id as typeof view)}>{title}</button>{/each}
  </div>
  {#if !radios.length}<p class="soft">No Reticulum radio added. Add one under Radios (format: rns:HOST:PORT).</p>
  {:else if !up}<p class="soft">The Reticulum radio is not connected.</p>
  {:else if view === 'pages'}
    {#if !can}<p class="soft">Reading pages requires the operator role, because each page is requested over the air.</p>{:else}
    <div class="cols">
      <div class="card hosts">
        <h3>Nodes serving pages</h3>
        {#each hosts as h (h.id)}
          <button class="host" class:on={at?.node === h.id} onclick={() => { back = []; open(h.id, '/page/index.mu', false) }}><strong class="ellipsis">{h.name}</strong><span class="small soft">heard {ago(h.t)}{h.hops != null ? ` · ${h.hops} hop${h.hops === 1 ? '' : 's'}` : ''}</span></button>
        {:else}<p class="soft small">None heard yet. A node appears here after it announces itself, which can take a while.</p>{/each}
      </div>
      <div class="card reader">
        {#if at}
          <div class="row small bar"><button onclick={() => { const b = back.pop(); if (b) open(b.node, b.path, false) }} disabled={!back.length}>← Back</button>
            <button onclick={() => at && open(at.node, at.path, false)}>Reload</button><code class="grow ellipsis">{at.node.slice(0, 8)}…{at.path}</code></div>
          {#if trouble}<p class="bad">{trouble}</p>
          {:else if waiting}<p class="soft">Requesting the page… Over a slow link this can take a minute.</p>
          {:else}
            <div class="mu">
              {#each lines as l}
                {#if l.kind === 'rule'}<hr />
                {:else}
                  <div class={l.kind === 'heading' ? 'h h' + Math.min(3, l.level || 1) : 'l'} style={l.align ? `text-align:${l.align}` : ''}>
                    {#each l.parts as p}{#if p.link}<button class="lnk" onclick={() => follow(p.link!)}>{p.text}</button>{:else}<span style="{p.bold ? 'font-weight:700;' : ''}{p.italic ? 'font-style:italic;' : ''}{p.under ? 'text-decoration:underline;' : ''}{p.color ? `color:${p.color};` : ''}">{p.text}</span>{/if}{/each}{#if !l.parts.length}&nbsp;{/if}
                  </div>
                {/if}
              {/each}
            </div>
          {/if}
        {:else}<p class="soft">Select a node to read its pages. Pages are text written by other people. Their links lead only to other pages and files on Reticulum.</p>{/if}
      </div>
    </div>{/if}
  {:else if view === 'files'}
    {#if can}
      <div class="card">
        <h3>Send file</h3>
        <div class="row wrap">
          <select bind:value={peer} aria-label="To" style="width:auto;max-width:16em"><option value="">To…</option>{#each peers as n}<option value={n.node_id}>{nodeName(rid, n.node_id)}</option>{/each}</select>
          <input type="file" bind:this={picker} aria-label="File" style="width:auto" />
          <input bind:value={note} placeholder="Note (optional)" aria-label="Note" class="grow" maxlength="500" />
          <button class="primary" onclick={send} disabled={!peer || sending}>{sending ? 'Sending…' : 'Send'}</button>
        </div>
        <p class="small soft">Up to 512 KB. Over a radio link, even a small file can take minutes. The chat with that peer shows when it has been delivered.</p>
      </div>
    {/if}
    <div class="card">
      <h3>Received and downloaded files</h3>
      {#each files as f (f.id)}
        <div class="row line"><span class="grow ellipsis">{f.name}</span><span class="small soft">{size(f.size)} · {ago(f.t)}</span>
          <a class="button" href={`/api/radios/${rid}/files/${f.id}`} download={f.name}>Download</a>
          {#if can}<button class="danger" onclick={async () => { await attempt(() => api(`/api/radios/${rid}/files/${f.id}`, 'DELETE')); loadFiles() }}>Delete</button>{/if}</div>
      {:else}<p class="soft">No files yet.</p>{/each}
      <p class="small soft">Files from other people are untrusted. They are saved exactly as received and never opened here. Treat them as you would an attachment from a stranger.</p>
    </div>
  {:else}
    {#if !can}<p class="soft">This requires the operator role.</p>{:else}
    <div class="card">
      <h3>Propagation node</h3>
      <p class="small soft">A propagation node stores messages for peers that are offline, and each peer retrieves its messages later. Use "Sync now" to retrieve messages waiting for this radio.</p>
      <p>{#if hold?.node}Selected: <code>{hold.node}</code> <button onclick={() => choose(null)}>Clear</button> <button class="primary" onclick={async () => { const t = await attempt(() => call('sync')); if (t) say(t) }}>Sync now</button>{:else}<span class="soft">None selected. Messages to offline peers will fail.</span>{/if}</p>
      {#each hold?.heard || [] as h (h.id)}
        <div class="row line"><span class="grow ellipsis">{h.name} <code class="small soft">{h.id.slice(0, 12)}…</code></span><span class="small soft">heard {ago(h.t)}{h.hops != null ? ` · ${h.hops} hops` : ''}</span>
          <button onclick={() => choose(h.id)} disabled={hold?.node === h.id}>{hold?.node === h.id ? 'Selected' : 'Select'}</button></div>
      {:else}<p class="soft small">No propagation nodes heard yet.</p>{/each}
      <form class="row" onsubmit={(e) => { e.preventDefault(); if (/^[0-9a-fA-F]{32}$/.test(manual.trim())) { choose(manual.trim().toLowerCase()); manual = '' } else say('An address is 32 hexadecimal characters.') }}>
        <input bind:value={manual} placeholder="Or enter an address" aria-label="Propagation node address" class="grow" /><button>Select</button></form>
    </div>{/if}
  {/if}
</div>

<style>
  .page { flex: 1; overflow-y: auto; padding: 1em; display: flex; flex-direction: column; gap: 0.8em; min-width: 0; }
  .cols { display: flex; gap: 0.8em; align-items: flex-start; flex: 1; min-height: 0; } .hosts { width: 17em; flex: none; } .reader { flex: 1; min-width: 0; }
  .host { display: flex; flex-direction: column; width: 100%; text-align: left; margin-bottom: 0.3em; } .host.on { border-color: var(--accent); }
  .bar { margin-bottom: 0.6em; }
  .mu { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 0.92em; white-space: pre-wrap; overflow-wrap: anywhere; }
  .h { font-weight: 700; margin: 0.5em 0 0.2em; } .h1 { font-size: 1.25em; } .h2 { font-size: 1.1em; }
  .lnk { border: 0; background: none; padding: 0; color: var(--accent); text-decoration: underline; font: inherit; }
  .line { padding: 0.3em 0; border-bottom: 1px solid var(--line); } .wrap { flex-wrap: wrap; }
  .button { border: 1px solid var(--line); border-radius: 6px; padding: 0.3em 0.7em; text-decoration: none; color: var(--ink); }
  @media (max-width: 800px) { .cols { flex-direction: column; } .hosts { width: 100%; } }
</style>
