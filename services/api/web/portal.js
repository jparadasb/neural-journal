'use strict'
const by = id => document.getElementById(id)
const el = (tag, text, cls) => {
  const node = document.createElement(tag)
  if (text !== undefined) node.textContent = text
  if (cls) node.className = cls
  return node
}
const GROUPS = [
  ['EEG', [['TP9'], ['AF7'], ['AF8'], ['TP10']]],
  ['Óptico (PPG)', [['PPG1'], ['PPG2'], ['PPG3']]],
  ['Movimiento', [['accel_x', 'accel_y', 'accel_z'], ['gyro_x', 'gyro_y', 'gyro_z']]],
]
const TITLES = { accel_x: 'Acelerómetro', gyro_x: 'Giroscopio' }
const UNITS = { uV: 'µV', counts: 'cuentas', xyz_counts: 'cuentas', synthetic: 'u. arbitrarias' }
const EEG = GROUPS[0][1].flat()
const LEFT = 62, BOTTOM = 18, PAGE = 75, KEEP_MS = 40000
const plots = []
let token = sessionStorage.getItem('token') || ''
let mode = 'live', data = {}, range = [0, 1], hover = null, dirty = true
let stream = null, live = null, session = null, offset = 0, request = 0

const number = v => Math.abs(v) >= 1e4 ? Math.round(v).toLocaleString('es') : Number(v.toPrecision(4)).toLocaleString('es')
const clock = (ms, digits = 1) => new Date(ms).toLocaleTimeString('es', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit', fractionalSecondDigits: digits || undefined })

async function api(path, options = {}) {
  const headers = { 'X-Journal': '1' }
  if (token) headers.Authorization = 'Bearer ' + token
  if (options.body) headers['Content-Type'] = 'application/json'
  const res = await fetch(path, { ...options, headers, redirect: 'manual' })
  // Cloudflare Access answers an expired login with a redirect to its own site.
  if (res.type === 'opaqueredirect') { expired(); throw Error('auth') }
  if (res.status === 401 || res.status === 403) { logout(token ? 'Token rechazado.' : ''); throw Error('auth') }
  if (!res.ok) throw Error('HTTP ' + res.status)
  return res
}

function build() {
  for (const [title, panels] of GROUPS) {
    const card = el('section', undefined, 'card')
    card.append(el('h2', title))
    for (const names of panels) {
      const box = el('div', undefined, 'plot' + (names.length > 1 ? ' motion' : ''))
      const head = el('div', undefined, 'name')
      const unit = el('span')
      head.append(el('div', TITLES[names[0]] || names[0]), unit)
      if (names.length > 1) names.forEach((n, i) => {
        const key = el('span', n.slice(-1).toUpperCase(), 'key')
        key.style.setProperty('--c', `var(--s${i + 1})`)
        head.append(key)
      })
      const canvas = el('canvas')
      canvas.setAttribute('role', 'img')
      canvas.setAttribute('aria-label', `${TITLES[names[0]] || names[0]}. Valores en la tabla de resumen.`)
      canvas.onpointermove = e => { hover = { x: e.offsetX, y: e.clientY, left: e.clientX, names }; dirty = true }
      canvas.onpointerleave = () => { hover = null; by('tip').hidden = true; dirty = true }
      box.append(head, canvas)
      card.append(box)
      plots.push({ names, canvas, unit })
    }
    by('plots').append(card)
  }
}

// First index with t >= value. Times are close to sorted.
function lower(t, value) {
  let a = 0, b = t.length
  while (a < b) { const m = (a + b) >> 1; if (t[m] < value) a = m + 1; else b = m }
  return a
}
function extent(names) {
  let lo = Infinity, hi = -Infinity
  for (const n of names) {
    const c = data[n]
    if (!c) continue
    for (let i = lower(c.t, range[0]); i < c.t.length && c.t[i] <= range[1]; i++) {
      if (c.v[i] < lo) lo = c.v[i]
      if (c.v[i] > hi) hi = c.v[i]
    }
  }
  if (lo > hi) return null
  const pad = (hi - lo) * 0.06 || Math.abs(hi) * 0.01 || 1
  return [lo - pad, hi + pad]
}
function nearest(c, t) {
  let i = lower(c.t, t)
  if (i && (i === c.t.length || t - c.t[i - 1] < c.t[i] - t)) i--
  return Math.abs(c.t[i] - t) < 100 ? i : -1
}

function draw() {
  const css = getComputedStyle(document.documentElement)
  const color = name => css.getPropertyValue(name).trim()
  const fixed = Number(by('scale').value)
  const shared = fixed ? [-fixed, fixed] : extent(EEG)
  const ratio = devicePixelRatio || 1
  for (const p of plots) {
    const w = p.canvas.clientWidth, h = p.canvas.clientHeight
    if (p.canvas.width !== Math.round(w * ratio) || p.canvas.height !== Math.round(h * ratio)) {
      p.canvas.width = Math.round(w * ratio); p.canvas.height = Math.round(h * ratio)
    }
    const g = p.canvas.getContext('2d')
    g.setTransform(ratio, 0, 0, ratio, 0, 0)
    g.clearRect(0, 0, w, h)
    g.font = '11px system-ui'
    g.fillStyle = color('--muted')
    const limits = EEG.includes(p.names[0]) ? shared : extent(p.names)
    const first = p.names.map(n => data[n]).find(Boolean)
    p.unit.textContent = first ? UNITS[first.unit] || first.unit : ''
    if (!limits || !first) { g.textAlign = 'center'; g.fillText('Sin datos', (LEFT + w) / 2, h / 2); continue }
    const [lo, hi] = limits, base = h - BOTTOM
    const x = t => LEFT + (t - range[0]) / (range[1] - range[0]) * (w - LEFT)
    const y = v => 5 + (hi - v) / (hi - lo) * (base - 5)
    g.lineWidth = 1
    g.textAlign = 'right'
    g.textBaseline = 'middle'
    const pad = fixed && EEG.includes(p.names[0]) ? 0 : (hi - lo) * 0.0535
    for (const v of [lo + pad, (lo + hi) / 2, hi - pad]) {
      g.strokeStyle = color('--line')
      g.beginPath(); g.moveTo(LEFT, y(v)); g.lineTo(w, y(v)); g.stroke()
      g.fillText(number(v), LEFT - 6, Math.min(Math.max(y(v), 6), base - 5))
    }
    g.textBaseline = 'alphabetic'
    const seconds = (range[1] - range[0]) / 1000
    const step = [1, 2, 5, 10, 15, 30, 60].find(s => seconds / s <= w / 130) || 120
    for (let t = Math.ceil(range[0] / 1000 / step) * step * 1000; t <= range[1]; t += step * 1000) {
      const px = x(t)
      if (px < LEFT + 26 || px > w - 28) continue
      g.textAlign = 'center'
      g.fillText(clock(t, 0), px, h - 4)
    }
    g.save()
    g.beginPath(); g.rect(LEFT, 0, w - LEFT, base + 1); g.clip()
    p.names.forEach((n, k) => {
      const c = data[n]
      if (!c) return
      g.strokeStyle = color(`--s${k + 1}`)
      g.lineWidth = p.names.length > 1 ? 2 : 1.25
      g.lineJoin = 'round'
      g.beginPath()
      let previous = -Infinity
      for (let i = Math.max(0, lower(c.t, range[0]) - 1); i < c.t.length && c.t[i] <= range[1]; i++) {
        // A hole longer than two packets is missing data, so do not bridge it.
        if (c.t[i] - previous > 200) g.moveTo(x(c.t[i]), y(c.v[i]))
        else g.lineTo(x(c.t[i]), y(c.v[i]))
        previous = c.t[i]
      }
      g.stroke()
    })
    if (hover && hover.x >= LEFT) {
      g.strokeStyle = color('--muted'); g.lineWidth = 1
      g.beginPath(); g.moveTo(hover.x, 0); g.lineTo(hover.x, base); g.stroke()
    }
    g.restore()
  }
  tooltip()
}

function tooltip() {
  const tip = by('tip')
  if (!hover || hover.x < LEFT) { tip.hidden = true; return }
  const canvas = plots[0].canvas
  const t = range[0] + (hover.x - LEFT) / (canvas.clientWidth - LEFT) * (range[1] - range[0])
  const names = hover.names.length > 1 ? hover.names : GROUPS.find(([, p]) => p.some(n => n[0] === hover.names[0]))[1].flat()
  tip.replaceChildren(el('div', clock(t, 3)))
  names.forEach((n, i) => {
    const c = data[n], at = c ? nearest(c, t) : -1
    const row = el('div', undefined, 'key')
    row.style.setProperty('--c', `var(--s${hover.names.length > 1 ? i + 1 : 1})`)
    row.append(el('b', at < 0 ? '—' : number(c.v[at])), ' ' + n.replace(/_(.)$/, (_, a) => ' ' + a.toUpperCase()))
    tip.append(row)
  })
  tip.hidden = false
  tip.style.left = Math.min(hover.left + 14, innerWidth - tip.offsetWidth - 8) + 'px'
  tip.style.top = Math.min(hover.y + 14, innerHeight - tip.offsetHeight - 8) + 'px'
}

function summarize() {
  const rows = []
  for (const n of GROUPS.flatMap(g => g[1].flat())) {
    const c = data[n]
    if (!c) continue
    let count = 0, sum = 0, lo = Infinity, hi = -Infinity
    for (let i = lower(c.t, range[0]); i < c.t.length && c.t[i] <= range[1]; i++) {
      const v = c.v[i]; count++; sum += v; lo = Math.min(lo, v); hi = Math.max(hi, v)
    }
    if (!count) continue
    const row = el('tr')
    for (const v of [n.replace('_', ' '), count.toLocaleString('es'), number(lo), number(sum / count), number(hi), UNITS[c.unit] || c.unit]) row.append(el('td', v))
    rows.push(row)
  }
  by('summary').replaceChildren(...rows)
}
function stats(items) {
  by('stats').replaceChildren(...items.map(([k, v]) => { const d = el('div'); d.append(el('dt', k), el('dd', v)); return d }))
}
function append(batch) {
  for (const [n, c] of Object.entries(batch.channels)) {
    const into = data[n] ||= { unit: c.unit, t: [], v: [] }
    for (let i = 0; i < c.t.length; i++) { into.t.push(c.t[i]); into.v.push(c.v[i]) }
  }
}
const gapCount = batches => batches.filter(b => b.gaps.length).length

function expired() {
  stream?.abort()
  const link = el('a', 'La sesión caducó. Volver a entrar.')
  link.href = '/'
  link.onclick = e => { e.preventDefault(); location.reload() }
  by('state').replaceChildren(link); said = null
}

// Board ---------------------------------------------------------------------
let board = null, asked = null
async function poll() {
  if (mode !== 'live' || by('app').hidden || document.hidden) return
  try { board = (await (await api('/v1/status')).json()).find(g => g.id !== 'simulator') || null } catch { return }
  const s = board?.state || {}, online = board && board.age < 12
  if (asked && (Date.now() - asked.at > 15000 || (asked.action === 'start') === !!s.streaming)) asked = null
  const [title, help] = !online ? ['Placa sin conexión', 'No envía señales al servidor. Tras un reinicio necesita «python tools/gateway.py configure» por USB.']
    : s.streaming ? ['Grabando', '']
    : s.ready ? ['Muse listo, sin grabar', 'Pulsa «Iniciar grabación» para ver las señales.']
    : s.connected ? ['Preparando los sensores del Muse', '']
    : ['Buscando el Muse', 'Enciende la diadema y ciérrala en otras aplicaciones.']
  by('board-state').textContent = asked ? (asked.action === 'start' ? 'Iniciando…' : 'Deteniendo…') : title
  by('board-help').textContent = help
  by('record').hidden = !!s.streaming
  by('record').disabled = !online || !s.ready || !!asked
  by('halt').hidden = !s.streaming
  by('halt').disabled = !online || !!asked
}
async function order(action) {
  asked = { action, at: Date.now() }
  by('record').disabled = by('halt').disabled = true
  try { await api('/v1/control', { method: 'POST', body: JSON.stringify({ gateway: board.id, action }) }) }
  catch (error) { asked = null; if (error.message !== 'auth') by('board-help').textContent = 'La placa no está disponible.' }
}
by('record').onclick = () => order('start')
by('halt').onclick = () => order('stop')
setInterval(poll, 1500)

const has3d = Waves.init(by('waves'))
if (!has3d) by('visual').hidden = true
const levels = Waves.BANDS.map(([name, , , color]) => {
  const item = el('span', undefined, 'key'), value = el('b', '—')
  item.style.setProperty('--c', color)
  item.append(name + ' ', value); by('bands').append(item)
  return value
})
let clipped = []
function feel() {
  if (mode !== 'live' || by('app').hidden) return
  const fresh = live && !live.final && Date.now() - live.at < 3000
  const result = fresh ? Waves.analyse(data, EEG) : (Waves.rest(), { clipped: [], share: null })
  clipped = result.clipped
  levels.forEach((n, i) => { n.textContent = result.share ? Math.round(result.share[i] * 100) + ' %' : '—' })
}
setInterval(feel, 500)

// Live view -----------------------------------------------------------------
function resetLive(id) {
  data = {}
  live = { id, batches: 0, gaps: 0, lags: [], delays: [], newest: 0, at: 0, final: false, lag: 0 }
}
function receive(batch) {
  if (!live || live.id !== batch.session) resetLive(batch.session)
  const now = Date.now()
  const eeg = Object.values(batch.channels).flatMap(c => [c.t[0], c.t[c.t.length - 1]])
  append(batch)
  live.batches++
  live.gaps += batch.gaps.length ? 1 : 0
  live.final = batch.final
  live.at = now
  if (eeg.length) {
    live.newest = Math.max(live.newest, ...eeg)
    live.lags = [...live.lags, now - Math.min(...eeg)].slice(-20)
    live.delays = [...live.delays, now - Math.max(...eeg)].slice(-20)
  }
  for (const c of Object.values(data)) {
    const cut = lower(c.t, live.newest - KEEP_MS)
    if (cut > 500) { c.t.splice(0, cut); c.v.splice(0, cut) }
  }
  by('synthetic').hidden = batch.source !== 'synthetic'
  dirty = true
}
async function listen() {
  stream?.abort()
  const mine = stream = new AbortController()
  while (!mine.signal.aborted) {
    try {
      const res = await api('/v1/live', { signal: mine.signal })
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
      if (live) live.connected = true
      say('')
      let buffer = ''
      while (true) {
        const { value, done } = await reader.read()
        if (done) break
        buffer += value
        const parts = buffer.split('\n\n')
        buffer = parts.pop()
        for (const part of parts) if (part.startsWith('data: ')) receive(JSON.parse(part.slice(6)))
      }
    } catch (error) {
      if (mine.signal.aborted || error.message === 'auth') return
    }
    if (mine.signal.aborted) return
    say('Sin conexión con el servidor. Reintentando.')
    await new Promise(r => setTimeout(r, 2000))
  }
}
let said = ''
function say(text) { if (text !== said) by('state').textContent = said = text }

function follow() {
  if (!live) return
  const quiet = Date.now() - live.at
  const width = Number(by('window').value) * 1000
  // Play slightly behind real time so batches scroll instead of jumping.
  const wanted = Math.min(4000, Math.max(...live.lags, 0))
  live.lag += (wanted - live.lag) * (live.batches < 3 ? 1 : 0.03)
  const end = live.final || quiet > 3000 ? live.newest : Math.min(Date.now() - live.lag, live.newest)
  if (end !== range[1] || dirty) { range = [end - width, end]; dirty = true }
  say(live.final ? 'Sesión terminada.' : quiet > 3000 ? 'Sin datos nuevos desde hace ' + Math.round(quiet / 1000) + ' s.' : 'Recibiendo datos.')
}
const middle = v => [...v].sort((a, b) => a - b)[v.length >> 1]

// History -------------------------------------------------------------------
async function sessions() {
  const list = await (await api('/v1/overview')).json()
  by('empty').hidden = list.length > 0
  by('sessions').replaceChildren(...list.map(s => {
    const row = el('tr')
    row.dataset.id = s.id
    const seconds = s.last_received ? (new Date(s.last_received) - new Date(s.created)) / 1000 : 0
    const span = seconds >= 90 ? Math.round(seconds / 60) + ' min' : Math.round(seconds) + ' s'
    for (const v of [new Date(s.created).toLocaleString('es'), s.source === 'muse_ble' ? 'Muse' : 'Sintético', s.closed ? 'Cerrada' : 'Abierta', span, s.batches, s.batches_with_gaps]) row.append(el('td', v))
    const cell = el('td'), button = el('button', 'Ver')
    button.disabled = !s.batches
    button.onclick = () => { session = s; offset = 0; load().catch(failed) }
    cell.append(button); row.append(cell)
    return row
  }))
  return list
}
async function load() {
  const ticket = ++request
  by('plots').style.opacity = .5
  const batches = await (await api(`/v1/sessions/${session.id}/signals?offset=${offset}&limit=${PAGE}`)).json()
  if (ticket !== request || mode !== 'history') return
  data = {}
  batches.forEach(append)
  const times = Object.values(data).flatMap(c => [c.t[0], c.t[c.t.length - 1]])
  range = times.length ? [Math.min(...times), Math.max(...times)] : [0, 1]
  by('synthetic').hidden = session.source !== 'synthetic'
  by('pager').hidden = false
  by('position').max = Math.max(0, session.batches - 1)
  by('position').value = offset
  by('prev').disabled = offset === 0
  by('next').disabled = offset + PAGE >= session.batches
  for (const row of by('sessions').children) row.setAttribute('aria-current', row.dataset.id === session.id)
  stats([['Tramo', `${clock(range[0], 0)} – ${clock(range[1], 0)}`], ['Lotes', `${offset + 1}–${offset + batches.length} de ${session.batches}`], ['Lotes con avisos', gapCount(batches)], ['Paquetes sin decodificar', batches.reduce((n, b) => n + b.skipped, 0)]])
  say('')
  by('plots').style.opacity = 1
  dirty = true
  summarize()
}
function failed(error) { by('plots').style.opacity = 1; if (error.message !== 'auth') say('No se pudo cargar: ' + error.message) }
const move = to => { offset = Math.max(0, Math.min(to, session.batches - 1)); load().catch(failed) }
by('prev').onclick = () => move(offset - PAGE)
by('next').onclick = () => move(offset + PAGE)
by('position').onchange = e => move(Number(e.target.value))
by('csv').onclick = async () => {
  by('csv').disabled = true
  try {
    const blob = await (await api(`/v1/sessions/${session.id}/export.csv`)).blob()
    const a = el('a'); a.href = URL.createObjectURL(blob); a.download = session.id + '.csv'; a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 10000)
  } catch (error) { failed(error) }
  by('csv').disabled = false
}

