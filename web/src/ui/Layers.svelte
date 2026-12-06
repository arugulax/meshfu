<script lang="ts">
  // The Map layers plugin: which maps this server offers, where they come from, and what is kept for offline use.
  import { onMount } from 'svelte'
  import { app, attempt, say } from '../lib/state.svelte'
  import { api } from '../lib/api'

  const admin = $derived(app.me.role === 'admin')
  let info = $state<any>(null), pickCatalog = $state(''), kind = $state('xyz'), name = $state(''), url = $state(''), role = $state('base'), ahead = $state(false), refresh = $state(0)
  let picker = $state<HTMLInputElement>(), fileRole = $state('overlay'), busy = $state(false)
  let job = $state<any>(null), aheadFor = $state(''), zmin = $state(6), zmax = $state(13)
  async function load() { info = await attempt(() => api('/api/layers')); if (info) app.layers = info.layers }
  onMount(load)
  const size = (n: number) => (n < 1048576 ? Math.round(n / 1024) + ' KB' : n < 1073741824 ? (n / 1048576).toFixed(1) + ' MB' : (n / 1073741824).toFixed(2) + ' GB')
  const TYPE: Record<string, string> = { xyz: 'Tile server', wms: 'WMS', mbtiles: 'MBTiles file', geojson: 'GeoJSON file', kml: 'KML file', gpx: 'GPX file', pmtiles: 'PMTiles archive', geotiff: 'Georeferenced picture', 'gpkg-tiles': 'GeoPackage tiles', style: 'Vector map style' }

  async function addCatalog() { if (pickCatalog && (await attempt(() => api('/api/layers', 'POST', { catalog: pickCatalog })))) { say('Layer added.'); pickCatalog = ''; load() } }
  async function addCustom(e: Event) {
    e.preventDefault()
    if (await attempt(() => api('/api/layers', 'POST', { type: kind, name, url, role, ahead, refresh_s: refresh }))) { say('Layer added.'); name = ''; url = ''; load() }
  }
  async function upload() {
    const f = picker?.files?.[0]
    if (!f) { say('Choose a file first.'); return }
    busy = true
    try {
      const r = await fetch(`/api/layers/file?name=${encodeURIComponent(f.name)}&role=${fileRole}`, { method: 'POST', body: f, credentials: 'same-origin' })
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText)
      say('Layer added.'); if (picker) picker.value = ''
    } catch (err) { say((err as Error).message) }
    busy = false; load()
  }
  const edit = async (l: any, body: object) => { await attempt(() => api('/api/layers/' + l.id, 'PATCH', body)); load() }
  async function remove(l: any) { if (confirm(`Remove the layer "${l.name}" and its stored tiles?`)) { await attempt(() => api('/api/layers/' + l.id, 'DELETE')); load() } }
  async function startAhead(l: any) {
    if (!app.mapView) { say('Open the map and move to the area first.'); return }
    const started = await attempt(() => api(`/api/layers/${l.id}/ahead`, 'POST', { bounds: app.mapView!.bounds, minzoom: zmin, maxzoom: zmax }))
    if (!started) return
    job = started
    const tick = setInterval(async () => {
      job = (await api('/api/layers/jobs/' + started.id).catch(() => null)) || job
      if (job.state !== 'working' && job.state !== 'stopping') { clearInterval(tick); load() }
    }, 1500)
  }
</script>

