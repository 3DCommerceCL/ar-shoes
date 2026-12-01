// pose.js — detección de pie con NUESTRO modelo (FootNet ONNX), reemplaza a MediaPipe.
//
// El modelo devuelve dos cosas por frame:
//   · seg: máscara 4 clases {fondo, pierna, pie, zapato}  ← entrenada con video real (SAM2)
//   · heatmaps: 12 keypoints (6 por pie: heel, toe, ankle_in, ankle_out, ball, toe_tip)
//
// ESTRATEGIA DE DOS VÍAS (a propósito): los keypoints hoy sólo se entrenan con renders
// sintéticos, así que pueden no transferir a fotos reales. La máscara sí tiene datos reales.
// Por eso: si los keypoints vienen con confianza suficiente se usan (dan orientación anatómica
// real, sin la ambigüedad de 180° del PCA); si no, se derivan los landmarks de la máscara del
// zapato con centroide+PCA. Así el visor funciona igual mientras la cabeza de keypoints madura.
import { initInference, runInference, getActiveEP, getMeta } from './inference.js';

const MODEL_URL = './models/foot_net_v2.onnx';   // fp32: en WASM es ~6x más rápido que int8 (medido)
const KP_MIN_CONF = 0.35;      // confianza mínima del heatmap para fiarse del keypoint
const MIN_SHOE_PX = 120;       // píxeles mínimos de zapato/pie para dar el frame por válido
const INPUT = 256;

// Forma media del pie en tomas POV: pie DERECHO, eje y hacia arriba, talón→punta del dedo = 1.
// Sale por Procrustes de los keypoints etiquetados a mano (training/data, sin los clips de
// reserva). Orden: heel, toe, ankle_in, ankle_out, ball, toe_tip.
const FOOT_SHAPE = [[-0.014, -0.438], [0.023, 0.297], [-0.177, -0.342],
                    [0.177, -0.378], [-0.048, 0.300], [0.039, 0.561]];
const FIT_DROP = 0.25;  // residuo (en largos talón→punta) desde el cual un keypoint se descarta
const FIT_MAX  = 0.35;  // peor que esto tras descartar: no hay un pie creíble, se usa la máscara
const CAUCHY_C = 0.12;  // residuo al que un keypoint pasa a pesar la mitad en el ajuste suave
const SAME_FOOT = 0.35; // dos bloques a menos de esto (largos de pie) y <45° son el mismo pie

let ready = false;
let lastMode = 'none';

export function getTrackerMode() { return lastMode; }
export { getActiveEP };

export async function initPose() {
  const url = new URLSearchParams(location.search).get('model') || MODEL_URL;
  const ep = await initInference(url, url.replace(/\.onnx$/, '.meta.json'));
  ready = true;
  console.log('[pose] FootNet listo:', url, '| EP:', ep);
}

// Devuelve el resultado crudo del modelo (o null). centro: dónde centrar el recorte cuadrado que ve
// el modelo (normalizado; null = centro del frame), ver app.js.
export async function detectPose(videoEl, centro = null) {
  if (!ready || !videoEl.videoWidth) return null;
  let r;
  try {
    r = await runInference(videoEl, centro);
  } catch (e) {
    console.warn('[pose] inferencia falló:', e.message);
    return null;
  }
  // ¿hay pie/zapato suficiente en la máscara?
  let n = 0;
  for (let i = 0; i < r.seg.length; i++) if (r.seg[i] >= 2) n++;
  r.shoePixels = n;
  return n >= MIN_SHOE_PX ? r : null;
}

// Píxeles de zapato+pie del lado pedido, en coordenadas del recorte (0..INPUT)
function maskPixels(seg, side) {
  const pts = [];
  for (let y = 0; y < INPUT; y++) {
    for (let x = 0; x < INPUT; x++) {
      if (seg[y * INPUT + x] >= 2) pts.push([x, y]);
    }
  }
  if (pts.length < MIN_SHOE_PX) return pts;
  // Con dos pies visibles, quedarse con la mitad correspondiente al lado pedido
  const xs = pts.map(p => p[0]);
  const midX = (Math.min(...xs) + Math.max(...xs)) / 2;
  const half = side === 'left' ? pts.filter(p => p[0] < midX) : pts.filter(p => p[0] >= midX);
  return half.length >= MIN_SHOE_PX * 0.4 ? half : pts;
}

