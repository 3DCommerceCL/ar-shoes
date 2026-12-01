// app.js — orquestador principal del loop AR
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { initPose, detectPose, footCandidates, getTrackerMode, getActiveEP } from './pose.js';
import { FeetTracker } from './tracker.js';
import { FootTilt } from './pose3d.js';
import { OneEuroFilter } from './filter.js';
import {
  initRenderer, loadShoeGLB, buildOccluder, setGravityUp, getGravityUp, camaraVideo,
  updateShoeTransforms, updateMask, renderFrame, setShoeOpacity,
} from './renderer.js';

const GLB_PATH  = './models/shoe_web.glb';
const STATUS_EL = document.getElementById('status');
const PARAMS    = new URLSearchParams(location.search);
const DEBUG     = PARAMS.get('debug') === '1';
// Inclinación propia del pie (talón levantado, de costado) con PnP: APAGADA por defecto, ?giro=1 la
// prende. Medido en los 15 videos reales (pie casi siempre apoyado; banco marea.mjs, 1 dic):
// inventaba inclinaciones ~20 veces por minuto (>3° el 24% del tiempo) y filtrando fuerte seguía en
// 7–10 por minuto. Era el "mareo" del zapato. Con los keypoints de hoy no alcanza: volver a probar
// cuando el modelo se entrene con las etiquetas de Jarvis.
const GIRO      = PARAMS.get('giro') === '1';

let videoEl, canvasEl;
let isRunning     = false;
let firstDetected = false;
let detMs         = 0;       // latencia media de inferencia (para ?debug=1)
let tilt          = null;    // {beta, gamma} del sensor, para ?debug=1
let gravSensor    = null;    // última lectura del sensor: "arriba" en ejes de la cámara, o null
let centroRecorte = null;    // dónde centrar el cuadrado que ve el modelo (null = centro del video)
let busqueda      = 0;       // detecciones seguidas sin pies (para recorrer el video buscándolos)
const tracker = new FeetTracker();                  // dos pies, un zapato por pie
const tilts = tracker.pies.map(() => new FootTilt());
if (DEBUG) window.__ar = { tracker, tilts };   // para inspeccionar desde la consola o pruebas automáticas

// Con WebGPU la inferencia no bloquea el hilo principal: se analiza cada frame nuevo de la cámara
// (antes había 80 ms fijos de pausa, que sumaban retraso entre el pie y el zapato). Con WASM la
// inferencia sí bloquea el hilo y sin pausa el video se congelaría.
const WASM_PAUSE_MS = 80;

// ---- Bootstrap ----
async function init() {
  videoEl  = document.getElementById('video');
  canvasEl = document.getElementById('canvas');

  setLoadingMsg('Iniciando cámara…');
  await startCamera();

  setLoadingMsg('Cargando zapato 3D…');
  initRenderer(canvasEl, videoEl, THREE, GLTFLoader);
  await initPose();
  await loadShoeGLB(GLB_PATH, THREE, GLTFLoader);
  buildOccluder(THREE);
  setupSensors();

  // UI events
  document.getElementById('btn-switch-foot').addEventListener('click', toggleFoot);
  document.getElementById('slider-opacity').addEventListener('input', e => {
    setShoeOpacity(parseFloat(e.target.value));
  });
  document.getElementById('btn-recalibrate').addEventListener('click', onRecalibrate);

  // Sin calibración: el modelo detecta el pie directamente
  document.getElementById('loading-screen').style.display = 'none';
  showStep(2);
  isRunning = true;
  requestAnimationFrame(renderLoop);
  detectionLoop();
}

function onRecalibrate() {
  firstDetected = false;
  tracker.setManualSide(null);   // el lado vuelve a ser automático
  tracker.reset();
  for (const ft of tilts) ft.reset();
  grav.reset();
  centroRecorte = null;
  updateShoeTransforms([]);
  updateFootButton();
  showStep(2);
}

function showStep(n) {
  const s2 = document.getElementById('step-2');
  if (s2) s2.style.display = n === 2 ? 'flex' : 'none';
  const ui = document.getElementById('ui');
  if (ui) ui.style.display = 'flex';
}