<div class="page">
  <h2>Map layers</h2>
  <p class="small soft">All maps are fetched through this server and stored on it, so devices that can only reach this server still get them, and anything viewed once is available offline. Choose the base map and overlays from "Layers" on the map.</p>

  <div class="card">
    <h3>Layers on this server</h3>
    {#each info?.layers || [] as l, i (l.id)}
      <div class="lyr" class:off={!l.enabled}>
        <div class="row">
          <strong class="grow ellipsis">{l.name}</strong>
          <span class="chip" style="background:var(--soft)">{l.role === 'base' ? 'Base map' : 'Overlay'}</span><span class="small soft">{TYPE[l.type]}{l.refresh_s ? ` · refreshes every ${Math.round(l.refresh_s / 60)} min` : ''}</span>
        </div>
        {#if l.attribution}<div class="small soft">{l.attribution}</div>{/if}
        {#if admin && !l.fixed}
          <div class="row small tools">
            <button onclick={() => edit(l, { enabled: !l.enabled })}>{l.enabled ? 'Disable' : 'Enable'}</button>
            <button onclick={() => edit(l, { move: -1 })} disabled={i === 0} aria-label="Move up">↑</button><button onclick={() => edit(l, { move: 1 })} aria-label="Move down">↓</button>
            {#if ['xyz', 'wms', 'mbtiles', 'pmtiles', 'geotiff', 'gpkg-tiles'].includes(l.type)}<select value={l.role} onchange={(e) => edit(l, { role: e.currentTarget.value })} style="width:auto" aria-label="Role"><option value="base">Base map</option><option value="overlay">Overlay</option></select>{/if}
            {#if l.role === 'overlay'}<label class="row" style="margin:0">Opacity <input type="range" min="0.1" max="1" step="0.1" value={l.opacity} onchange={(e) => edit(l, { opacity: Number(e.currentTarget.value) })} style="width:7em;padding:0" /></label>{/if}
            {#if l.online}<button onclick={() => (aheadFor = aheadFor === l.id ? '' : l.id)} disabled={!l.ahead} title={l.ahead ? '' : 'This source does not allow downloading areas ahead of time. Tiles you view are still stored.'}>Download area…</button>
              <button onclick={async () => { await attempt(() => api(`/api/layers/${l.id}/cache`, 'DELETE')); say('Stored tiles cleared.'); load() }}>Clear stored tiles</button>{/if}
            <button class="danger" onclick={() => remove(l)}>Remove</button>
          </div>
          {#if aheadFor === l.id}
            <div class="row small ahead">
              <span>Area: the main map's current view{app.mapView ? '' : ' (open the map first)'}.</span>
              <label class="row" style="margin:0">Zoom <input type="number" min="0" max="19" bind:value={zmin} style="width:4.5em" /> to <input type="number" min="0" max="19" bind:value={zmax} style="width:4.5em" /></label>
              <button class="primary" onclick={() => startAhead(l)} disabled={job?.state === 'working'}>Download</button>
              {#if job && job.layer === l.id}<span>{job.state === 'working' ? `Downloading: ${job.done} of ${job.total}` : job.state === 'done' ? `Done: ${job.total - job.failed} of ${job.total} tiles stored.` : 'Stopped.'}</span>
                {#if job.state === 'working'}<button onclick={() => api('/api/layers/jobs/' + job.id, 'DELETE')}>Stop</button>{/if}{/if}
            </div>
          {/if}
        {:else if l.fixed}<div class="small soft">Configured when the server starts (MESHFU_TILES).</div>{/if}
      </div>
    {:else}<p class="soft">No layers yet.{admin ? ' Add one below.' : ''}</p>{/each}
    {#if info?.cache}<p class="small soft">Stored for offline use: {info.cache.tiles.toLocaleString('en-US')} tiles, {size(info.cache.bytes)}.</p>{/if}
  </div>

  {#if admin}
    <div class="card">
      <h3>Add a common online source</h3>
      <div class="row"><select bind:value={pickCatalog} aria-label="Source"><option value="">Select a source…</option>
        {#each info?.catalog || [] as c}<option value={c.key} disabled={info.layers.some((l: any) => l.key === c.key)}>{c.name} · {c.role === 'base' ? 'base map' : 'overlay'}{c.refresh_s ? ' · live' : ''}{c.ahead ? '' : ' · view-only caching'}</option>{/each}</select>
        <button class="primary" onclick={addCatalog} disabled={!pickCatalog}>Add</button></div>
      <p class="small soft">"View-only caching" means the source's terms do not allow downloading whole areas ahead of time; tiles you actually view are still stored for offline use.</p>
    </div>
    <form class="card" onsubmit={addCustom}>
      <h3>Add another online source</h3>
      <div class="row wrap">
        <select bind:value={kind} style="width:auto" aria-label="Type"><option value="xyz">Tile server (XYZ / TMS-style / WMTS)</option><option value="wms">WMS server</option><option value="pmtiles">PMTiles archive on the web</option><option value="style">Vector map style (style JSON)</option></select>
        <select bind:value={role} style="width:auto" aria-label="Role"><option value="base">Base map</option><option value="overlay">Overlay</option></select>
        <input bind:value={name} placeholder="Name" required maxlength="60" style="max-width:14em" aria-label="Name" />
      </div>
      <input bind:value={url} required placeholder={kind === 'xyz' ? 'https://example.org/tiles/{z}/{x}/{y}.png' : kind === 'wms' ? 'https://example.org/wms?LAYERS=name' : kind === 'pmtiles' ? 'https://example.org/maps/region.pmtiles' : 'https://example.org/styles/bright/style.json'} aria-label="Address" style="margin-top:0.5em" />
      <div class="row wrap small" style="margin-top:0.5em">
        <label class="row" style="margin:0">Refresh <select bind:value={refresh} style="width:auto"><option value={0}>Never (static map)</option><option value={300}>Every 5 minutes</option><option value={900}>Every 15 minutes</option><option value={3600}>Hourly</option><option value={86400}>Daily</option></select></label>
        <label class="row" style="margin:0;color:var(--ink)"><input type="checkbox" bind:checked={ahead} style="width:auto" /> This source allows downloading areas ahead of time</label>
        <span class="grow"></span><button class="primary">Add</button>
      </div>
      <p class="small soft">Use a refresh time for layers that change, such as weather. Check a source's terms before allowing downloads ahead of time.</p>
    </form>
    <div class="card">
      <h3>Add a file</h3>
      <div class="row wrap"><input type="file" accept=".mbtiles,.pmtiles,.tif,.tiff,.gpkg,.geojson,.json,.kml,.kmz,.gpx,.zip,.fgb,.gml,.dxf,.topojson" bind:this={picker} aria-label="Map file" style="width:auto" />
        <label class="row small" style="margin:0">Tiles and pictures as <select bind:value={fileRole} style="width:auto"><option value="base">Base map</option><option value="overlay">Overlay</option></select></label>
        <button class="primary" onclick={upload} disabled={busy}>{busy ? 'Uploading…' : 'Upload'}</button></div>
      <p class="small soft">Tiles: MBTiles and PMTiles, raster or vector. Pictures: GeoTIFF. Shapes: GeoPackage, GeoJSON, KML, KMZ, GPX, a zipped shapefile, FlatGeobuf, GML, DXF and TopoJSON. A vector map style (a MapLibre or Mapbox style JSON) can also be uploaded; it may name a tile file already added here as <code>mbtiles://its name</code> or <code>pmtiles://its name</code>.</p>
      <p class="small soft">Vector tiles added without a style are drawn in plain colors without labels. A style's labels need its font address to be reachable from this server at least once for each area viewed.</p>
    </div>
  {/if}
</div>

<style>
  .page { flex: 1; overflow-y: auto; padding: 1em; display: flex; flex-direction: column; gap: 0.8em; max-width: 60em; min-width: 0; }
  .lyr { padding: 0.5em 0; border-bottom: 1px solid var(--line); } .lyr.off { opacity: 0.6; } .lyr:last-of-type { border: 0; }
  .tools, .ahead, .wrap { flex-wrap: wrap; } .tools { margin-top: 0.3em; } .tools button { padding: 0.2em 0.6em; }
  .ahead { margin-top: 0.4em; padding: 0.5em; background: var(--bg); border-radius: 6px; }
</style>
