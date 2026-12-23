'use strict'
// Cards with the latest value, and one page per measure with its history.
const Health = (() => {
  const hours = v => { const m = Math.round(v * 60); return `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} min` }
  const time = v => { const m = ((Math.round(v * 60) % 1440) + 1440) % 1440; return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}` }
  const plain = (unit, digits = 0) => v => v.toLocaleString(LOCALE, { maximumFractionDigits: digits }) + (unit ? ' ' + unit : '')
  const GROUPS = [
    [tr('Sueño y ánimo'), 'sleep', [
      ['sleep_asleep', tr('Sueño'), hours], ['sleep_start', tr('Hora de dormirte'), time], ['sleep_end', tr('Hora de despertar'), time],
      ['mood', tr('Ánimo registrado en Salud (−1 a 1)'), plain('', 2)], ['wrist_temperature', tr('Temperatura de la muñeca'), plain('°C', 2)]]],
    [tr('Actividad'), 'move', [
      ['steps', tr('Pasos'), plain('')], ['exercise', tr('Ejercicio'), plain('min')], ['active_energy', tr('Energía activa'), plain('kcal')],
      ['basal_energy', tr('Energía en reposo'), plain('kcal')], ['stand_hours', tr('Horas con algún rato de pie'), plain('h', 1)], ['stand_time', tr('Tiempo de pie'), plain('min')],
      ['flights', tr('Pisos subidos'), plain('', 1)], ['effort', tr('Esfuerzo físico medio'), plain('MET', 1)], ['cycling', tr('Bicicleta'), plain('km', 1)]]],
    [tr('Corazón y respiración'), 'heart', [
      ['resting_heart_rate', tr('Pulso en reposo'), plain(tr('lpm'), 1)], ['walking_heart_rate', tr('Pulso al caminar'), plain(tr('lpm'), 1)], ['hrv', tr('Variabilidad cardiaca'), plain('ms', 1)],
      ['recovery', tr('Bajada del pulso 1 min tras ejercicio'), plain(tr('lpm'), 1)], ['vo_max', tr('Capacidad aeróbica (VO₂ máx.)'), plain('', 1)],
      ['respiratory_rate', tr('Respiraciones por minuto'), plain('', 1)], ['blood_oxygen', tr('Oxígeno en sangre'), plain('%', 1)],
      ['systolic', tr('Tensión sistólica'), plain('mmHg')], ['diastolic', tr('Tensión diastólica'), plain('mmHg')],
      ['afib_burden', tr('Fibrilación auricular (estimación de Apple)'), plain('%', 1)]]],
    [tr('Forma de caminar'), 'walk', [
      ['walking_speed', tr('Velocidad al caminar'), plain('km/h', 2)], ['step_length', tr('Longitud del paso'), plain('cm', 1)], ['double_support', tr('Tiempo con ambos pies apoyados'), plain('%', 1)],
      ['asymmetry', tr('Asimetría al caminar'), plain('%', 1)], ['steadiness', tr('Estabilidad al caminar'), plain('%', 1)],
      ['stairs_up', tr('Velocidad al subir escaleras'), plain('m/s', 2)], ['stairs_down', tr('Velocidad al bajar escaleras'), plain('m/s', 2)]]],
    [tr('Entorno, hábitos y cuerpo'), 'world', [
      ['daylight', tr('Luz natural'), plain('min')], ['noise', tr('Ruido ambiental'), plain('dB', 1)], ['headphones', tr('Volumen de auriculares'), plain('dB', 1)],
      ['handwashing', tr('Lavado de manos'), plain('s')], ['mindful', tr('Minutos de atención plena'), plain('min')],
      ['weight', tr('Peso'), plain('kg', 1)], ['body_fat', tr('Grasa corporal'), plain('%', 1)]]],
  ]
  const PANELS = GROUPS.flatMap(([, style, panels]) => panels.map(([key, title, format]) => ({ key, title, format, style })))
  // Daily totals start at zero and are drawn as bars. The rest are lines.
  const TOTALS = new Set(['steps', 'exercise', 'active_energy', 'basal_energy', 'stand_hours', 'stand_time', 'flights', 'cycling', 'daylight', 'handwashing', 'mindful'])
  const BARS = new Set([...TOTALS, 'sleep_asleep'])
  const RANGES = [['7', tr('S'), tr('7 días')], ['30', tr('M'), tr('30 días')], ['182', tr('6 M'), tr('6 meses')], ['365', tr('A'), tr('1 año')], ['0', tr('Todo'), tr('Todo el historial')]]
  const ENDPOINT = location.origin + '/v1/health/sync' // Open this page through the public address.
  const DAY = 864e5, stamp = d => Date.parse(d + 'T00:00:00Z')
  const label = (t, options) => new Date(t).toLocaleDateString(LOCALE, { timeZone: 'UTC', ...options })
  const local = d => d.toLocaleDateString('sv')
  const ago = n => { const d = new Date(); d.setDate(d.getDate() - n); return local(d) }
  let request, cache = null, chosen = '30', chart = null, open = null, sparks = []

  function day(t, short) {
    const gap = Math.round((stamp(ago(0)) - t) / DAY)
    if (gap === 0) return tr('Hoy')
    if (gap === 1) return tr('Ayer')
    return label(t, { day: 'numeric', month: short ? 'short' : 'long', ...(gap > 300 && { year: 'numeric' }) })
  }
  // Numbers stay large and their units small.
  function figure(node, text) {
    node.replaceChildren(...text.split(/(\d[\d.,:]*)/).filter(Boolean).map(part => /\d/.test(part) || part === '−' || part === '-' ? document.createTextNode(part) : el('small', part)))
    return node
  }
  function icon(name) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), use = document.createElementNS('http://www.w3.org/2000/svg', 'use')
    svg.setAttribute('class', 'icon'); svg.setAttribute('aria-hidden', 'true'); use.setAttribute('href', '#i-' + name); svg.append(use)
    return svg
  }
  const series = (days, key) => Object.keys(days).filter(d => typeof days[d][key] === 'number').sort().map(d => ({ t: stamp(d), v: days[d][key] }))
  const theme = () => { const css = getComputedStyle(document.documentElement); return n => css.getPropertyValue(n).trim() }
  function surface(canvas) {
    const ratio = devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight
    if (!w) return null
    canvas.width = w * ratio; canvas.height = h * ratio
    const g = canvas.getContext('2d'); g.setTransform(ratio, 0, 0, ratio, 0, 0)
    return [g, w, h]
  }
  function column(g, x, y, w, base, r) {
    r = Math.min(r, w / 2, Math.max(0, base - y))
    g.beginPath(); g.moveTo(x, base); g.lineTo(x, y + r); g.quadraticCurveTo(x, y, x + r, y)
    g.lineTo(x + w - r, y); g.quadraticCurveTo(x + w, y, x + w, y + r); g.lineTo(x + w, base); g.fill()
  }

  // The last 14 days, ending at the most recent value.
  function spark({ canvas, points, panel }) {
    const area = surface(canvas), color = theme()
    if (!area) return
    const [g, w, h] = area, last = points[points.length - 1].t
    const near = points.filter(p => p.t > last - 14 * DAY), slot = w / 14, x = p => w - ((last - p.t) / DAY + .5) * slot
    const bars = BARS.has(panel.key), values = near.map(p => p.v), low = bars ? 0 : Math.min(...values), high = Math.max(...values)
    const y = v => high === low ? h / 2 : 5 + (high - v) / (high - low) * (h - 10)
    if (bars) near.forEach((p, i) => {
      g.fillStyle = color(i === near.length - 1 ? '--' + panel.style : '--axis')
      const top = high ? 2 + (1 - p.v / high) * (h - 3) : h - 1
      column(g, x(p) - slot / 2 + 1, Math.min(top, h - 1), slot - 2, h, 2)
    })
    else {
      g.strokeStyle = color('--axis'); g.lineWidth = 2; g.lineJoin = 'round'
      g.beginPath(); near.forEach((p, i) => i ? g.lineTo(x(p), y(p.v)) : g.moveTo(x(p), y(p.v))); g.stroke()
      const end = near[near.length - 1]
      g.fillStyle = color('--' + panel.style); g.beginPath(); g.arc(x(end), y(end.v), 4, 0, 7); g.fill()
    }
  }
  function card(panel, days) {
    const points = series(days, panel.key)
    if (!points.length) return null
    const last = points[points.length - 1], link = el('a', undefined, 'metric'), title = el('h3'), canvas = el('canvas')
    link.href = '#salud/' + panel.key; link.style.setProperty('--c', `var(--${panel.style})`)
    title.append(icon(panel.style), panel.title); canvas.setAttribute('aria-hidden', 'true')
    link.append(title, el('div', day(last.t, true), 'when'), figure(el('div', undefined, 'value'), panel.format(last.v)), canvas)
    sparks.push({ canvas, points, panel })
    return link
  }

  // Slots of the chosen range. Longer ranges average the days in each slot.
  function slots(points, span) {
    const today = stamp(ago(0)), first = points.length ? points[0].t : today, list = []
    const month = (t, n) => { const d = new Date(t); return Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + n, 1) }
    if (span === 7 || span === 30) for (let i = span - 1; i >= 0; i--) list.push({ from: today - i * DAY, to: today - (i - 1) * DAY })
    else if (span === 182) for (let i = 25; i >= 0; i--) list.push({ from: today - (i * 7 + 6) * DAY, to: today - (i * 7 - 1) * DAY })
    else {
      const step = span === 0 && today - first > 3 * 365 * DAY ? 3 : 1
      let from = span ? month(today, -11) : month(first, -(new Date(first).getUTCMonth() % step))
      for (; from <= today; from = month(from, step)) list.push({ from, to: month(from, step) })
    }
    let i = 0
    for (const s of list) {
      while (i < points.length && points[i].t < s.from) i++
      let sum = 0
      for (s.n = 0; i < points.length && points[i].t < s.to; i++) { sum += points[i].v; s.n++ }
      s.v = s.n ? sum / s.n : null
    }
    return list
  }
  function name(s, span) {
    if (s.to - s.from <= DAY) return label(s.from, { weekday: 'short', day: 'numeric', month: 'long', year: 'numeric' })
    if (span === 182) return label(s.from, { day: 'numeric', month: 'short' }) + ' – ' + label(s.to - DAY, { day: 'numeric', month: 'short', year: 'numeric' })
    const last = label(s.to - DAY, { month: 'long', year: 'numeric' })
    return s.to - s.from > 32 * DAY ? label(s.from, { month: 'short' }) + ' – ' + last : last
  }
  function tick(s, i, span) {
    if (span === 7) return label(s.from, { weekday: 'short' })
    const d = new Date(s.from)
    if (span === 30) return i % 7 === 1 ? label(s.from, { day: 'numeric', month: 'short' }) : ''
    if (span === 182) return d.getUTCDate() <= 7 ? label(s.from, { month: 'short' }) : ''
    if (span === 365) return label(s.from, { month: 'short' })
    return d.getUTCMonth() === 0 ? String(d.getUTCFullYear()) : ''
  }
  function scale(low, high, timed) {
    const raw = (high - low) / 3 || Math.abs(high) / 3 || 1, unit = 10 ** Math.floor(Math.log10(raw))
    const steps = timed ? [.25, .5, 1, 2, 3, 4, 6, 12] : [1, 2, 5, 10].map(n => n * unit)
    const step = steps.find(n => n >= raw) || raw
    const from = Math.floor(low / step + 1e-9) * step, ticks = []
    for (let i = 0; i < 9; i++) { ticks.push(Number((from + i * step).toPrecision(12))); if (ticks[i] >= high - 1e-9) break }
    if (ticks.length < 2) ticks.push(from + step)
    return ticks
  }
  function draw(hover) {
    const area = chart && surface(chart.canvas)
    if (!area) return
    const [g, w, h] = area, { list, panel, span } = chart, color = theme(), bars = BARS.has(panel.key), tint = color('--' + panel.style)
    const values = list.filter(s => s.n).map(s => s.v)
    g.font = '12px system-ui'
    if (!values.length) { g.fillStyle = color('--muted'); g.textAlign = 'center'; g.fillText(tr('Sin datos en este periodo'), w / 2, h / 2); return }
    const timed = panel.format === hours || panel.format === time
    const ticks = scale(bars ? 0 : Math.min(...values), Math.max(...values), timed), low = ticks[0], high = ticks[ticks.length - 1]
    const right = w - Math.max(...ticks.map(v => g.measureText(panel.format(v)).width)) - 8, base = h - 24, slot = right / list.length
    const y = v => 8 + (high - v) / (high - low) * (base - 8), x = chart.x = i => (i + .5) * slot
    g.lineWidth = 1; g.textAlign = 'left'; g.textBaseline = 'middle'
    for (const v of ticks) {
      g.strokeStyle = color('--line'); g.beginPath(); g.moveTo(0, y(v)); g.lineTo(right, y(v)); g.stroke()
      g.fillStyle = color('--muted'); g.fillText(panel.format(v), right + 8, y(v))
    }
    g.textAlign = 'center'; g.textBaseline = 'alphabetic'
    let free = 0
    list.forEach((s, i) => {
      const text = tick(s, i, span), half = g.measureText(text).width / 2, at = Math.max(half, Math.min(x(i), right - half))
      if (text && at - half >= free) { g.fillText(text, at, h - 5); free = at + half + 6 }
    })
    if (hover !== undefined) { g.strokeStyle = color('--muted'); g.beginPath(); g.moveTo(x(hover), 4); g.lineTo(x(hover), base); g.stroke() }
    if (bars) {
      const wide = Math.max(1, Math.min(24, slot - 2))
      list.forEach((s, i) => { if (!s.n) return; g.globalAlpha = hover === undefined || hover === i ? 1 : .45; g.fillStyle = tint; column(g, x(i) - wide / 2, y(s.v), wide, base, 4) })
      g.globalAlpha = 1
      return
    }
    g.strokeStyle = tint; g.lineWidth = 2; g.lineJoin = 'round'; g.beginPath()
    let last = null
    list.forEach((s, i) => { if (!s.n) return; if (last === null || i - last > 3) g.moveTo(x(i), y(s.v)); else g.lineTo(x(i), y(s.v)); last = i })
    g.stroke()
    list.forEach((s, i) => {
      if (!s.n) return
      g.beginPath(); g.arc(x(i), y(s.v), i === hover ? 6 : 4, 0, 7)
      g.fillStyle = tint; g.fill(); g.strokeStyle = color('--surface'); g.lineWidth = 2; g.stroke()
    })
  }
  function point(e) {
    if (!chart?.x) return
    let best = -1
    chart.list.forEach((s, i) => { if (s.n && (best < 0 || Math.abs(chart.x(i) - e.offsetX) < Math.abs(chart.x(best) - e.offsetX))) best = i })
    if (best < 0) return
    draw(best)
    const s = chart.list[best], tip = by('tip'), row = el('div')
    row.append(el('b', chart.panel.format(s.v)), s.to - s.from > DAY ? ' ' + (s.n === 1 ? tr('media de 1 día') : tr('media de {n} días', { n: s.n })) : '')
    tip.replaceChildren(el('div', name(s, chart.span)), row)
    tip.hidden = false
    tip.style.left = Math.max(8, Math.min(e.clientX - tip.offsetWidth / 2, innerWidth - tip.offsetWidth - 8)) + 'px'
    tip.style.top = Math.max(8, e.clientY - tip.offsetHeight - 24) + 'px'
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
    for (const { key, title, format, style } of PANELS) {
      const values = new Map(Object.entries(days).filter(([, d]) => typeof d[key] === 'number').map(([d, v]) => [stamp(d), v[key]]))
      const now = median(values, end - DAY) // Today is not complete.
      const past = []
      for (let i = WINDOW + 1; i <= 365; i++) { const m = median(values, end - i * DAY); if (m !== null) past.push(m) }
      if (now === null || past.length < 90) continue
      past.sort((a, b) => a - b)
      const at = q => past[Math.round(q * (past.length - 1))]
      found.push({ key, title, format, style, now, low: at(.05), middle: at(.5), high: at(.95) })
    }
    return found
  }
  const outside = c => c.now < c.low || c.now > c.high
  function changeRow(c) {
    const item = el('li'), link = el('a'), info = el('div', undefined, 'text'), clockwise = c.format === time
    const mark = icon(c.style); mark.style.color = `var(--${c.style})`
    link.href = '#salud/' + c.key
    info.append(el('div', c.title), el('div', tr('Habitual: {low} a {high}', { low: c.format(c.low), high: c.format(c.high) })))
    const end = el('div', undefined, 'end'), now = el('strong', c.format(c.now)); now.style.color = 'var(--ink)'
    end.append(now, el('div', c.now > c.high ? (clockwise ? tr('▲ Más tarde') : tr('▲ Por encima')) : (clockwise ? tr('▼ Más temprano') : tr('▼ Por debajo'))))
    link.append(mark, info, end); item.append(link)
    return item
  }
  // One year is enough for every page except the full history.
  async function load(all) {
    if (cache && Date.now() - cache.at < 60000 && (cache.all || !all)) return cache
    const { days, events, syncs } = await (await request('/v1/health' + (all ? '' : '?since=' + ago(385)))).json()
    const moods = {}
    for (const e of events) if (e.kind === 'mood') (moods[local(new Date(e.started))] ||= []).push(e.valence)
    for (const [d, list] of Object.entries(moods)) (days[d] ||= {}).mood = list.reduce((a, b) => a + b) / list.length
    return cache = { at: Date.now(), all, days, syncs, changes: changes(days, ago(0)) }
  }
  function pins() {
    try { const saved = JSON.parse(localStorage.getItem('pinned')); if (Array.isArray(saved)) return saved } catch { /* use the defaults */ }
    return ['sleep_asleep', 'resting_heart_rate', 'hrv', 'steps', 'exercise', 'respiratory_rate']
  }
  async function summary() {
    const { days, changes: all } = await load()
    if (by('summary-view').hidden) return
    sparks = []
    const cards = pins().map(key => PANELS.find(p => p.key === key)).filter(Boolean).map(p => card(p, days)).filter(Boolean)
    by('pinned').replaceChildren(...cards)
    by('no-pinned').hidden = cards.length > 0
    const out = all.filter(outside)
    by('highlights').hidden = !out.length
    by('highlight-rows').replaceChildren(...out.slice(0, 4).map(changeRow))
    sparks.forEach(spark)
  }
  async function browse() {
    const { days, syncs, changes: all } = await load()
    if (by('health').hidden) return
    const keys = Object.keys(days).sort(), out = all.filter(outside)
    by('no-health').hidden = keys.length > 0
    by('health-days').hidden = !keys.length
    by('health-change').hidden = !all.length
    by('health-change-rows').hidden = !out.length
    by('health-change-rows').replaceChildren(...out.map(changeRow))
    const same = all.filter(c => !outside(c)).map(c => c.title)
    by('health-same').textContent = (out.length ? '' : tr('Nada fuera de lo habitual.') + ' ') + (same.length ? tr('Dentro de lo habitual: {list}.', { list: same.join(', ') }) : '')
    const sync = syncs.find(s => s.origin === 'sync'), old = syncs.find(s => s.origin === 'export')
    by('health-sync').textContent = [sync && tr('Último envío del iPhone: {date}', { date: new Date(sync.received).toLocaleString(LOCALE) }), old && tr('Historial importado: {date}', { date: new Date(old.received).toLocaleDateString(LOCALE) })].filter(Boolean).join(' · ')
    by('health-warning').textContent = sync?.report.error ? tr('El último envío se rechazó: {error}', { error: tr(sync.report.error) }) : sync?.report.ignored?.length ? tr('Datos recibidos que no se usan: {list}', { list: sync.report.ignored.join(', ') }) : ''
    sparks = []
    by('health-groups').replaceChildren(...GROUPS.flatMap(([title, , panels]) => {
      const cards = panels.map(([key]) => card(PANELS.find(p => p.key === key), days)).filter(Boolean), grid = el('div', undefined, 'grid')
      grid.append(...cards)
      return cards.length ? [el('h2', title), grid] : []
    }))
    sparks.forEach(spark)
    table()
  }
  // Built only when opened: it holds thousands of cells.
  function table() {
    if (!by('health-days').open || !cache) return
    const { days } = cache, keys = Object.keys(days).sort().reverse(), shown = PANELS.filter(p => keys.some(d => typeof days[d][p.key] === 'number'))
    by('health-head').replaceChildren(el('th', tr('Día')), ...shown.map(p => el('th', p.title)))
    by('health-rows').replaceChildren(...keys.map(d => {
      const row = el('tr'); row.append(el('td', d), ...shown.map(p => el('td', typeof days[d][p.key] === 'number' ? p.format(days[d][p.key]) : '—')))
      return row
    }))
  }
  async function detail(key) {
    const panel = PANELS.find(p => p.key === key)
    if (!panel) { location.replace('#salud'); return }
    open = key
    by('title').textContent = panel.title
    for (const b of by('detail-range').children) b.setAttribute('aria-pressed', b.dataset.range === chosen)
    const range = chosen, span = Number(range), { days, changes: all } = await load(span === 0)
    if (by('health-detail').hidden || open !== key || chosen !== range) return
    const points = series(days, key), list = slots(points, span), today = stamp(ago(0))
    // Today's total is still growing, so it would lower the average.
    const counted = points.filter(p => p.t >= list[0].from && !(TOTALS.has(key) && p.t === today)), values = counted.map(p => p.v)
    by('detail-label').textContent = values.length ? (panel.format === time ? tr('Media') : tr('Media diaria')) : tr('Sin datos en este periodo')
    figure(by('detail-value'), values.length ? panel.format(values.reduce((a, b) => a + b) / values.length) : '—')
    by('detail-dates').textContent = tr('{date} – hoy', { date: label(list[0].from, { day: 'numeric', month: 'short', year: 'numeric' }) })
    const last = points[points.length - 1], usual = all.find(c => c.key === key), items = []
    if (last) items.push([tr('Último · {date}', { date: day(last.t, true) }), panel.format(last.v)])
    if (values.length) items.push([panel.format === time ? tr('Más temprano') : tr('Mínimo'), panel.format(Math.min(...values))], [panel.format === time ? tr('Más tarde') : tr('Máximo'), panel.format(Math.max(...values))])
    if (usual) items.push([tr('Mediana de 14 días'), panel.format(usual.now)], [tr('Habitual en el último año'), tr('{low} a {high}', { low: panel.format(usual.low), high: panel.format(usual.high) })])
    by('detail-stats').replaceChildren(...items.map(([k, v]) => { const n = el('div'); n.append(el('dt', k), el('dd', v)); return n }))
    by('detail-rows').replaceChildren(...list.filter(s => s.n).reverse().map(s => { const row = el('tr'); row.append(el('td', name(s, span)), el('td', panel.format(s.v)), el('td', s.n)); return row }))
    by('detail-pin').textContent = pins().includes(key) ? tr('Quitar de Resumen') : tr('Fijar en Resumen')
    const canvas = by('detail-plot')
    canvas.setAttribute('aria-label', tr('{name}, {range}. Los números están en Valores.', { name: panel.title, range: RANGES.find(r => r[0] === range)[2] }))
    chart = { canvas, list, panel, span }
    draw()
  }
  // Names must match the app's metric list exactly.
  const METRICS = ['Step Count', 'Active Energy', 'Walking + Running Distance', 'Apple Exercise Time', 'Time in Daylight', 'Heart Rate', 'Resting Heart Rate', 'Heart Rate Variability', 'Respiratory Rate', 'Blood Oxygen Saturation', 'Apple Sleeping Wrist Temperature', 'Sleep Analysis',
    'Basal Energy Burned', 'Apple Stand Hour', 'Apple Stand Time', 'Flights Climbed', 'Cycling Distance', 'Physical Effort', 'Walking Heart Rate Average', 'VO2 Max', 'Atrial Fibrillation Burden', 'Blood Pressure', 'Walking Speed', 'Walking Step Length', 'Walking Double Support Percentage', 'Walking Asymmetry Percentage', 'Body Fat Percentage', 'Environmental Audio Exposure', 'Headphone Audio Exposure', 'Handwashing', 'Mindful Minutes']
  const AUTOMATIONS = [
    [tr('Métricas y sueño'), { name: 'Neural Journal Metrics', datatype: 'healthMetrics', format: 'json', metrics: METRICS.join(','), aggregatedata: 'true', interval: 'days', aggregatesleep: 'true' }],
    [tr('Entrenamientos'), { name: 'Neural Journal Workouts', datatype: 'workouts', format: 'json', includeroutes: 'false', includeworkoutmetadata: 'true' }],
    [tr('Estado de ánimo'), { name: 'Neural Journal Mood', datatype: 'stateOfMind', format: 'json' }],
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
      const link = el('a', tr('Crear automatización: {name}', { name: title }), 'button'), row = el('p')
      link.href = automation(options, headers); row.append(link); rows.push(row)
    }
    rows.push(el('p', tr('Si los enlaces no funcionan, copia los valores a mano:'), 'muted'))
    const add = (name, value) => {
      const button = el('button', tr('Copiar {name}', { name }))
      button.disabled = !value
      button.onclick = async () => {
        try { await navigator.clipboard.writeText(value); by('health-copied').textContent = tr('Copiado: {name}', { name }) } catch { by('health-copied').textContent = tr('El navegador no permitió copiar.') }
      }
      const row = el('p'); row.append(button); rows.push(row)
    }
    add('URL', ENDPOINT)
    for (const [name, value] of Object.entries(headers)) { add(tr('nombre: {name}', { name }), name); add(tr('valor de {name}', { name }), value) }
    by('health-copy').replaceChildren(...rows)
  }
  function wire() {
    by('health-setup').onclick = () => setup().catch(failed)
    by('detail-range').append(...RANGES.map(([range, short, title]) => {
      const button = el('button', short); button.dataset.range = range; button.setAttribute('aria-label', title)
      button.onclick = () => { chosen = range; detail(open).catch(failed) }
      return button
    }))
    by('detail-pin').onclick = () => {
      const now = pins(), next = now.includes(open) ? now.filter(k => k !== open) : [...now, open]
      try { localStorage.setItem('pinned', JSON.stringify(next)) } catch { return }
      by('detail-pin').textContent = next.includes(open) ? tr('Quitar de Resumen') : tr('Fijar en Resumen')
    }
    by('detail-plot').onpointermove = by('detail-plot').onpointerdown = point
    by('detail-plot').onpointerleave = by('detail-plot').onpointercancel = () => { by('tip').hidden = true; draw() }
    by('health-days').ontoggle = table
    by('health-erase').onclick = async () => {
      if (!confirm(tr('¿Borrar todos los datos de Salud del servidor? No se puede deshacer. Los de tu iPhone no cambian.'))) return
      try { await request('/v1/health', { method: 'DELETE' }); cache = null; await browse() } catch (error) { failed(error) }
    }
  }
  const redraw = () => {
    if (!by('health').hidden || !by('summary-view').hidden) sparks.forEach(spark)
    if (!by('health-detail').hidden) draw()
  }
  addEventListener('resize', redraw)
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', redraw)
  const ready = api => { if (!request) { request = api; wire() } }
  return {
    summary: api => { ready(api); return summary() },
    show: (api, key) => { ready(api); chart = null; return key ? detail(key) : browse() },
  }
})()