function show(next) {
  mode = next
  request++
  data = {}; range = [0, 1]; dirty = true
  by('plots').style.opacity = 1
  by('tab-live').setAttribute('aria-pressed', next === 'live')
  by('tab-history').setAttribute('aria-pressed', next === 'history')
  by('history').hidden = next !== 'history'
  by('tab-activity').setAttribute('aria-pressed', next === 'activity')
  by('tab-health').setAttribute('aria-pressed', next === 'health')
  by('activity').hidden = next !== 'activity'
  by('health').hidden = next !== 'health'
  by('signals').hidden = next === 'activity' || next === 'health'
  by('window-label').hidden = by('board').hidden = next !== 'live'
  by('visual').hidden = next !== 'live' || !has3d
  by('pager').hidden = by('synthetic').hidden = true
  by('summary').replaceChildren(); stats([])
  if (next === 'live') { live = null; listen(); poll() }
  else if (next === 'activity') { stream?.abort(); say(''); Activity.show() }
  else if (next === 'health') { stream?.abort(); say(''); Health.show(api).catch(failed) }
  else {
    stream?.abort(); say('')
    sessions().then(list => { session = list.find(s => s.batches); offset = 0; if (session) return load() }).catch(failed)
  }
}
by('tab-live').onclick = () => show('live')
by('tab-history').onclick = () => show('history')
by('tab-activity').onclick = () => show('activity')
by('tab-health').onclick = () => show('health')
by('scale').onchange = by('window').onchange = () => { dirty = true }
addEventListener('resize', () => { dirty = true })
matchMedia('(prefers-color-scheme: dark)').onchange = () => { dirty = true }