// ---- Loop de render — frecuencia de pantalla ----
// El zapato se mueve acá, en cada frame de pantalla, interpolado hacia la última pose del seguidor;
// antes se movía solo al llegar cada detección (escalones de 10–20 Hz).
function renderLoop() {
  if (!isRunning) return;
  if (videoEl && videoEl.paused) videoEl.play().catch(() => {});
  try {
    const t = performance.now() / 1000;
    setGravityUp(grav.display(t));
    const lms = tracker.display(t);
    if (GIRO) lms.forEach((lm, i) => {
      if (!lm) return;
      lm.tilt = tilts[i].display(t);
      if (DEBUG) lm.pnp = tilts[i].debug?.pts;
    });
    updateShoeTransforms(lms);
    renderFrame();
  } catch (e) { console.warn('[app] render:', e); }
  requestAnimationFrame(renderLoop);
}

// ---- Loop de detección ----
async function detectionLoop() {
  while (isRunning) {
    const now = performance.now();
    const gDet = gravSensor;   // la gravedad del instante en que se toma este frame
    const seg = await detectPose(videoEl, centroRecorte);
    if (seg) detMs += 0.1 * (seg.latencyMs - detMs);
    const W = videoEl.videoWidth || 1, H = videoEl.videoHeight || 1, t = now / 1000;
    tracker.update(seg ? footCandidates(seg) : [], W, H, t);
    grav.update(gDet, t);
    if (seg) updateMask(seg);
    moverRecorte(W, H);
    // la inclinación solo con detecciones que el seguidor aceptó (si no, puede ser el otro pie)
    if (GIRO) tracker.pies.forEach((p, i) =>
      tilts[i].update(p.tOk === t ? p.lastLms : null, W, H, camaraVideo(W, H), getGravityUp(), t));

    if (tracker.tracking) {
      if (!firstDetected) {
        firstDetected = true;
        document.getElementById('step-2').style.display = 'none';
      }
      updateFootButton();
      const pies = tracker.pies.filter(p => p.tracking);
      let msg = pies.length === 2 ? 'Dos pies ✓' : `Pie ${pies[0].side === 'right' ? 'derecho' : 'izquierdo'} ✓`;
      msg += `  (${getTrackerMode()}, ${getActiveEP()})`;
      msg += tilt ? ' · 3D' : ' · 2D';
      if (DEBUG) {
        msg += ` · ${detMs.toFixed(0)} ms · ${(1 / tracker.principal.period).toFixed(0)} Hz`;
        msg += tilt ? ` · β${tilt.beta.toFixed(0)}° γ${tilt.gamma.toFixed(0)}°` : ' · sin sensor';
        if (seg) msg += ` · recorte y${(seg.crop.sy / seg.crop.h * 100).toFixed(0)}%`;
        const i = tracker.pies.indexOf(tracker.principal);
        const g = tilts[i].debug, e = tilts[i].est, deg = r => (r * 180 / Math.PI).toFixed(0);
        if (GIRO && g && e) {
          msg += ` · cab ${deg(e.pitch)}° ala ${deg(e.roll)}° (crudo ${deg(g.pitch)}/${deg(g.roll)},`;
          msg += ` base ${deg(g.base[0])}/${deg(g.base[1])}, err ${(g.err * 100).toFixed(0)}%)`;
        }
      }
      setStatus(msg);
    } else {
      setStatus('Apuntá la cámara a tu pie ↓');
    }
    await nextFrame();
  }
}