// Landmarks desde la MÁSCARA (respaldo): centroide + eje principal por PCA + bbox
function landmarksFromMask(seg, side, crop) {
  const pts = maskPixels(seg, side);
  if (pts.length < MIN_SHOE_PX * 0.4) return null;

  let sx = 0, sy = 0;
  for (const [x, y] of pts) { sx += x; sy += y; }
  const cx = sx / pts.length, cy = sy / pts.length;

  let cxx = 0, cxy = 0, cyy = 0, minX = 1e9, maxX = -1e9, minY = 1e9, maxY = -1e9;
  for (const [x, y] of pts) {
    const dx = x - cx, dy = y - cy;
    cxx += dx * dx; cxy += dx * dy; cyy += dy * dy;
    if (x < minX) minX = x; if (x > maxX) maxX = x;
    if (y < minY) minY = y; if (y > maxY) maxY = y;
  }
  let angle = 0.5 * Math.atan2(2 * cxy, cxx - cyy);

  // DESAMBIGUAR TALÓN/PUNTA con la máscara de PIERNA. El PCA da un eje sin sentido: el zapato
  // podía aparecer dado vuelta 180° entre frames. Pero la pierna sale del TOBILLO, así que el
  // extremo del pie más cercano a la pierna es el talón y el otro la punta. Es información que
  // el modelo ya predice (IoU 0.97) y que la sustracción de fondo nunca tuvo.
  let lx = 0, ly = 0, ln = 0;
  for (let y = 0; y < INPUT; y++) {
    for (let x = 0; x < INPUT; x++) {
      if (seg[y * INPUT + x] === 1) { lx += x; ly += y; ln++; }
    }
  }
  if (ln > 40) {
    const legCx = lx / ln, legCy = ly / ln;
    // si el eje +PCA apunta HACIA la pierna, invertirlo (queremos que apunte a la punta)
    if (Math.cos(angle) * (legCx - cx) + Math.sin(angle) * (legCy - cy) > 0) {
      angle += Math.PI;
    }
  }
  const halfLen = Math.max(maxX - minX, maxY - minY) * 0.45;
  const toFrame = (px, py) => ({
    x: crop ? (crop.sx + (px / INPUT) * crop.s) / crop.w : px / INPUT,
    y: crop ? (crop.sy + (py / INPUT) * crop.s) / crop.h : py / INPUT,
    visibility: 1,
  });
  const fx = crop ? crop.s / crop.w : 1;
  const fy = crop ? crop.s / crop.h : 1;
  return {
    heel:  toFrame(cx - Math.cos(angle) * halfLen, cy - Math.sin(angle) * halfLen),
    toe:   toFrame(cx + Math.cos(angle) * halfLen, cy + Math.sin(angle) * halfLen),
    ankle: toFrame(cx, cy),
    bboxW: ((maxX - minX) / INPUT) * fx,
    bboxH: ((maxY - minY) / INPUT) * fy,
    side, source: 'mask',
  };
}

// Similitud q ≈ a·p + b en el plano (a = escala·rotación como número complejo), ponderada
function fitSimilarity(P, Q, w, idx) {
  let sw = 0, pmx = 0, pmy = 0, qmx = 0, qmy = 0;
  for (const i of idx) {
    sw += w[i]; pmx += w[i] * P[i][0]; pmy += w[i] * P[i][1]; qmx += w[i] * Q[i][0]; qmy += w[i] * Q[i][1];
  }
  pmx /= sw; pmy /= sw; qmx /= sw; qmy /= sw;
  let nr = 0, ni = 0, den = 0;
  for (const i of idx) {
    const px = P[i][0] - pmx, py = P[i][1] - pmy, qx = Q[i][0] - qmx, qy = Q[i][1] - qmy;
    nr += w[i] * (qx * px + qy * py); ni += w[i] * (qy * px - qx * py); den += w[i] * (px * px + py * py);
  }
  const ar = nr / den, ai = ni / den;
  const br = qmx - (ar * pmx - ai * pmy), bi = qmy - (ar * pmy + ai * pmx);
  return { map: ([x, y]) => [ar * x - ai * y + br, ai * x + ar * y + bi], scale: Math.hypot(ar, ai) };
}

