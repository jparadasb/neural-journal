'use strict'
// Daily trends. Points are single days and the line is a seven-day average.
const Health = (() => {
  const hours = v => { const m = Math.round(v * 60); return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min` }
  const time = v => { const m = ((Math.round(v * 60) % 1440) + 1440) % 1440; return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}` }
  const plain = (unit, digits = 0) => v => v.toLocaleString('es', { maximumFractionDigits: digits }) + (unit ? ' ' + unit : '')
  const GROUPS = [
    ['Sueño y ánimo', [
      ['sleep_asleep', 'Sueño', hours], ['sleep_start', 'Hora de dormirte', time], ['sleep_end', 'Hora de despertar', time],
      ['mood', 'Ánimo registrado en Salud (−1 a 1)', plain('', 2)], ['wrist_temperature', 'Temperatura de la muñeca', plain('°C', 2)]]],
    ['Actividad', [
      ['steps', 'Pasos', plain('')], ['exercise', 'Ejercicio', plain('min')], ['active_energy', 'Energía activa', plain('kcal')],
      ['basal_energy', 'Energía en reposo', plain('kcal')], ['stand_hours', 'Horas con algún rato de pie', plain('h', 1)], ['stand_time', 'Tiempo de pie', plain('min')],
      ['flights', 'Pisos subidos', plain('', 1)], ['effort', 'Esfuerzo físico medio', plain('MET', 1)], ['cycling', 'Bicicleta', plain('km', 1)]]],
    ['Corazón y respiración', [
      ['resting_heart_rate', 'Pulso en reposo', plain('lpm', 1)], ['walking_heart_rate', 'Pulso al caminar', plain('lpm', 1)], ['hrv', 'Variabilidad cardiaca', plain('ms', 1)],
      ['recovery', 'Bajada del pulso 1 min tras ejercicio', plain('lpm', 1)], ['vo_max', 'Capacidad aeróbica (VO₂ máx.)', plain('', 1)],
      ['respiratory_rate', 'Respiraciones por minuto', plain('', 1)], ['blood_oxygen', 'Oxígeno en sangre', plain('%', 1)],
      ['systolic', 'Tensión sistólica', plain('mmHg')], ['diastolic', 'Tensión diastólica', plain('mmHg')],
      ['afib_burden', 'Fibrilación auricular (estimación de Apple)', plain('%', 1)]]],
    ['Forma de caminar', [
      ['walking_speed', 'Velocidad al caminar', plain('km/h', 2)], ['step_length', 'Longitud del paso', plain('cm', 1)], ['double_support', 'Tiempo con ambos pies apoyados', plain('%', 1)],
      ['asymmetry', 'Asimetría al caminar', plain('%', 1)], ['steadiness', 'Estabilidad al caminar', plain('%', 1)],
      ['stairs_up', 'Velocidad al subir escaleras', plain('m/s', 2)], ['stairs_down', 'Velocidad al bajar escaleras', plain('m/s', 2)]]],
    ['Entorno, hábitos y cuerpo', [
      ['daylight', 'Luz natural', plain('min')], ['noise', 'Ruido ambiental', plain('dB', 1)], ['headphones', 'Volumen de auriculares', plain('dB', 1)],
      ['handwashing', 'Lavado de manos', plain('s')], ['mindful', 'Minutos de atención plena', plain('min')],
      ['weight', 'Peso', plain('kg', 1)], ['body_fat', 'Grasa corporal', plain('%', 1)]]],
  ]
  const PANELS = GROUPS.flatMap(g => g[1])
  const ENDPOINT = location.origin + '/v1/health/sync' // Open this page through the public address.
  const DAY = 864e5, stamp = d => Date.parse(d + 'T00:00:00Z')
  const label = (t, options) => new Date(t).toLocaleDateString('es', { timeZone: 'UTC', ...options })
  const closed = new Set()
  let charts = [], request

  function average(points) {
    return points.map((p, i) => {
      let sum = 0, n = 0
      for (let j = i; j >= 0 && points[j].t > p.t - 7 * DAY; j--) { sum += points[j].v; n++ }
      // Fewer than four days do not describe a week.
      return { t: p.t, v: n > 3 ? sum / n : null }
    })
  }
  function draw(chart, hover) {
    const { canvas, points, line, range, format } = chart
    const css = getComputedStyle(document.documentElement), color = n => css.getPropertyValue(n).trim()
    const ratio = devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight, left = 78, base = h - 20
    if (!w) return
    canvas.width = w * ratio; canvas.height = h * ratio
    const g = canvas.getContext('2d'); g.setTransform(ratio, 0, 0, ratio, 0, 0)
    const values = points.map(p => p.v), low = Math.min(...values), high = Math.max(...values), pad = (high - low) * .08 || Math.abs(high) * .05 || 1
    const x = chart.x = t => left + 6 + (t - range[0]) / Math.max(DAY, range[1] - range[0]) * (w - left - 14)
    const y = v => 6 + (high + pad - v) / (high - low + 2 * pad) * (base - 10)
    g.font = '11px system-ui'; g.lineWidth = 1; g.textBaseline = 'middle'; g.textAlign = 'right'
    for (const v of high === low ? [high] : [low, (low + high) / 2, high]) {
      g.strokeStyle = color('--line'); g.beginPath(); g.moveTo(left, y(v)); g.lineTo(w, y(v)); g.stroke()
      g.fillStyle = color('--muted'); g.fillText(format(v), left - 6, y(v))
    }
    g.textBaseline = 'alphabetic'
    const year = range[1] - range[0] > 300 * DAY ? { month: 'short', year: '2-digit' } : { day: 'numeric', month: 'short' }
    g.textAlign = 'left'; g.fillText(label(range[0], year), left, h - 4)
    g.textAlign = 'right'; g.fillText(label(range[1], year), w - 2, h - 4)
    g.fillStyle = color('--s1'); g.globalAlpha = points.length > 200 ? .3 : .5
    for (const p of points) { g.beginPath(); g.arc(x(p.t), y(p.v), points.length > 200 ? 1.5 : 2.5, 0, 7); g.fill() }
    g.globalAlpha = 1; g.strokeStyle = color('--s1'); g.lineWidth = 2; g.lineJoin = 'round'; g.beginPath()
    let previous = null
    for (const p of line) {
      if (p.v === null) { previous = null; continue }
      if (previous === null || p.t - previous > 7 * DAY) g.moveTo(x(p.t), y(p.v)); else g.lineTo(x(p.t), y(p.v))
      previous = p.t
    }
    g.stroke()
    if (hover !== undefined) {
      g.strokeStyle = color('--muted'); g.lineWidth = 1; g.beginPath(); g.moveTo(x(points[hover].t), 0); g.lineTo(x(points[hover].t), base); g.stroke()
      g.fillStyle = color('--s1'); g.beginPath(); g.arc(x(points[hover].t), y(points[hover].v), 4, 0, 7); g.fill()
    }
  }
  function point(chart, e) {
    let best = 0
    chart.points.forEach((p, i) => { if (Math.abs(chart.x(p.t) - e.offsetX) < Math.abs(chart.x(chart.points[best].t) - e.offsetX)) best = i })
    draw(chart, best)
    const p = chart.points[best], week = chart.line[best].v, tip = by('tip')
    const row = (value, name) => { const n = el('div'); n.append(el('b', value), ' ' + name); return n }
    tip.replaceChildren(el('div', label(p.t, { weekday: 'short', day: 'numeric', month: 'long', year: 'numeric' })), row(chart.format(p.v), 'ese día'))
    if (week !== null) tip.append(row(chart.format(week), 'media de 7 días'))
    tip.hidden = false
    tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + 'px'
    tip.style.top = Math.min(e.clientY + 14, innerHeight - tip.offsetHeight - 8) + 'px'
  }
  // Compare the 14-day median with every 14-day median of the previous year.
  // Medians keep one odd day, such as a nap, from moving the result.
  function changes(days, today) {
    const WINDOW = 14, end = stamp(today)
    const median = (values, last) => {
      const found = []
      for (let i = 0; i < WINDOW; i++) { const v = values.get(last - i * DAY); if (v !== undefined) found.push(v) }
      if (found.length < WINDOW / 2) return null
      found.sort((a, b) => a - b)
      return (found[(found.length - 1) >> 1] + found[found.length >> 1]) / 2
    }
    const found = []
    for (const [key, title, format] of PANELS) {
      const values = new Map(Object.entries(days).filter(([, d]) => typeof d[key] === 'number').map(([d, v]) => [stamp(d), v[key]]))
      const now = median(values, end - DAY) // Today is not complete.
      const past = []
      for (let i = WINDOW + 1; i <= 365; i++) { const m = median(values, end - i * DAY); if (m !== null) past.push(m) }
      if (now === null || past.length < 90) continue
      past.sort((a, b) => a - b)
      const at = q => past[Math.round(q * (past.length - 1))]
      found.push({ title, format, now, low: at(.05), middle: at(.5), high: at(.95) })
    }
    return found
  }
  function compare(days, today) {
    const all = changes(days, today), out = all.filter(c => c.now < c.low || c.now > c.high)
    by('health-change').hidden = !all.length
    by('health-change-rows').replaceChildren(...out.map(c => {
      const row = el('tr')
      row.append(el('td', c.title), el('td', c.format(c.now)), el('td', c.format(c.low) + ' a ' + c.format(c.high)), el('td', c.now > c.high ? (c.format === time ? '▲ Más tarde' : '▲ Por encima') : (c.format === time ? '▼ Más temprano' : '▼ Por debajo')))
      return row
    }))
    const same = all.filter(c => !out.includes(c)).map(c => c.title)
    by('health-same').textContent = (out.length ? '' : 'Nada fuera de lo habitual. ') + (same.length ? 'Dentro de lo habitual: ' + same.join(', ') + '.' : '')
  }
  async function load() {
    const span = Number(by('health-range').value)
    const ago = n => new Date(Date.now() - n * DAY).toLocaleDateString('sv')
    const from = span ? ago(span) : '1970-01-01', since = span ? ago(Math.max(span, 385)) : from
    const { days, events, syncs } = await (await request('/v1/health?since=' + since)).json()
    const moods = {}
    for (const e of events) if (e.kind === 'mood') (moods[new Date(e.started).toLocaleDateString('sv')] ||= []).push(e.valence)
    for (const [d, list] of Object.entries(moods)) (days[d] ||= {}).mood = list.reduce((a, b) => a + b) / list.length
    compare(days, ago(0))
    const keys = Object.keys(days).filter(d => d >= from).sort()
    by('no-health').hidden = keys.length > 0
    by('health-days').hidden = !keys.length
    const sync = syncs.find(s => s.origin === 'sync'), old = syncs.find(s => s.origin === 'export')
    by('health-sync').textContent = [sync && 'Último envío del iPhone: ' + new Date(sync.received).toLocaleString('es'), old && 'Historial importado: ' + new Date(old.received).toLocaleDateString('es')].filter(Boolean).join(' · ')
    by('health-warning').textContent = sync?.report.error ? 'El último envío se rechazó: ' + sync.report.error : sync?.report.ignored?.length ? 'Datos recibidos que no se usan: ' + sync.report.ignored.join(', ') : ''
    const range = keys.length ? [stamp(keys[0]), stamp(keys[keys.length - 1])] : [0, 1]
    by('health-plots').replaceChildren()
    charts = []
    for (const [name, panels] of GROUPS) {
      const group = el('details'), grid = el('div', undefined, 'plots')
      for (const [key, title, format] of panels) {
        const points = keys.filter(d => typeof days[d][key] === 'number').map(d => ({ t: stamp(d), v: days[d][key] }))
        if (!points.length) continue
        const card = el('section', undefined, 'card trend'), canvas = el('canvas')
        canvas.setAttribute('role', 'img'); canvas.setAttribute('aria-label', title + '. Valores en la tabla de días.')
        card.append(el('h2', title), canvas); grid.append(card)
        const chart = { key, title, format, points, line: average(points), range, canvas }
        canvas.onpointermove = e => point(chart, e)
        canvas.onpointerleave = () => { by('tip').hidden = true; draw(chart) }
        charts.push(chart)
      }
      if (!grid.children.length) continue
      group.append(el('summary', name), grid)
      group.open = !closed.has(name)
      // A closed group has no width, so its charts are drawn when it opens.
      group.ontoggle = () => { closed[group.open ? 'delete' : 'add'](name); if (group.open) redraw() }
      by('health-plots').append(group)
    }
    charts.forEach(c => draw(c))
    by('health-head').replaceChildren(el('th', 'Día'), ...charts.map(c => el('th', c.title)))
    by('health-rows').replaceChildren(...keys.reverse().slice(0, 400).map(d => {
      const row = el('tr'); row.append(el('td', d), ...charts.map(c => el('td', typeof days[d][c.key] === 'number' ? c.format(days[d][c.key]) : '—')))
      return row
    }))
  }
  // Names must match the app's metric list exactly.
  const METRICS = ['Step Count', 'Active Energy', 'Walking + Running Distance', 'Apple Exercise Time', 'Time in Daylight', 'Heart Rate', 'Resting Heart Rate', 'Heart Rate Variability', 'Respiratory Rate', 'Blood Oxygen Saturation', 'Apple Sleeping Wrist Temperature', 'Sleep Analysis',
    'Basal Energy Burned', 'Apple Stand Hour', 'Apple Stand Time', 'Flights Climbed', 'Cycling Distance', 'Physical Effort', 'Walking Heart Rate Average', 'VO2 Max', 'Atrial Fibrillation Burden', 'Blood Pressure', 'Walking Speed', 'Walking Step Length', 'Walking Double Support Percentage', 'Walking Asymmetry Percentage', 'Body Fat Percentage', 'Environmental Audio Exposure', 'Headphone Audio Exposure', 'Handwashing', 'Mindful Minutes']
  const AUTOMATIONS = [
    ['Métricas y sueño', { name: 'Neural Journal Metrics', datatype: 'healthMetrics', format: 'json', metrics: METRICS.join(','), aggregatedata: 'true', interval: 'days', aggregatesleep: 'true' }],
    ['Entrenamientos', { name: 'Neural Journal Workouts', datatype: 'workouts', format: 'json', includeroutes: 'false', includeworkoutmetadata: 'true' }],
    ['Estado de ánimo', { name: 'Neural Journal Mood', datatype: 'stateOfMind', format: 'json' }],
  ]
  function automation(options, headers) {
    // The app reads options in order and needs %20, not +, for spaces.
    const all = { url: ENDPOINT, ...options, exportversion: 'v2', period: 'none', syncinterval: 'hours', syncquantity: '1', notifyonupdate: 'false', notifywhenrun: 'false', headers: Object.entries(headers).filter(h => h[1]).flat().join(',') }
    return 'com.HealthExport://automation?' + Object.entries(all).map(([k, v]) => k + '=' + encodeURIComponent(v)).join('&')
  }
  async function setup() {
    const headers = await (await request('/v1/health/setup')).json()
    const rows = []
    for (const [title, options] of AUTOMATIONS) {
      const link = el('a', 'Crear automatización: ' + title, 'button'), row = el('p')
      link.href = automation(options, headers); row.append(link); rows.push(row)
    }
    rows.push(el('p', 'Si los enlaces no funcionan, copia los valores a mano:', 'muted'))
    const add = (name, value) => {
      const button = el('button', 'Copiar ' + name)
      button.disabled = !value
      button.onclick = async () => {
        try { await navigator.clipboard.writeText(value); by('health-copied').textContent = 'Copiado: ' + name } catch { by('health-copied').textContent = 'El navegador no permitió copiar.' }
      }
      const row = el('p'); row.append(button); rows.push(row)
    }
    add('URL', ENDPOINT)
    for (const [name, value] of Object.entries(headers)) { add('nombre: ' + name, name); add('valor de ' + name, value) }
    by('health-copy').replaceChildren(...rows)
  }
  function wire() {
    by('health-setup').onclick = () => setup().catch(failed)
    by('health-range').onchange = () => load().catch(failed)
    by('health-erase').onclick = async () => {
      if (!confirm('¿Borrar todos los datos de Salud del servidor? No se puede deshacer. Los de tu iPhone no cambian.')) return
      try { await request('/v1/health', { method: 'DELETE' }); await load() } catch (error) { failed(error) }
    }
  }
  const redraw = () => { if (!by('health').hidden) charts.forEach(c => draw(c)) }
  addEventListener('resize', redraw)
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', redraw)
  return { show: api => { if (!request) wire(); request = api; return load() } }
})()
