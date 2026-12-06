<script lang="ts">
  // Choose an icon and a picture for a node or for the home base. The picture can be any common image file; the
  // server stores a small JPEG copy of it.
  import { attempt, say } from '../lib/state.svelte'
  import { chooseEmoji } from '../lib/emoji'

  let { icon, picture, canEdit, onIcon, uploadTo, onPicture }: { icon: string; picture: string; canEdit: boolean; onIcon: (i: string) => void; uploadTo: string; onPicture: (name: string | null) => void } = $props()
  const ICONS = ['🏠', '⛺', '🏕️', '🗼', '📡', '🚗', '🚙', '🚐', '🚚', '🏍️', '🚲', '🚶', '🥾', '🎒', '🚑', '🚒', '🚓', '🚁', '✈️', '🚢', '⛵', '🛶', '🐕', '👤', '👥', '⭐', '❗', '🔋', '☀️', '💧', '🔥', '🏥', '🏪', '⛽', '🅿️', '🎯']
  let picker = $state<HTMLInputElement>(), busy = $state(false)
  async function upload() {
    const f = picker?.files?.[0]
    if (!f) return
    busy = true
    try {
      const r = await fetch(uploadTo, { method: 'POST', body: f, credentials: 'same-origin' })
      const j = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(j.detail || r.statusText)
      onPicture(j.picture ?? j.home_picture ?? null); say('Picture saved.')
    } catch (e) { say((e as Error).message) }
    busy = false
    if (picker) picker.value = ''
  }
</script>

<div class="pick">
  <div class="row top">
    {#if picture}<img src={'/api/pictures/' + picture} alt="" class="pic" />{:else}<span class="pic none" aria-hidden="true">{icon || '•'}</span>{/if}
    {#if canEdit}
      <div class="grow">
        <div class="row small"><input type="file" accept="image/*,.tif,.tiff,.bmp" bind:this={picker} onchange={upload} aria-label="Picture file" style="width:auto;max-width:15em" />{#if busy}<span class="soft">Uploading…</span>{/if}
          {#if picture}<button type="button" onclick={() => onPicture(null)}>Remove picture</button>{/if}</div>
        <div class="small soft">A headshot or any picture: JPEG, PNG, TIFF, BMP, GIF or WebP, up to 20 MB. It is shown on the map instead of the icon.</div>
      </div>
    {/if}
  </div>
  {#if canEdit}
    <div class="grid" role="listbox" aria-label="Icon">
      <button type="button" class:on={!icon} onclick={() => onIcon('')} title="No icon (colored dot)">•</button>
      {#each ICONS as i}<button type="button" class:on={icon === i} onclick={() => onIcon(i)} aria-label={'Icon ' + i}>{i}</button>{/each}
      {#if icon && !ICONS.includes(icon)}<button type="button" class="on" aria-label={'Icon ' + icon}>{icon}</button>{/if}
      <button type="button" class="more" onclick={(e) => chooseEmoji(e.currentTarget, onIcon)}>All emoji…</button>
    </div>
  {/if}
</div>

<style>
  .pick { margin: 0.5em 0; } .top { align-items: flex-start; }
  .pic { width: 64px; height: 64px; border-radius: 10px; object-fit: cover; flex: none; } .pic.none { display: flex; align-items: center; justify-content: center; font-size: 34px; background: var(--bg); border: 1px solid var(--line); }
  .grid { display: flex; flex-wrap: wrap; gap: 0.2em; margin-top: 0.5em; } .grid button { padding: 0.15em 0.35em; font-size: 1.15em; border-color: transparent; background: none; }
  .grid button.on { border-color: var(--accent); background: color-mix(in srgb, var(--accent) 16%, transparent); } .grid button.more { font-size: 1em; border-color: var(--line); padding: 0.2em 0.6em; }
</style>
