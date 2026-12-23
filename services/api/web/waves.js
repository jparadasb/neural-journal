'use strict'
// Decorative 3D ribbons. Height follows each band's share of recent EEG power.
const Waves = (() => {
  const BANDS = [
    ['Delta', 1, 4, '#9887ef'], ['Theta', 4, 8, '#e24d8b'], [tr('Alfa'), 8, 13, '#338ced'],
    ['Beta', 13, 30, '#00a888'], ['Gamma', 30, 44, '#d28e05'],
  ]
  const STRANDS = 26, POINTS = 200, SIZE = 512, RATE = 256
  const share = BANDS.map(() => 0), shown = BANDS.map(() => 0.06)
  let gl, canvas, uniforms, visible = true, yaw = 0, drag = null, started = 0, still = false, dirty = true

  const VERTEX = `attribute vec2 p; uniform float time, amp, band, aspect, yaw; varying float glow;
void main(){
  float u=p.x, s=p.y, k=band*1.7;
  float env=exp(-u*u*1.9);
  float w=sin(u*(3.2+band*1.1)+time*(.55+band*.12)+s*1.5+k)*.62
         +sin(u*(6.1+band*1.7)-time*(.8+band*.1)+s*2.6+k*2.)*.28
         +sin(u*1.7+time*.33+s*3.1)*.25;
  vec3 q=vec3(u*2.5, w*env*amp*1.25, (band-2.)*.34+(s-.5)*.75);
  float cy=cos(yaw), sy=sin(yaw); q=vec3(cy*q.x+sy*q.z, q.y, cy*q.z-sy*q.x);
  float a=.42; q=vec3(q.x, cos(a)*q.y-sin(a)*q.z, sin(a)*q.y+cos(a)*q.z);
  float d=3.7-q.z;
  glow=env*(.25+.75*s)*clamp(1.25-(d-2.6)*.28,.25,1.);
  gl_Position=vec4(q.x*1.9/max(aspect,1.05)*1.25, q.y*2.5, 0., d);
}`
  const FRAGMENT = `precision mediump float; uniform vec3 color; varying float glow;
void main(){ gl_FragColor=vec4(color*glow*.75, 1.); }`

  function shader(type, source) {
    const s = gl.createShader(type)
    gl.shaderSource(s, source); gl.compileShader(s)
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s))
    return s
  }
  function setup() {
    gl = canvas.getContext('webgl', { antialias: true, alpha: false })
    if (!gl) return false
    const program = gl.createProgram()
    gl.attachShader(program, shader(gl.VERTEX_SHADER, VERTEX))
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, FRAGMENT))
    gl.linkProgram(program); gl.useProgram(program)
    uniforms = Object.fromEntries(['time', 'amp', 'band', 'aspect', 'yaw', 'color'].map(n => [n, gl.getUniformLocation(program, n)]))
    const v = new Float32Array(STRANDS * POINTS * 2)
    for (let s = 0, i = 0; s < STRANDS; s++) for (let x = 0; x < POINTS; x++) { v[i++] = x / (POINTS - 1) * 2 - 1; v[i++] = s / (STRANDS - 1) }
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
    gl.bufferData(gl.ARRAY_BUFFER, v, gl.STATIC_DRAW)
    gl.enableVertexAttribArray(0); gl.bindAttribLocation(program, 0, 'p')
    gl.vertexAttribPointer(gl.getAttribLocation(program, 'p'), 2, gl.FLOAT, false, 0, 0)
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE)
    gl.clearColor(.035, .05, .075, 1)
    return true
  }

  function fft(re) {
    const n = re.length, im = new Float64Array(n)
    for (let i = 1, j = 0; i < n; i++) {
      let bit = n >> 1
      for (; j & bit; bit >>= 1) j ^= bit
      j ^= bit
      if (i < j) { const t = re[i]; re[i] = re[j]; re[j] = t }
    }
    for (let len = 2; len <= n; len <<= 1) {
      for (let i = 0; i < n; i += len) for (let k = 0; k < len / 2; k++) {
        const a = -2 * Math.PI * k / len, c = Math.cos(a), s = Math.sin(a), o = i + k, q = o + len / 2
        const x = re[q] * c - im[q] * s, y = re[q] * s + im[q] * c
        re[q] = re[o] - x; im[q] = im[o] - y; re[o] += x; im[o] += y
      }
    }
    return re.map((v, i) => v * v + im[i] * im[i])
  }
  // Also rates each channel's contact. Clipping channels are left out of the shares.
  function analyse(data, names) {
    const total = BANDS.map(() => 0), contact = {}
    let used = 0
    for (const n of names) {
      const c = data[n]
      if (!c || c.v.length < SIZE) continue
      const x = Float64Array.from(c.v.slice(-SIZE))
      if (c.unit === 'uV' && x.filter(v => Math.abs(v) > 990).length > SIZE * 0.01) { contact[n] = 'bad'; continue }
      const mean = x.reduce((a, b) => a + b) / SIZE
      const power = fft(x.map((v, i) => (v - mean) * (0.5 - 0.5 * Math.cos(2 * Math.PI * i / SIZE))))
      const sums = BANDS.map(([, lo, hi]) => { let s = 0; for (let k = Math.ceil(lo * SIZE / RATE); k < hi * SIZE / RATE; k++) s += power[k]; return s })
      const all = sums.reduce((a, b) => a + b)
      if (c.unit === 'uV') {
        // RMS in microvolts. 0.375 is the mean square of the Hann window.
        const rms = p => Math.sqrt(2 * p / (0.375 * SIZE * SIZE))
        const mains = Math.max(...[50, 60].map(f => { const k = f * SIZE / RATE; return power[k - 1] + power[k] + power[k + 1] }))
        contact[n] = rms(all) > 100 ? 'bad' : rms(all) > 40 || rms(mains) > 100 ? 'fair' : 'good'
      }
      if (!(all > 0)) continue
      sums.forEach((s, i) => { total[i] += s / all }); used++
    }
    total.forEach((s, i) => { share[i] = used ? s / used : 0 })
    dirty = true
    return { contact, share: used ? [...share] : null }
  }
  function rest() { share.fill(0); dirty = true }

  function render(now) {
    if (!gl || !visible || gl.isContextLost() || !canvas.clientWidth || (still && !dirty)) return
    dirty = false
    const ratio = Math.min(devicePixelRatio || 1, 2)
    const w = Math.round(canvas.clientWidth * ratio), h = Math.round(canvas.clientHeight * ratio)
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h }
    gl.viewport(0, 0, w, h); gl.clear(gl.COLOR_BUFFER_BIT)
    const time = still ? 4 : (now - started) / 1000
    gl.uniform1f(uniforms.time, time)
    gl.uniform1f(uniforms.aspect, w / h / 2.2)
    gl.uniform1f(uniforms.yaw, yaw + (still ? 0 : Math.sin(time * 0.13) * 0.16))
    BANDS.forEach(([, , , hex], b) => {
      // The square root keeps weaker bands visible next to a dominant one.
      const target = 0.06 + Math.sqrt(share[b]) * 0.6
      shown[b] = still ? target : shown[b] + (target - shown[b]) * 0.035
      const n = parseInt(hex.slice(1), 16)
      gl.uniform1f(uniforms.band, b)
      gl.uniform1f(uniforms.amp, shown[b])
      gl.uniform3f(uniforms.color, (n >> 16) / 255, (n >> 8 & 255) / 255, (n & 255) / 255)
      for (let s = 0; s < STRANDS; s++) gl.drawArrays(gl.LINE_STRIP, s * POINTS, POINTS)
    })
  }
  function init(node) {
    canvas = node; started = performance.now()
    const calm = matchMedia('(prefers-reduced-motion: reduce)')
    still = calm.matches
    calm.onchange = () => { still = calm.matches; dirty = true }
    try { if (!setup()) return false } catch { gl = null; return false }
    canvas.addEventListener('webglcontextlost', e => e.preventDefault())
    canvas.addEventListener('webglcontextrestored', () => { setup(); dirty = true })
    new IntersectionObserver(([e]) => { visible = e.isIntersecting }).observe(canvas)
    canvas.onpointerdown = e => { drag = { x: e.clientX, yaw }; canvas.setPointerCapture(e.pointerId) }
    canvas.onpointermove = e => { if (drag) { yaw = Math.max(-1, Math.min(1, drag.yaw + (e.clientX - drag.x) / 250)); dirty = true } }
    canvas.onpointerup = canvas.onpointercancel = () => { drag = null }
    addEventListener('resize', () => { dirty = true })
    return true
  }
  return { BANDS, init, analyse, rest, render }
})()
