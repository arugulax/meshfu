<script lang="ts">
  // The customize menu of one panel: appearance for any panel, plus the panel's own behavior choices.
  import { COMMON, PANES } from '../lib/panes'
  import { paneOpt, setPaneOpt, resetPane } from '../lib/prefs.svelte'

  let { pane, title, x, y, close }: { pane: string; title: string; x: number; y: number; close: () => void } = $props()
  const key = $derived(pane.startsWith('plugin:') ? pane : pane)
  const groups = $derived((['Behavior', 'Appearance'] as const).map((g) => ({ g, list: [...(PANES[key] || []), ...COMMON].filter((o) => o.group === g) })).filter((x) => x.list.length))
  const left = $derived(Math.max(8, Math.min(x, window.innerWidth - 300))), top = $derived(Math.max(8, Math.min(y, window.innerHeight - 380)))
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && close()} />
<button class="shade" aria-label="Close menu" onclick={close} oncontextmenu={(e) => { e.preventDefault(); close() }}></button>
<div class="menu" role="dialog" aria-label={'Customize ' + title} style="left:{left}px;top:{top}px">
  <div class="row"><strong class="grow">Customize: {title}</strong><button class="x" onclick={close} aria-label="Close">×</button></div>
  {#each groups as { g, list }}
    <div class="small soft head">{g}</div>
    {#each list as o (o.key)}
      {#if o.type === 'bool'}
        <label class="row opt"><input type="checkbox" checked={!!paneOpt(key, o.key)} onchange={(e) => setPaneOpt(key, o.key, e.currentTarget.checked)} /> {o.label}</label>
      {:else}
        <label class="row opt"><span class="grow">{o.label}</span><select value={String(paneOpt(key, o.key))} onchange={(e) => setPaneOpt(key, o.key, e.currentTarget.value)}>{#each o.choices || [] as [v, t]}<option value={v}>{t}</option>{/each}</select></label>
      {/if}
    {/each}
  {/each}
  <div class="row foot"><button onclick={() => resetPane(key)}>Reset this panel</button><span class="grow"></span><a href={'#' + pane} target="_blank" rel="noopener">Open in new tab</a></div>
  <div class="small soft">Stored on this device.</div>
</div>

<style>
  .shade { position: fixed; inset: 0; z-index: 70; background: transparent; border: 0; border-radius: 0; cursor: default; }
  .menu { position: fixed; z-index: 71; width: 290px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 0.7em; box-shadow: 0 8px 28px rgba(0, 0, 0, 0.35); display: flex; flex-direction: column; gap: 0.35em; }
  .head { margin-top: 0.4em; text-transform: uppercase; letter-spacing: 0.05em; }
  .opt { margin: 0; color: var(--ink); gap: 0.5em; } .opt input { width: auto; } .opt select { width: auto; max-width: 11em; padding: 0.2em 0.4em; }
  .x { border: 0; background: none; padding: 0 0.3em; font-size: 1.2em; } .foot { margin-top: 0.5em; }
</style>
