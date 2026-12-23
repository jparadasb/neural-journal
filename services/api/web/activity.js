'use strict'
// Records location and movement while the page is visible. Every ten seconds the
// data goes to IndexedDB first and leaves it only after the server confirms.
const Activity = (() => {
  const KINDS = { walk: tr('Caminar'), run: tr('Correr'), bike: tr('Bicicleta'), other: tr('Otra') }
  let db, current = null, watch = null, lock = null, buffer = null, second = null, syncing = false, chosen = null, request

  const wrap = r => new Promise((ok, no) => { r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error) })
  const store = (name, mode = 'readonly') => db.transaction(name, mode).objectStore(name)
  function open() {
    const r = indexedDB.open('neural-journal', 1)
    r.onupgradeneeded = () => { r.result.createObjectStore('activities', { keyPath: 'id' }); r.result.createObjectStore('chunks', { keyPath: ['id', 'idx'] }) }
    return wrap(r)
  }
  function metres(a, b) {
    const r = Math.PI / 180, x = (b.lon - a.lon) * r * Math.cos((a.lat + b.lat) / 2 * r), y = (b.lat - a.lat) * r
    return Math.hypot(x, y) * 6371008.8
  }
  // Skip poor fixes and do not invent distance across long holes.
  function distance(points) {
    let sum = 0, last = null
    for (const p of points) {
      if (p.accuracy > 40) continue
      if (last) {
        const d = metres(last, p)
        if (p.t - last.t > 60000) { last = p; continue }
        if (d < Math.max(4, p.accuracy / 2)) continue
        sum += d
      }
      last = p
    }
    return sum
  }
  const span = ms => { const s = Math.max(0, Math.round(ms / 1000)); return `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}` }
  const km = m => (m / 1000).toLocaleString(LOCALE, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' km'
  const tell = text => { by('activity-note').textContent = text }

  function route(points) {
    const canvas = by('route'), good = points.filter(p => p.accuracy <= 40)
    canvas.hidden = good.length < 2
    if (canvas.hidden) return
    const ratio = devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight
    canvas.width = w * ratio; canvas.height = h * ratio
    const g = canvas.getContext('2d'); g.setTransform(ratio, 0, 0, ratio, 0, 0)
    const k = Math.cos(good[0].lat * Math.PI / 180), xs = good.map(p => p.lon * k), ys = good.map(p => p.lat)
    const box = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
    const scale = Math.min((w - 30) / Math.max(box[1] - box[0], 2e-4), (h - 30) / Math.max(box[3] - box[2], 2e-4))
    const at = i => [w / 2 + (xs[i] - (box[0] + box[1]) / 2) * scale, h / 2 - (ys[i] - (box[2] + box[3]) / 2) * scale]
    g.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue('--s1'); g.lineWidth = 3; g.lineJoin = 'round'
    g.beginPath(); good.forEach((p, i) => i && p.t - good[i - 1].t <= 60000 ? g.lineTo(...at(i)) : g.moveTo(...at(i))); g.stroke()
  }

  function onMotion(e) {
    const a = e.accelerationIncludingGravity
    if (!current || !a || a.x === null) return
    const now = Date.now(), size = Math.hypot(a.x, a.y, a.z)
    if (!second || now - second.t >= 1000) { flushSecond(); second = { t: now, n: 0, sum: 0, square: 0 } }
    second.n++; second.sum += size; second.square += size * size
  }
  function flushSecond() {
    if (second?.n > 4 && buffer) {
      const mean = second.sum / second.n
      buffer.motion.push({ t: second.t, rms: Number(Math.sqrt(Math.max(0, second.square / second.n - mean * mean)).toFixed(3)) })
    }
    second = null
  }
  async function stay() {
    try { if (current && document.visibilityState === 'visible' && !lock) { lock = await navigator.wakeLock.request('screen'); lock.onrelease = () => { lock = null } } } catch { lock = null }
  }
  function sense() {
    buffer = { points: [], motion: [] }
    watch = navigator.geolocation?.watchPosition(({ coords: c, timestamp }) => {
      const p = { t: Math.round(timestamp), lat: c.latitude, lon: c.longitude, accuracy: c.accuracy, altitude: c.altitude, speed: c.speed }
      if (!current || p.t < current.begun - 5000) return
      buffer.points.push(p); current.points.push(p)
      tell((current.resumed ? tr('Actividad retomada; puede faltar el tramo en que la app estuvo cerrada.') + ' ' : '') + tr('Registrando. Mantén esta pantalla abierta y encendida.'))
    }, error => tell(error.code === 1 ? tr('Sin permiso de ubicación. Se registran solo el tiempo y el movimiento.') : tr('Buscando señal de ubicación…')), { enableHighAccuracy: true, maximumAge: 0, timeout: 20000 })
    addEventListener('devicemotion', onMotion)
    stay()
  }
  async function flush() {
    if (!current) return
    flushSecond()
    if (!buffer.points.length && !buffer.motion.length) return
    const chunk = { id: current.id, idx: current.next++, body: buffer }
    buffer = { points: [], motion: [] }
    await wrap(store('chunks', 'readwrite').put(chunk))
    const { points, begun, resumed, ...row } = current
    await wrap(store('activities', 'readwrite').put({ ...row, active: true }))
  }
  async function start() {
    by('activity-start').disabled = true
    // iOS only grants motion access from a tap.
    try { await window.DeviceMotionEvent?.requestPermission?.() } catch { /* optional sensor */ }
    navigator.storage?.persist?.()
    const now = new Date()
    const row = { id: crypto.randomUUID(), kind: by('kind').value, started: now.toISOString(), ended: null, next: 0, active: true }
    await wrap(store('activities', 'readwrite').put(row))
    current = { ...row, points: [], begun: now.getTime() }
    chosen = null
    tell(tr('Buscando señal de ubicación…'))
    sense(); draw()
  }
  async function stop() {
    await flush()
    navigator.geolocation?.clearWatch(watch); removeEventListener('devicemotion', onMotion)
    lock?.release()
    const { points, begun, resumed, ...row } = current
    await wrap(store('activities', 'readwrite').put({ ...row, ended: new Date().toISOString(), active: false }))
    current = null
    tell(tr('Actividad guardada en este dispositivo.'))
    draw(); await sync()
  }
  async function resume() {
    const row = (await wrap(store('activities').getAll())).find(a => a.active)
    if (!row) return
    const chunks = (await wrap(store('chunks').getAll())).filter(c => c.id === row.id)
    // The index is saved after the chunk, so trust whichever is further.
    row.next = Math.max(row.next, ...chunks.map(c => c.idx + 1))
    current = { ...row, points: chunks.flatMap(c => c.body.points), begun: new Date(row.started).getTime(), resumed: true }
    tell(tr('Actividad retomada; puede faltar el tramo en que la app estuvo cerrada.'))
    sense()
  }
  async function sync() {
    if (syncing || !request) return
    syncing = true
    try {
      const rows = await wrap(store('activities').getAll()), chunks = await wrap(store('chunks').getAll())
      const put = (path, body) => request(path, { method: 'PUT', body: JSON.stringify(body) })
      for (const a of rows) {
        const mine = chunks.filter(c => c.id === a.id)
        if (a.active && !mine.length) continue
        await put(`/v1/activities/${a.id}`, { kind: a.kind, started: a.started, ended: a.ended })
        for (const c of mine) {
          await put(`/v1/activities/${a.id}/chunks/${c.idx}`, c.body)
          await wrap(store('chunks', 'readwrite').delete([c.id, c.idx]))
        }
        if (!a.active) await wrap(store('activities', 'readwrite').delete(a.id))
      }
    } catch { /* kept locally and retried */ }
    syncing = false
    const waiting = await wrap(store('chunks').count())
    by('sync').textContent = waiting ? tr('{n} bloques pendientes de subir. Siguen guardados en este dispositivo.', { n: waiting }) : ''
    if (!by('activity').hidden) await list().catch(() => {})
  }
  async function list() {
    const rows = await (await request('/v1/activities')).json()
    by('activities').replaceChildren(...rows.map(a => {
      const item = el('li'), row = el('div', undefined, 'row'), info = el('div', undefined, 'text')
      item.setAttribute('aria-current', a.id === chosen)
      info.append(el('div', KINDS[a.kind]), el('div', new Date(a.started).toLocaleString(LOCALE, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) + ' · ' + (a.ended ? span(new Date(a.ended) - new Date(a.started)) : tr('En curso'))))
      const view = el('button', tr('Ver')), erase = el('button', tr('Borrar'), 'danger')
      view.onclick = async () => {
        const full = await (await request('/v1/activities/' + a.id)).json()
        chosen = a.id
        figures(full.points, new Date(full.ended || full.started) - new Date(full.started), full.motion)
        await list()
        by('activity-stats').scrollIntoView({ block: 'center' })
      }
      erase.disabled = !a.ended
      erase.onclick = async () => { if (confirm(tr('¿Borrar esta actividad y su recorrido? No se puede deshacer.'))) { await request('/v1/activities/' + a.id, { method: 'DELETE' }); chosen = null; draw(); await list() } }
      row.append(info, view, erase); item.append(row)
      return item
    }))
    by('no-activities').hidden = rows.length > 0
    by('activities').hidden = !rows.length
  }
  function figures(points, ms, motion) {
    const d = distance(points), items = [[tr('Tiempo'), span(ms)], [tr('Distancia'), points.length > 1 ? km(d) : '—'], [tr('Velocidad media'), d > 20 ? (d / ms * 3600).toLocaleString(LOCALE, { maximumFractionDigits: 1 }) + ' km/h' : '—']]
    if (motion?.length) items.push([tr('Movimiento medio'), (motion.reduce((s, m) => s + m.rms, 0) / motion.length).toLocaleString(LOCALE, { maximumFractionDigits: 2 }) + ' m/s²'])
    if (current) items.push([tr('Precisión'), points.length ? '±' + Math.round(points[points.length - 1].accuracy) + ' m' : '—'])
    by('activity-stats').replaceChildren(...items.map(([k, v]) => { const n = el('div'); n.append(el('dt', k), el('dd', v)); return n }))
    route(points)
  }
  function draw() {
    by('activity-start').hidden = by('kind-label').hidden = !!current
    by('activity-start').disabled = false
    by('activity-stop').hidden = !current
    if (current) figures(current.points, Date.now() - current.begun)
    else if (!chosen) { by('activity-stats').replaceChildren(); by('route').hidden = true }
  }
  async function init(api) {
    request = api
    if (db) return
    db = await open()
    by('activity-start').onclick = () => start().catch(e => tell(tr('No se pudo iniciar: {error}', { error: e.message })))
    by('activity-stop').onclick = () => stop().catch(e => tell(tr('No se pudo guardar: {error}', { error: e.message })))
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') flush().catch(() => {}); else stay() })
    addEventListener('online', sync)
    await resume(); draw()
    setInterval(() => { if (current && !by('activity').hidden) draw() }, 1000)
    setInterval(() => flush().then(sync).catch(e => tell(tr('No se pudo guardar en el dispositivo: {error}', { error: e.message }))), 10000)
    sync()
  }
  return { init, save: async () => { if (db) await flush() }, show: () => { draw(); list().catch(() => {}) } }
})()
