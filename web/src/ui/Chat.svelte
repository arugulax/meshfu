<script lang="ts">
  import NodeLink from './NodeLink.svelte'
  import { tick } from 'svelte'
  import { app, attempt, say, convTitle, nodeName, radioColor, radioLabel, clock } from '../lib/state.svelte'
  import { api } from '../lib/api'
  import { prefs, timeText, dateText } from '../lib/prefs.svelte'

  let text = $state(''), busy = $state(false), box: HTMLDivElement | undefined = $state()
  let replyTo = $state<any>(null), picking = $state<number | null>(null)
  // a draft is kept per conversation in this browser, so a half-typed line survives a look elsewhere
  const draftKey = (c: any) => 'meshfu-draft-' + c.radio + '|' + (c.peer ?? c.channel)
  let draftOf = ''
  $effect(() => { if (conv && draftKey(conv) !== draftOf) { draftOf = draftKey(conv); text = localStorage.getItem(draftOf) || ''; replyTo = null } })
  $effect(() => { if (draftOf) { if (text) localStorage.setItem(draftOf, text); else localStorage.removeItem(draftOf) } })
  let later = $state(false), when = $state(''), every = $state(0)
  const mine = $derived(app.scheduled.filter((r) => conv && r.radio_id === conv.radio && (conv.peer ? r.peer === conv.peer : r.peer == null && r.channel === conv.channel)))
  async function schedule() {
    if (!conv || !text.trim()) return
    const at = when ? new Date(when).getTime() / 1000 : 0
    if (!at && !every) return
    const out = await attempt(() => api('/api/scheduled', 'POST', { radio: conv.radio, text, at, every_s: every, ...(conv.peer ? { peer: conv.peer } : { channel: conv.channel }) }))
    if (out) { text = ''; later = false; when = ''; every = 0 }
  }
  async function saveMacro() { if (text.trim()) { const out = await attempt(() => api('/api/macros/mine', 'PUT', { macros: [...app.myMacros, text.trim()] })); if (out) { app.myMacros = out; say('Saved to your quick responses.') } } }
  const quick = $derived([...app.myMacros, ...app.macros.filter((m) => !app.myMacros.includes(m))])
  const QUICK = ['👍', '❤️', '😂', '👀', '✅', '❌', '🙏', '🚩']
  // a reaction is a message that answers another one with a single emoji: shown under its target, not as a line of its own
  const reactions = $derived.by(() => {
    const by: Record<string, Record<string, string[]>> = {}
    for (const m of app.messages) if (m.emoji && m.reply_to) ((by[m.reply_to] ||= {})[m.text] ||= []).push(m.direction === 'tx' ? 'You' : nodeName(m.radio_id, m.from_id, m.from_name))
    return by
  })
  const allLines = $derived(app.messages.filter((m) => !(m.emoji && m.reply_to)))
  const lines = $derived(prefs.msgLimit > 0 ? allLines.slice(-prefs.msgLimit) : allLines)      // the newest ones, when this device limits how many are shown
  const quoted = (m: any) => (m.reply_to ? app.messages.find((x) => x.packet_id === m.reply_to) : null)
  const conv = $derived(app.conv)
  // translation (the Translation plugin): incoming messages are translated once each, on the server, and the result is kept for this visit
  const trPlugin = $derived(app.plugins.find((p) => p.id === 'translate' && p.enabled))
  const trTo = $derived(!trPlugin ? '' : trPlugin.values.to === 'page' ? prefs.lang.slice(0, 2) : trPlugin.values.to)
  let trLangs = $state<string[]>([]), trNames = $state<Record<string, string>>({})
  $effect(() => { if (trPlugin) attempt(async () => { const st = await api('/api/translate'); trLangs = st.languages; trNames = st.names }) })
  $effect(() => {
    if (!trPlugin?.values.auto || !trTo) return
    for (const m of app.messages.slice(-40)) {
      if (m.direction !== 'rx' || m.emoji || app.tr[m.id] !== undefined || (m.text || '').length < 6) continue
      app.tr[m.id] = null
      api('/api/translate', 'POST', { text: m.text, to: trTo }).then((r) => { app.tr[m.id] = r }, () => { /* left untranslated */ })
    }
  })
  // quick responses can hold fields in braces that are filled in when the response is inserted:
  //   {node} {hops} {snr} {rssi}  from the message being replied to (or the last one received here)
  //   {town} {coords} {time} {date} {me}  from this server: nearest place, position, the clock, this radio's name
  const FIELD = /[{<]\s*(node|name|hops|snr|rssi|town|coords|position|time|date|me)\s*[}>]/gi
  async function fillQuick(template: string) {
    if (!FIELD.test(template)) { FIELD.lastIndex = 0; text = template; return }
    FIELD.lastIndex = 0
    const m = replyTo || [...app.messages].reverse().find((x) => x.direction === 'rx')
    const fix = app.location?.fix
    let town = ''
    if (/[{<]\s*town\s*[}>]/i.test(template) && fix) town = ((await api(`/api/places/near?lat=${fix.lat}&lon=${fix.lon}&limit=1&km=50`).catch(() => []))[0]?.name) || ''
    const now = new Date()
    const value: Record<string, string> = {
      node: m ? nodeName(m.radio_id, m.from_id, m.from_name) : '', name: m ? nodeName(m.radio_id, m.from_id, m.from_name) : '',
      hops: m?.hops == null ? '' : m.hops === 0 ? 'direct' : m.hops + (m.hops === 1 ? ' hop' : ' hops'), snr: m?.snr == null ? '' : m.snr + ' dB', rssi: m?.rssi == null ? '' : m.rssi + ' dBm',
      town, coords: fix ? fix.lat.toFixed(5) + ', ' + fix.lon.toFixed(5) : '', position: fix ? fix.lat.toFixed(5) + ', ' + fix.lon.toFixed(5) : '',
      time: timeText(now), date: dateText(now), me: conv ? app.my[conv.radio]?.name || '' : '',
    }
    const missing: string[] = []
    text = template.replace(FIELD, (_all, k) => { const v = value[k.toLowerCase()]; if (!v) missing.push(k.toLowerCase()); return v || '?' })
    if (missing.length) say('Could not fill in: ' + [...new Set(missing)].join(', ') + '. Check the message before sending.')
  }
  function addCoords() {
    const fix = app.location?.fix
    if (!fix) { say('This server has no position.'); return }
    text = (text ? text.replace(/\s+$/, '') + ' ' : '') + fix.lat.toFixed(5) + ', ' + fix.lon.toFixed(5)
  }
  async function translateDraft(to: string) {
    if (!text.trim()) return
    const r = await attempt(() => api('/api/translate', 'POST', { text, to, from: trTo && trTo !== to ? trTo : undefined }))
    if (r?.text) { text = r.text; say(`Translated into ${trNames[to] || to}. Check it before sending.`) } else if (r) say('Nothing to translate: it already seems to be in that language.')
  }
  const radio = $derived(app.radios.find((r) => r.id === conv?.radio))
  const caps = $derived(new Set<string>(radio?.about?.capabilities || []))
  const limit = $derived(radio?.about?.max_text || 200)
  const used = $derived(new TextEncoder().encode(text).length)
  const canSend = $derived(app.me.role !== 'viewer' && radio?.status?.state === 'connected')

  $effect(() => { void app.messages.length; tick().then(() => box?.scrollTo(0, box.scrollHeight)) })

  async function send(e: Event) {
    e.preventDefault()
    if (!conv || !text.trim() || used > limit) return
    busy = true
    const body: any = conv.peer ? { text, peer: conv.peer } : { text, channel: conv.channel }
    if (replyTo?.packet_id) body.reply_to = replyTo.packet_id
    const ok = await attempt(() => api(`/api/radios/${conv.radio}/messages`, 'POST', body))
    if (ok) { text = ''; replyTo = null }
    busy = false
  }
  async function react(m: any, emoji: string) {
    picking = null
    if (!conv || !m.packet_id) return
    await attempt(() => api(`/api/radios/${conv.radio}/messages`, 'POST', { text: emoji, emoji: true, reply_to: m.packet_id, ...(conv.peer ? { peer: conv.peer } : { channel: conv.channel }) }))
  }
  const again = (m: any) => { text = m.text; replyTo = null }
  async function clearAll() {
    if (!conv || !confirm('Delete all stored messages in this conversation? Nothing is sent and the radio is not changed.')) return
    await attempt(() => api(`/api/radios/${conv.radio}/messages?` + (conv.peer ? 'peer=' + encodeURIComponent(conv.peer) : 'channel=' + conv.channel), 'DELETE'))
  }

  function mark(ack: string | null): [string, string] {
    if (!ack || ack === 'pending') return ['…', 'Waiting for the radio']
    if (ack === 'sent') return ['✓', 'Sent by the radio']
    if (ack === 'delivered') return ['✓✓', 'Delivered to the recipient']
    return ['!', ack]
  }
