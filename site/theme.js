// Light or dark: dark unless the visitor chose light on this site before. The choice is kept in this browser only
// (localStorage; no cookie, nothing sent anywhere). Loaded in <head> so the page never flashes the wrong colors.
(function () {
  var root = document.documentElement, saved = null
  try { saved = localStorage.getItem('meshfu-site-theme') } catch (e) { /* storage blocked: stay dark */ }
  root.setAttribute('data-theme', saved === 'light' ? 'light' : 'dark')
  function label(b) {
    var dark = root.getAttribute('data-theme') === 'dark'
    b.textContent = dark ? '☀︎ Light' : '☾ Dark'
    b.setAttribute('aria-label', dark ? 'Switch to light colors' : 'Switch to dark colors')
  }
  document.addEventListener('DOMContentLoaded', function () {
    var bar = document.querySelector('.mast .bar')
    if (!bar) return
    var b = document.createElement('button')
    b.type = 'button'; b.className = 'mode'; label(b)
    b.addEventListener('click', function () {
      var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark'
      root.setAttribute('data-theme', next)
      try { localStorage.setItem('meshfu-site-theme', next) } catch (e) { /* not kept: fine */ }
      label(b)
    })
    bar.appendChild(b)
  })
})()
