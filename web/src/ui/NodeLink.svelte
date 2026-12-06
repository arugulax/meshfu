<script lang="ts">
  // A node's name, wherever it is shown: click it (or press Enter on it) for the node's details box, where its
  // information is, and where it is given an alias, a color, an icon and tags, or marked as a team member.
  // A span and not a button, so that it can sit inside rows that are themselves buttons.
  import { app, nodeName } from '../lib/state.svelte'
  let { radio, node, name = '' }: { radio: string; node: string | null | undefined; name?: string } = $props()
  const open = (e: Event) => { if (!node) return; e.stopPropagation(); e.preventDefault(); app.nodeBox = { radio, node } }
</script>

{#if node}<span class="nodelink" role="link" tabindex="0" translate="no" title="Node details" onclick={open} onkeydown={(e) => (e.key === 'Enter' || e.key === ' ') && open(e)}>{nodeName(radio, node, name)}</span>{:else}<span translate="no">{name}</span>{/if}

<style>
  .nodelink { cursor: pointer; text-decoration: underline; text-decoration-style: dotted; text-underline-offset: 2px; }
  .nodelink:hover, .nodelink:focus-visible { color: var(--accent); text-decoration-style: solid; }
</style>