</script>

{#if !conv}
  <div class="empty soft">Select a conversation.</div>
{:else}
  <section class="chat">
    <div class="top row">
      <span class="via" style="background:{radioColor(conv.radio)}" title="The radio this conversation uses">{radioLabel(conv.radio)}</span>
      <strong class="grow ellipsis">{convTitle(conv)}</strong>
      <span class="soft small">{conv.peer ? 'Direct' : 'Channel'}</span>
      {#if app.me.role !== 'viewer'}<button class="small" onclick={clearAll} title="Delete stored messages">🗑</button>{/if}
    </div>
    <div class="list" bind:this={box}>
      {#each lines as m (m.id)}
        <div class="msg" class:tx={m.direction === 'tx'}>
          <div class="meta small soft">
            {#if m.direction === 'rx'}<NodeLink radio={m.radio_id} node={m.from_id} name={m.from_name} /> · {/if}{clock(m.t)}
            {#if m.direction === 'rx' && m.hops != null} · {m.hops === 0 ? 'direct' : m.hops + ' hop' + (m.hops > 1 ? 's' : '')}{/if}
            {#if m.via === 'mqtt'} · MQTT{/if}{#if m.relay} · bridged{/if}
          </div>
          <div class="bubble" class:failed={m.ack?.startsWith('failed')}>
            {#if m.reply_to}<div class="quote small">{#if quoted(m)}{#if quoted(m).direction === 'tx'}You{:else}<NodeLink radio={m.radio_id} node={quoted(m).from_id} name={quoted(m).from_name} />{/if}: <span translate="no">{quoted(m).text}</span>{:else}Earlier message{/if}</div>{/if}
            <span translate="no">{m.text}</span>
            {#if app.tr[m.id]?.text}<div class="tr" title={'Translated from ' + (app.tr[m.id].from_name || app.tr[m.id].from) + ' on this server. The original is above.'}>🌐 <span translate="no">{app.tr[m.id].text}</span> <span class="small soft">({app.tr[m.id].from_name || app.tr[m.id].from})</span></div>{/if}
            {#if m.direction === 'tx'}<span class="ack" title={mark(m.ack)[1]}>{mark(m.ack)[0]}</span>{/if}
          </div>
          {#if reactions[m.packet_id]}<div class="reacts small">{#each Object.entries(reactions[m.packet_id]) as [e, who]}<span title={who.join(', ')}>{e}{who.length > 1 ? ' ' + who.length : ''}</span>{/each}</div>{/if}
          {#if m.ack?.startsWith('failed')}<div class="small bad">Not delivered: {m.ack.slice(8)} <button class="small" onclick={() => again(m)}>Resend</button></div>{/if}
          {#if canSend && m.packet_id}
            <div class="acts small">
              {#if caps.has('replies')}<button onclick={() => (replyTo = m)}>Reply</button>{/if}
              {#if caps.has('reactions')}<button onclick={() => (picking = picking === m.id ? null : m.id)}>React</button>{/if}
              {#if picking === m.id}<span class="pick">{#each QUICK as e}<button onclick={() => react(m, e)}>{e}</button>{/each}</span>{/if}
            </div>
          {/if}
        </div>
      {:else}
        <p class="soft" style="text-align:center">No messages yet.</p>
      {/each}
    </div>
    {#if replyTo}<div class="replying small row"><span class="grow ellipsis">Replying to: {replyTo.text}</span><button onclick={() => (replyTo = null)}>×</button></div>{/if}
    {#if mine.length}
      <div class="sched small">{#each mine as r (r.id)}<div class="row"><span class="grow ellipsis">{r.enabled ? (r.every_s ? `Every ${Math.round(r.every_s / 60)} min, next ${clock(r.at)}` : `At ${clock(r.at)}`) : (r.last_result || 'Off')}: {r.text}</span>
        {#if canSend}<button class="small" onclick={() => attempt(() => api('/api/scheduled/' + r.id, 'DELETE'))}>×</button>{/if}</div>{/each}</div>
    {/if}
    {#if canSend && quick.length}
      <div class="macros small">{#each quick as m}<span class="macro"><button onclick={() => fillQuick(m)} title="Insert this message (fields in braces are filled in)">{m}</button></span>{/each}
        <button class="edit" onclick={() => { app.settingsTab = 'quick'; app.tab = 'look' }} title="Manage quick responses" aria-label="Manage quick responses">✎</button></div>
    {/if}
    {#if later}
      <div class="row small sched" style="flex-wrap:wrap">Send at <input type="datetime-local" bind:value={when} style="width:auto" aria-label="Send time" />
        or every <select bind:value={every} style="width:auto" aria-label="Repeat"><option value={0}>(once)</option><option value={900}>15 min</option><option value={1800}>30 min</option><option value={3600}>1 hour</option><option value={21600}>6 hours</option><option value={86400}>1 day</option></select>
        <button class="primary" onclick={schedule} disabled={!text.trim() || used > limit || (!when && !every)}>Schedule</button><button onclick={saveMacro} disabled={!text.trim()}>Save as quick message</button></div>
    {/if}
    <form class="row send" onsubmit={send}>
      <input class="grow" bind:value={text} placeholder={canSend ? 'Message' : radio?.status?.state !== 'connected' ? 'Radio not connected' : 'Read-only'} disabled={!canSend} maxlength="600" />
      {#if trPlugin && canSend && trLangs.length > 1}
        <select class="trsel" value="" onchange={(e) => { const to = e.currentTarget.value; e.currentTarget.value = ''; if (to) translateDraft(to) }} aria-label="Translate what you wrote" title="Translate what you wrote before sending">
          <option value="">🌐</option>{#each trLangs.filter((l) => l !== trTo) as l}<option value={l}>Translate into {trNames[l] || l}</option>{/each}{#if trTo}<option value={trTo}>Translate into {trNames[trTo] || trTo}</option>{/if}</select>
      {/if}
      <span class="small" class:bad={used > limit} class:soft={used <= limit}>{used}/{limit}</span>
      <button type="button" onclick={addCoords} disabled={!canSend} title="Add this server's coordinates to the message" aria-label="Add coordinates">📍</button>
      {#if conv && !conv.peer && app.upkeep?.mecp?.buttons !== false}<button type="button" onclick={() => { app.mecpFor = conv.radio + '|' + conv.channel; app.tab = 'incident' }} disabled={!canSend} title="Send an emergency report (MECP) on this channel" aria-label="Emergency report">🚨</button>{/if}
      <button type="button" onclick={() => (later = !later)} disabled={!canSend} title="Schedule, repeat, or save as a quick message">⏱</button>
      <button class="primary" disabled={!canSend || busy || !text.trim() || used > limit}>Send</button>
    </form>
  </section>
{/if}

<style>
  .empty { flex: 1; display: grid; place-items: center; }
  .chat { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; background: var(--panel); }
  .top { padding: 0.6em 0.8em; border-bottom: 1px solid var(--line); }
  .list { flex: 1; min-height: 0; overflow-y: scroll; padding: 0.8em; display: flex; flex-direction: column; gap: 0.5em; }
  .list > :first-child { margin-top: auto; }
  .msg { max-width: 80%; align-self: flex-start; }
  .msg.tx { align-self: flex-end; text-align: right; }
  .bubble { display: inline-block; text-align: left; background: var(--bg); border: 1px solid var(--line); border-radius: 10px; padding: 0.4em 0.7em; white-space: pre-wrap; overflow-wrap: anywhere; }
  .tx .bubble { background: color-mix(in srgb, var(--accent) 18%, var(--panel)); }
  .bubble.failed { border-color: var(--bad); }
  .ack { margin-left: 0.5em; font-size: 0.8em; color: var(--soft); }
  .send { padding: 0.6em; border-top: 1px solid var(--line); }
  .quote { border-left: 3px solid var(--accent); padding-left: 0.5em; margin-bottom: 0.3em; color: var(--soft); }
  .reacts span { border: 1px solid var(--line); border-radius: 999px; padding: 0 0.4em; margin-right: 0.3em; background: var(--panel); }
  .acts { visibility: hidden; height: 1.6em; } .msg:hover .acts, .msg:focus-within .acts, :global(:root[data-actions="1"]) .acts { visibility: visible; }
  :global(:root[data-compact="1"]) .msg { margin: 0.1em 0; } :global(:root[data-compact="1"]) .bubble { padding: 0.15em 0.5em; } :global(:root[data-compact="1"]) .acts { height: 1.1em; } :global(:root[data-compact="1"]) .meta { font-size: 0.75em; }
  .acts button, button.small { padding: 0 0.4em; font-size: 0.85em; } .pick button { border: 0; background: none; font-size: 1.2em; padding: 0 0.15em; }
  .trsel { width: 3.4em; padding: 0.3em 0.2em; }
  .tr { margin-top: 0.3em; padding-top: 0.3em; border-top: 1px dashed var(--line); font-style: italic; }
  .via { color: #fff; border-radius: 999px; padding: 0.1em 0.7em; font-size: 0.85em; font-weight: 600; white-space: nowrap; text-shadow: 0 0 2px rgba(0, 0, 0, 0.6); }
  .sched { padding: 0.3em 0.8em; border-top: 1px solid var(--line); background: var(--bg); } .macros { padding: 0.3em 0.6em; display: flex; flex-wrap: wrap; gap: 0.3em; border-top: 1px solid var(--line); }
  .macro { border: 1px solid var(--line); border-radius: 999px; overflow: hidden; display: inline-flex; } .macro button { border: 0; border-radius: 0; padding: 0.1em 0.5em; } .edit { border: 0; background: none; padding: 0 0.4em; }
  .replying { padding: 0.3em 0.8em; background: var(--bg); border-top: 1px solid var(--line); }
</style>