function logout(message = '') {
  stream?.abort(); token = ''; sessionStorage.removeItem('token')
  by('app').hidden = by('tabs').hidden = true
  by('login').hidden = false; by('login-error').textContent = message; say('')
}
async function enter() {
  await api('/v1/overview')
  if (token) sessionStorage.setItem('token', token)
  by('login').hidden = true
  by('app').hidden = by('tabs').hidden = false
  show('live')
  Activity.init(api).catch(() => { by('activity-note').textContent = 'Este navegador no permite guardar actividades.' })
}
by('login').onsubmit = e => {
  e.preventDefault()
  token = by('token').value.trim(); by('token').value = ''
  if (!/^[\x21-\x7e]+$/.test(token)) { logout('Token no válido.'); return }
  enter().catch(error => { if (error.message !== 'auth') logout('No se pudo conectar con el servidor.') })
}
build()
function frame(now) {
  if (!by('app').hidden) {
    if (mode === 'live') { follow(); Waves.render(now) }
    if (dirty) { dirty = false; draw() }
  }
  requestAnimationFrame(frame)
}
setInterval(() => {
  if (mode !== 'live' || !live || by('app').hidden) return
  summarize()
  stats([['Retraso', live.delays.length ? Math.max(0, Math.round(middle(live.delays))) + ' ms' : '—'], ['Lotes guardados', live.batches], ['Lotes con avisos', live.gaps], ...(clipped.length ? [['Mal contacto', clipped.join(', ')]] : [])])
}, 1000)
requestAnimationFrame(frame)
// Behind Cloudflare Access no token is needed. Locally this shows the form.
enter().catch(error => {
  if (error.message === 'auth') return
  if (navigator.onLine && token) { logout('No se pudo conectar con el servidor.'); return }
  // Offline, keep activity recording available. Uploads wait for a connection.
  by('app').hidden = by('tabs').hidden = false
  show('activity'); say('Sin conexión con el servidor.')
  Activity.init(api).catch(() => {})
})
if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {})
