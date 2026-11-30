// app.js — orquestador principal del loop AR
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { initPose, detectPose, footCandidates, getTrackerMode, getActiveEP } from './pose.js';
import { FootTracker } from './tracker.js';
import { FootTilt } from './pose3d.js';
import {
  initRenderer, loadShoeGLB, buildOccluder, setGravityUp, getGravityUp, camaraVideo,
  updateShoeTransform, updateMask, renderFrame, setShoeOpacity,
} from './renderer.js';

const GLB_PATH  = './models/shoe_web.glb';
const STATUS_EL = document.getElementById('status');
const PARAMS    = new URLSearchParams(location.search);
const DEBUG     = PARAMS.get('debug') === '1';
// Inclinación propia del pie (talón levantado, de costado) con PnP; ?giro=0 la apaga (zapato
// siempre apoyado en el piso, como antes) para comparar
const GIRO      = PARAMS.get('giro') !== '0';

let videoEl, canvasEl;
let isRunning     = false;
let firstDetected = false;
let detMs         = 0;       // latencia media de inferencia (para ?debug=1)
let tilt          = null;    // {beta, gamma} del sensor, para ?debug=1
const tracker = new FootTracker();
const footTilt = new FootTilt();
if (DEBUG) window.__ar = { tracker, footTilt };   // para inspeccionar desde la consola o pruebas automáticas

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
  footTilt.reset();
  updateShoeTransform(null);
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
    const lm = tracker.display(t);
    if (lm && GIRO) {
      lm.tilt = footTilt.display(t);
      if (DEBUG) lm.pnp = footTilt.debug?.pts;
    }
    updateShoeTransform(lm);
    renderFrame();
  } catch (e) { console.warn('[app] render:', e); }
  requestAnimationFrame(renderLoop);
}

// ---- Loop de detección ----
async function detectionLoop() {
  while (isRunning) {
    const now = performance.now();
    const seg = await detectPose(videoEl);
    if (seg) detMs += 0.1 * (seg.latencyMs - detMs);
    const W = videoEl.videoWidth || 1, H = videoEl.videoHeight || 1, t = now / 1000;
    tracker.update(seg ? footCandidates(seg) : [], W, H, t);
    if (seg) updateMask(seg);
    // la inclinación solo con detecciones que el seguidor aceptó (si no, puede ser el otro pie)
    if (GIRO) footTilt.update(tracker.tOk === t ? tracker.lastLms : null, W, H, camaraVideo(W, H), getGravityUp(), t);

    if (tracker.tracking) {
      if (!firstDetected) {
        firstDetected = true;
        document.getElementById('step-2').style.display = 'none';
      }
      updateFootButton();
      let msg = `Pie ${tracker.side === 'right' ? 'derecho' : 'izquierdo'} ✓  (${getTrackerMode()}, ${getActiveEP()})`;
      msg += tilt ? ' · 3D' : ' · 2D';
      if (DEBUG) {
        msg += ` · ${detMs.toFixed(0)} ms · ${(1 / tracker.period).toFixed(0)} Hz`;
        msg += tilt ? ` · β${tilt.beta.toFixed(0)}° γ${tilt.gamma.toFixed(0)}°` : ' · sin sensor';
        const g = footTilt.debug, e = footTilt.est, deg = r => (r * 180 / Math.PI).toFixed(0);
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
  if (((ang % 360) + 360) % 360 !== 0) { tilt = null; setGravityUp(null); return; }
  const b = betaDeg * Math.PI / 180, g = gammaDeg * Math.PI / 180;
  tilt = { beta: betaDeg, gamma: gammaDeg };
  setGravityUp({ x: -Math.sin(g) * Math.cos(b), y: Math.sin(b), z: Math.cos(g) * Math.cos(b) });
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
// El botón fija el OTRO pie a mano (el lado deja de ser automático hasta "Reiniciar")
function toggleFoot() {
  tracker.setManualSide(tracker.side === 'right' ? 'left' : 'right');
  updateFootButton();
}

function updateFootButton() {
  document.getElementById('btn-switch-foot').textContent =
    tracker.side === 'right' ? 'Pie izquierdo' : 'Pie derecho';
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