// Esperar un frame NUEVO de la cámara (no analizar dos veces el mismo); con tope por si el
// navegador no avisa (video oculto, pestaña en segundo plano)
function nextFrame() {
  if (getActiveEP() === 'wasm') return sleep(WASM_PAUSE_MS);
  if (!videoEl.requestVideoFrameCallback) return sleep(16);
  return Promise.race([new Promise(r => videoEl.requestVideoFrameCallback(() => r())), sleep(50)]);
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

// ---- Recorte que sigue a los pies ----
// El modelo mira un cuadrado del video del lado corto. Con el teléfono vertical deja afuera la parte
// de arriba y la de abajo, justo donde quedan los pies grabando sentado (y a veces el segundo pie).
// El cuadrado se centra en los pies seguidos, con paso suave; sin pies, recorre el video buscándolos.
const RECORTE_PASO = 0.35;      // fracción del camino al objetivo por detección
const RECORTE_QUIETO = 0.04;    // diferencia (fracción del video) por debajo de la cual no se mueve
const BUSCAR = [0.5, 0.25, 0.5, 0.75];   // centros verticales a recorrer sin pies (4 detecciones c/u)

function moverRecorte(W, H) {
  const pies = tracker.pies.filter(p => p.tracking);
  if (!pies.length) {
    busqueda++;
    // recién perdido: quedarse donde estaba un momento; después, recorrer
    if (busqueda > 8) centroRecorte = { x: 0.5, y: BUSCAR[Math.floor(busqueda / 4) % BUSCAR.length] };
    return;
  }
  busqueda = 0;
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (const { est: e } of pies) {
    const ux = Math.abs(Math.cos(e.a)) * e.len / 2, uy = Math.abs(Math.sin(e.a)) * e.len / 2;
    x0 = Math.min(x0, e.cx - ux); x1 = Math.max(x1, e.cx + ux);
    y0 = Math.min(y0, e.cy - uy); y1 = Math.max(y1, e.cy + uy);
  }
  const obj = { x: (x0 + x1) / 2 / W, y: (y0 + y1) / 2 / H };
  const c = centroRecorte || { x: 0.5, y: 0.5 };
  if (Math.abs(obj.x - c.x) < RECORTE_QUIETO && Math.abs(obj.y - c.y) < RECORTE_QUIETO) return;
  centroRecorte = { x: c.x + (obj.x - c.x) * RECORTE_PASO, y: c.y + (obj.y - c.y) * RECORTE_PASO };
}

// ---- Gravedad sincronizada con la detección ----
// Antes el piso se armaba con la gravedad del instante del dibujo y el pie con una detección de 1–3
// frames atrás (más el filtro): al inclinar el teléfono el piso giraba antes que el pie y el zapato
// se "mareaba". Ahora se usa la lectura del instante en que se tomó cada frame, filtrada e
// interpolada igual que la pose del seguidor (OneEuro como el ángulo de tracker.js).
class GravedadSync {
  constructor() { this.reset(); }
  reset() { this.f = null; this.est = null; this.disp = null; this.tDisp = 0; this.period = 0.1; this.tLast = null; }
  update(g, t) {
    if (this.tLast !== null) this.period += 0.2 * ((t - this.tLast) - this.period);
    this.tLast = t;
    if (!g) { this.f = null; this.est = null; this.disp = null; return; }
    if (!this.f) this.f = [0, 1, 2].map(() => new OneEuroFilter(30, 1.0, 0.3));
    const v = [g.x, g.y, g.z].map((x, i) => this.f[i].filter(x, t)), n = Math.hypot(...v) || 1;
    this.est = v.map(x => x / n);
  }
  display(t) {
    if (!this.est) return null;
    if (!this.disp) { this.disp = this.est.slice(); this.tDisp = t; }
    const k = 1 - Math.exp(-Math.max(t - this.tDisp, 0) / Math.min(0.15, Math.max(0.02, this.period)));
    this.tDisp = t;
    for (let i = 0; i < 3; i++) this.disp[i] += (this.est[i] - this.disp[i]) * k;
    const n = Math.hypot(...this.disp) || 1;
    return { x: this.disp[0] / n, y: this.disp[1] / n, z: this.disp[2] / n };
  }
}
const grav = new GravedadSync();

// ---- Sensor de orientación (modo 3D) ----
// La gravedad da la inclinación del piso respecto de la cámara. Android la entrega sin pedir
// permiso; iOS exige pedirla desde un toque del usuario. Para que el 3D no dependa de encontrar un
// botón, el permiso se pide con el PRIMER toque en cualquier parte de la pantalla (la tarjeta de
// inicio lo avisa) y el botón "Activar 3D" queda como respaldo. Sin sensor, vista cenital 2D.
// ?beta=&gamma= simulan la inclinación (pruebas).
function setupSensors() {
  if (PARAMS.has('beta')) {
    applyTilt(Number(PARAMS.get('beta')) || 0, Number(PARAMS.get('gamma')) || 0);
    return;
  }
  const DOE = window.DeviceOrientationEvent;
  if (!DOE) return;
  if (typeof DOE.requestPermission !== 'function') {
    window.addEventListener('deviceorientation', onOrientation);
    return;
  }
  const btn = document.getElementById('btn-3d');
  const hint = document.getElementById('hint-3d');
  btn.style.display = '';
  if (hint) hint.style.display = '';
  let pidiendo = false, listo = false;
  const pedir = async () => {
    if (pidiendo || listo) return;
    pidiendo = true;
    try {
      if (await DOE.requestPermission() === 'granted') {
        listo = true;
        window.addEventListener('deviceorientation', onOrientation);
        btn.style.display = 'none';
        if (hint) hint.style.display = 'none';
        document.removeEventListener('click', pedir, true);
      } else {
        listo = true;                       // iOS recuerda el rechazo: no volver a preguntar
        btn.textContent = '3D sin permiso';
        if (hint) hint.textContent = 'Sin permiso de movimiento: el zapato se ve desde arriba.';
      }
    } catch (e) {
      btn.textContent = 'Activar 3D';      // p. ej. el toque no contó como gesto: reintentar
    }
    pidiendo = false;
  };
  document.addEventListener('click', pedir, true);
}

function onOrientation(e) {
  if (e.beta == null || e.gamma == null) return;
  applyTilt(e.beta, e.gamma);
}

// beta/gamma (W3C DeviceOrientation, ángulos Z-X'-Y'') → "arriba" en ejes de la cámara trasera:
// x a la derecha de la imagen, y hacia arriba de la imagen, z hacia el usuario. Teléfono acostado
// con la pantalla arriba (β=γ=0) = cámara mirando recto abajo = (0,0,1). Solo en vertical: girado,
// los ejes de la imagen ya no son los del teléfono y se vuelve a la vista cenital.
function applyTilt(betaDeg, gammaDeg) {
  const ang = screen.orientation?.angle ?? window.orientation ?? 0;
  if (((ang % 360) + 360) % 360 !== 0) { tilt = null; gravSensor = null; return; }
  const b = betaDeg * Math.PI / 180, g = gammaDeg * Math.PI / 180;
  tilt = { beta: betaDeg, gamma: gammaDeg };
  // la toma la detección (GravedadSync), no el dibujo directamente
  gravSensor = { x: -Math.sin(g) * Math.cos(b), y: Math.sin(b), z: Math.cos(g) * Math.cos(b) };
}

// ---- Cámara ----
async function startCamera() {
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
      audio: false,
    });
    videoEl.srcObject = stream;
    await new Promise(res => videoEl.addEventListener('loadedmetadata', res, { once: true }));
    await videoEl.play();
  } catch (err) {
    const msg = err.name === 'NotAllowedError'
      ? 'Permiso de cámara denegado'
      : 'Error de cámara: ' + err.message;
    setLoadingMsg(msg);
    throw err;
  }
}