const ALL6 = [0, 1, 2, 3, 4, 5];
const residuo = (fit, Q, i) => {
  const [fx, fy] = fit.map(FOOT_SHAPE[i]);
  return Math.hypot(fx - Q[i][0], fy - Q[i][1]) / fit.scale;
};

// Landmarks desde los KEYPOINTS del modelo (preferido: anatómicos, sin ambigüedad de 180°).
// No se usan sueltos: se ajusta la forma media del pie a los 6 a la vez. Primero se descartan los
// que no encajan (un talón suelto giraba, achicaba y corría el zapato él solo; en clips de reserva el
// peor error de ángulo bajó de 46° a 12°). Después, desde ese ajuste, pesos de Cauchy: un punto
// dudoso pierde peso de a poco en vez de entrar y salir de golpe. Mejora poco (ruido por frame en
// los videos reales 5.8% del largo vs 6.2%, training/_temblor_medir.py; misma precisión en reserva).
function landmarksFromKeypoints(byFoot, side, crop) {
  const block = byFoot?.[side];
  if (!block) return null;
  const conf = (block[0][2] + block[5][2] + block[2][2] + block[3][2]) / 4;
  if (conf < KP_MIN_CONF) return null;

  // A píxeles (isótropos) con y hacia arriba; el pie izquierdo se espeja para usar la forma del derecho
  const W = crop ? crop.w : 1, H = crop ? crop.h : 1, sx = side === 'left' ? -1 : 1;
  const Q = block.map(([x, y]) => [sx * x * W, -y * H]);
  const w0 = block.map(k => Math.max(k[2], 0.05));
  const idx = ALL6.slice();
  let fit, worst;
  for (;;) {
    fit = fitSimilarity(FOOT_SHAPE, Q, w0, idx);
    let wi = -1;
    worst = 0;
    for (const i of idx) {
      const r = residuo(fit, Q, i);
      if (r > worst) { worst = r; wi = i; }
    }
    if (worst <= FIT_DROP || idx.length <= 4) break;
    idx.splice(idx.indexOf(wi), 1);
  }
  if (worst > FIT_MAX) return null;

  const w = new Array(6);
  for (let it = 0; it < 8; it++) {
    for (const i of ALL6) w[i] = w0[i] / (1 + (residuo(fit, Q, i) / CAUCHY_C) ** 2);
    fit = fitSimilarity(FOOT_SHAPE, Q, w, ALL6);
  }

  const at = (p) => { const [x, y] = fit.map(p); return { x: sx * x / W, y: -y / H, visibility: 1 }; };
  const [, , ai, ao] = FOOT_SHAPE;
  return {
    heel:  at(FOOT_SHAPE[0]),
    toe:   at(FOOT_SHAPE[5]),
    ankle: at([(ai[0] + ao[0]) / 2, (ai[1] + ao[1]) / 2]),
    side, source: 'kp', conf,
    raw: block, dropped: ALL6.filter(i => residuo(fit, Q, i) > FIT_DROP), fitError: worst,
  };
}

// Pose 2D de unos landmarks en píxeles del frame: centro, ángulo talón→punta y largo
export function poseOf(lm, W, H) {
  const hx = lm.heel.x * W, hy = lm.heel.y * H, tx = lm.toe.x * W, ty = lm.toe.y * H;
  return { cx: (hx + tx) / 2, cy: (hy + ty) / 2, a: Math.atan2(ty - hy, tx - hx), len: Math.hypot(tx - hx, ty - hy) };
}

