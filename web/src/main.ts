import { mount } from 'svelte'
import 'maplibre-gl/dist/maplibre-gl.css'
import './app.css'
import App from './App.svelte'
import { watchTrouble } from './lib/bug'

watchTrouble()

mount(App, { target: document.getElementById('app')! })

// The phone app: a worker keeps the page's own files, so MeshFu opens from the home screen even before the server
// answers. Browsers allow this only over https (or on the machine itself).
if ('serviceWorker' in navigator && window.isSecureContext) navigator.serviceWorker.register('/sw.js').catch(() => { /* the page works without it */ })

// A closed dropdown that still has the focus changes its choice when the page is scrolled with the wheel, or with
// Page Up and Page Down, in some browsers. Scrolling is never meant as a choice: the dropdown lets go of the focus first.
addEventListener('wheel', (e) => { const el = e.target as HTMLElement | null; if (el?.tagName === 'SELECT' && el === document.activeElement) el.blur() }, { capture: true, passive: true })
addEventListener('keydown', (e) => { const el = document.activeElement as HTMLElement | null; if ((e.key === 'PageDown' || e.key === 'PageUp') && el?.tagName === 'SELECT') el.blur() }, { capture: true })