// ---- UI helpers ----
// El botón cambia a mano el lado del pie principal (y pone el contrario al otro pie); deja de ser
// automático hasta "Reiniciar"
function toggleFoot() {
  tracker.setManualSide(tracker.principal.side === 'right' ? 'left' : 'right');
  updateFootButton();
}

function updateFootButton() {
  document.getElementById('btn-switch-foot').textContent =
    tracker.principal.side === 'right' ? 'Pie izquierdo' : 'Pie derecho';
}

function setStatus(msg) {
  if (STATUS_EL) STATUS_EL.textContent = msg;
}

function setLoadingMsg(msg) {
  const el = document.getElementById('loading-msg');
  if (el) el.textContent = msg;
}

// ---- Arrancar ----
window.addEventListener('DOMContentLoaded', () => {
  init().catch(err => {
    console.error('[app] Error fatal:', err);
    const loadingScreen = document.getElementById('loading-screen');
    if (loadingScreen) {
      loadingScreen.innerHTML = `
        <div style="padding:24px;text-align:center;color:#fff;max-width:320px">
          <p style="font-size:16px;margin-bottom:12px">Error al iniciar</p>
          <p id="err-detail" style="font-size:13px;opacity:0.7;word-break:break-all"></p>
          <button onclick="location.reload()" style="margin-top:20px;padding:10px 24px;border-radius:20px;border:none;background:#fff;color:#000;font-size:15px;font-weight:600">Reintentar</button>
        </div>`;
      const detail = document.getElementById('err-detail');
      if (detail) detail.textContent = err.message; // textContent evita inyección de HTML
    }
  });
});