// Pies candidatos del frame para el seguidor (tracker.js): uno por bloque de keypoints, o uno solo
// con los dos bloques cuando caen sobre el mismo pie (el modelo duda del lado: 28% de las detecciones
// en los videos reales; en clip03, con un solo pie a la vista, todas). Sin keypoints
// creíbles, la máscara da candidatos sin lado (clave 'any').
// Cada candidato: { lms: {left?, right?, any?}, poses: {...}, conf: {left?, right?}, mask? }
export function footCandidates(seg) {
  if (!seg) return [];
  const W = seg.crop ? seg.crop.w : 1, H = seg.crop ? seg.crop.h : 1;
  const feet = [];
  for (const side of ['left', 'right']) {
    const lm = landmarksFromKeypoints(seg.byFoot, side, seg.crop);
    if (lm) feet.push({ lms: { [side]: lm }, poses: { [side]: poseOf(lm, W, H) }, conf: { [side]: lm.conf } });
  }
  if (feet.length === 2) {
    const a = feet[0].poses.left, b = feet[1].poses.right;
    const L = Math.exp((Math.log(a.len) + Math.log(b.len)) / 2);
    const da = Math.abs(Math.atan2(Math.sin(a.a - b.a), Math.cos(a.a - b.a)));
    if (Math.hypot(a.cx - b.cx, a.cy - b.cy) < SAME_FOOT * L && da < Math.PI / 4) {
      feet.splice(0, 2, {
        lms:   { ...feet[0].lms,   ...feet[1].lms },
        poses: { ...feet[0].poses, ...feet[1].poses },
        conf:  { ...feet[0].conf,  ...feet[1].conf },
      });
    }
  }
  lastMode = feet.length ? 'keypoints' : 'none';
  if (!feet.length) {
    for (const side of ['left', 'right']) {
      const mk = landmarksFromMask(seg.seg, side, seg.crop);
      if (!mk) continue;
      const p = poseOf(mk, W, H);
      if (feet.some(f => Math.hypot(f.poses.any.cx - p.cx, f.poses.any.cy - p.cy) < SAME_FOOT * p.len)) continue;
      feet.push({ lms: { any: mk }, poses: { any: p }, conf: {}, mask: true });
    }
    if (feet.length) lastMode = 'mascara';
  }
  return feet;
}

export function extractFootLandmarks(seg, side = 'right') {
  if (!seg) return null;
  const kp = landmarksFromKeypoints(seg.byFoot, side, seg.crop);
  if (kp) { lastMode = 'keypoints'; return kp; }
  const mk = landmarksFromMask(seg.seg, side, seg.crop);
  lastMode = mk ? 'mascara' : 'none';
  return mk;
}

export function detectDominantFoot(seg) {
  if (!seg) return 'right';
  // 1) por confianza de keypoints, si la hay
  if (seg.byFoot) {
    const c = (b) => b.reduce((a, k) => a + k[2], 0) / b.length;
    const l = c(seg.byFoot.left), r = c(seg.byFoot.right);
    if (Math.max(l, r) >= KP_MIN_CONF) return l > r ? 'left' : 'right';
  }
  // 2) por masa de la máscara a cada lado
  let L = 0, R = 0;
  for (let y = 0; y < INPUT; y++) {
    for (let x = 0; x < INPUT; x++) {
      if (seg.seg[y * INPUT + x] >= 2) (x < INPUT / 2 ? L++ : R++);
    }
  }
  return L > R ? 'left' : 'right';
}

// La máscara de pierna/pantalón sirve de OCLUSOR (que el pantalón tape la caña del zapato).
// Se expone para que renderer.js la use cuando se implemente la oclusión (Fase 5).
export function getLegMask(seg) {
  if (!seg) return null;
  const m = new Uint8Array(INPUT * INPUT);
  for (let i = 0; i < m.length; i++) m[i] = seg.seg[i] === 1 ? 1 : 0;
  return { data: m, width: INPUT, height: INPUT, crop: seg.crop };
}
