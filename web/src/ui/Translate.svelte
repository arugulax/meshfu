<script lang="ts">
  // The Translation plugin's pane: what is installed, a box to try it, and how to add languages.
  import { onMount } from 'svelte'
  import { app, attempt } from '../lib/state.svelte'
  import { api } from '../lib/api'
  import { prefs } from '../lib/prefs.svelte'
  import OptionsForm from './OptionsForm.svelte'

  let st = $state<any>(null), text = $state(''), to = $state(''), out = $state<any>(null), busy = $state(false)
  const plugin = $derived(app.plugins.find((p) => p.id === 'translate'))
  onMount(async () => { st = await attempt(() => api('/api/translate')); to = prefs.lang.slice(0, 2) })
  async function go(e: Event) {
    e.preventDefault(); busy = true
    out = await attempt(() => api('/api/translate', 'POST', { text, to }))
    busy = false
  }
</script>

<div class="page">
  <h2>Translation</h2>
  <p class="small soft">Messages are translated on this server. Nothing is sent to the internet. In chats, a translated message always shows the original above the translation, and what you write can be translated before you send it (the 🌐 button beside the message box).</p>
  {#if st}
    <div class="card">
      <h3>Installed</h3>
      {#if !st.engine}<p class="bad">The translation engine is not installed on this server. An administrator can install it with: <code>pip install ctranslate2 sentencepiece py3langid</code></p>{/if}
      {#each st.pairs as p}<span class="chip pair">{p.name}</span>{:else}<p class="soft">No language models are installed.</p>{/each}
      <p class="small soft">To add languages, run on the server while it has internet: <code>meshfu translate fetch es fr de</code> (language codes; each language is two downloads of roughly 60 to 100 MB). Models come from the Argos Translate project.</p>
    </div>
    {#if plugin}<div class="card"><h3>Options</h3><OptionsForm {plugin} /><p class="small soft">An AI translation service can be added as another engine later; none is configured.</p></div>{/if}
    <form class="card" onsubmit={go}>
      <h3>Try it</h3>
      <textarea bind:value={text} rows="3" maxlength="1000" placeholder="Type or paste text in any installed language" aria-label="Text to translate"></textarea>
      <div class="row" style="margin-top:0.5em"><label class="row" style="margin:0">Into <select bind:value={to} style="width:auto">{#each st.languages as l}<option value={l}>{st.names[l] || l}</option>{/each}</select></label>
        <button class="primary" disabled={busy || !text.trim()}>{busy ? 'Translating…' : 'Translate'}</button></div>
      {#if out}
        <p class="result">{#if out.text}{out.text}{:else if out.same}Already in {st.names[out.to] || out.to}.{:else}The language could not be determined with confidence (short messages are hard to identify), so it was left as it is.{/if}</p>
        {#if out.text}<p class="small soft">Detected: {st.names[out.from] || out.from}</p>{/if}
      {/if}
    </form>
    <p class="small soft">Machine translation makes mistakes, especially with short messages, names, call signs and abbreviations. For anything that matters, confirm in plain words.</p>
  {:else}<p class="soft">Loading…</p>{/if}
</div>

<style>
  .page { flex: 1; overflow-y: auto; padding: 1em; display: flex; flex-direction: column; gap: 0.8em; max-width: 52em; }
  .pair { background: var(--accent); margin: 0 0.4em 0.4em 0; } .result { font-size: 1.1em; margin: 0.8em 0 0.2em; }
</style>
