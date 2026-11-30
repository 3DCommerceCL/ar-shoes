// pose3d.js — inclinación propia del pie (fases D1–D3 del roadmap): talón levantado, pie de costado.
//
// El seguidor 2D (tracker.js) ya da, estable, dónde está el pie en la imagen: centro, giro y largo.
// Lo que no puede dar es cuánto se inclina el pie respecto del piso. Acá se resuelve la pose 3D del
// pie del rig (pnp.js) contra los 6 keypoints crudos del lado seguido, partiendo del pie apoyado según
// la gravedad del teléfono. De esa pose se queda solo la inclinación (cabeceo y alabeo respecto del
// piso) y el renderer la aplica sobre la pose del seguidor: el giro 3D no suma temblor al centro, al
// giro en pantalla ni al tamaño.
//
// Medido (training: banco sintético del rig y los 15 videos reales):
//   · La información de inclinación en 6 puntos es débil. La gravedad como restricción fuerte deja el
//     pie siempre plano (un talón levantado 30° salía a 1°), así que acá solo desempata la ambigüedad
//     de signo de un objeto casi plano (LAM_G chico: sesgo < 2° en sintético).
//   · Por frame, con 8 px de ruido la inclinación varía ±4–5°; con 25 px (los keypoints de hoy),
//     ±14°. En los videos reales el cambio entre detecciones seguidas tiene mediana 5.7° y p90 29°
//     (saltos de signo). Por eso: mediana de las últimas detecciones (mata los saltos), OneEuro lento,
//     una línea de base por lado que absorbe un sesgo fijo (rig, FOV, sensor) y una zona muerta. Con
//     el pie apoyado queda en 0; una inclinación sostenida aparece en ~0.5–1 s, achicada en la zona
//     muerta. Cuando los keypoints mejoren (etiquetas de Jarvis) se achican la zona muerta y la mediana.
import { FOOT_KP_3D, project, rotvec, matmul, matvec, centroid } from './pnp.js';
import { OneEuroFilter } from './filter.js';

const LAM_G = 0.001;                // peso de "planta paralela al piso": solo desempata (ver arriba)
const SIGMA_G = 20 * Math.PI / 180; // ángulo al que ese peso baja a la mitad
const CAUCHY_KP = 0.12;             // residuo (en largos de pie) al que un keypoint pesa la mitad
const ERR_MAX = 0.25;               // error de reproyección (largos de pie) desde el que no se cree
const MEDIANA_N = 7;                // detecciones en la mediana (≈ 0.5 s a 15 Hz)
const F_INCL = [0.6, 0.5];          // OneEuro [minCutoff Hz, beta] de cabeceo y alabeo
const BASE_TAU = 8;                 // s: la línea de base sigue lento a la inclinación filtrada…
const BASE_CERCA = 12 * Math.PI / 180;   // …solo si está cerca (pie casi apoyado)
const BASE_MAX = 15 * Math.PI / 180;
const ZONA_MUERTA = 7 * Math.PI / 180;
const MAX_INCL = 30 * Math.PI / 180;   // tope: más que esto con el pie en el piso es casi siempre ruido
const SIN_DATOS_S = 0.5;            // sin medición válida por esto: la inclinación vuelve a 0

// Eje del pie en el rig (talón → punta del dedo, sobre el piso del rig) y su largo
const H0 = FOOT_KP_3D[0], T0 = FOOT_KP_3D[5];
const LARGO_RIG = Math.hypot(T0[0] - H0[0], T0[2] - H0[2]);
const D_RIG = [(T0[0] - H0[0]) / LARGO_RIG, 0, (T0[2] - H0[2]) / LARGO_RIG];

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const scale = (a, s) => [a[0] * s, a[1] * s, a[2] * s];
const unit = a => scale(a, 1 / Math.hypot(a[0], a[1], a[2]));
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));

// Rayo de cámara (convención three.js: mira a −Z, Y arriba) por un píxel del video
const rayo = (cam, u, v) => [(u - cam.cx) / cam.f, -(v - cam.cy) / cam.f, -1];

// Pose del rig apoyado: talón y punta del ajuste de forma sobre un plano perpendicular a la gravedad,
// a la distancia en que el pie mide lo que mide el rig. Punto de partida del ajuste.
export function apoyada(lms, W, H, cam, up, mirror) {
  const rh = rayo(cam, lms.heel.x * W, lms.heel.y * H), rt = rayo(cam, lms.toe.x * W, lms.toe.y * H);
  const dh = dot(up, rh), dt = dot(up, rt);
  if (dh > -0.05 * Math.hypot(...rh) || dt > -0.05 * Math.hypot(...rt)) return null;   // piso no visible
  let P = scale(rh, -1 / dh), Q = scale(rt, -1 / dt);
  const d = sub(Q, P), n = Math.hypot(...d);
  if (n < 1e-9) return null;
  const s = LARGO_RIG / n;
  P = scale(P, s);
  // R lleva la base del rig (eje del pie, arriba, costado) a la de la cámara
  const dr = [D_RIG[0] * mirror, 0, D_RIG[2]], br = [dr, [0, 1, 0], cross(dr, [0, 1, 0])];
  const dc = unit(d), bc = [dc, up, cross(dc, up)];
  const R = new Array(9);
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) {
    R[i * 3 + j] = bc[0][i] * br[0][j] + bc[1][i] * br[1][j] + bc[2][i] * br[2][j];
  }
  const h = matvec(R, [H0[0] * mirror, H0[1], H0[2]]);
  return { R, t: sub(P, h), mirror };
}

// Rotación alrededor del centro del pie (no del origen de la cámara) + traslación
function perturbada(pose0, p, c) {
  const Rw = rotvec([p[0], p[1], p[2]]);
  const rd = matvec(Rw, sub(pose0.t, c));
  return { R: matmul(Rw, pose0.R), t: [rd[0] + c[0] + p[3], rd[1] + c[1] + p[4], rd[2] + c[2] + p[5]], mirror: pose0.mirror };
}

// Resolver de 6 constantes (6 parámetros, ≤15 residuos: Jacobiano numérico, barato).
// Normal (eliminación con pivote) para 6×6.
function resolver6(A, b) {
  const M = A.map((row, i) => [...row, b[i]]);
  for (let c = 0; c < 6; c++) {
    let p = c;
    for (let r = c + 1; r < 6; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    [M[c], M[p]] = [M[p], M[c]];
    if (Math.abs(M[c][c]) < 1e-18) return null;
    for (let r = c + 1; r < 6; r++) {
      const f = M[r][c] / M[c][c];
      for (let k = c; k <= 6; k++) M[r][k] -= f * M[c][k];
    }
  }
  const x = new Array(6).fill(0);
  for (let r = 5; r >= 0; r--) {
    let s = M[r][6];
    for (let k = r + 1; k < 6; k++) s -= M[r][k] * x[k];
    x[r] = s / M[r][r];
  }
  return x;
}

// Ajuste por Levenberg-Marquardt con reponderación: keypoints con Cauchy (en píxeles) y la gravedad
// con un peso que baja con el ángulo entre la planta y el piso.
export function ajustarPie(pose0, obj, cam, up, largoPx, lamG = LAM_G) {
  const c = matvec(pose0.R, centroid(FOOT_KP_3D).map((x, i) => (i === 0 ? x * pose0.mirror : x)));
  const anc = [c[0] + pose0.t[0], c[1] + pose0.t[1], c[2] + pose0.t[2]];
  const prof = Math.max(-anc[2], 1e-3);
  let w = obj.map(o => o.w), wg = lamG;
  const res = (p) => {
    const pose = perturbada(pose0, p, anc), r = [];
    obj.forEach((o, k) => {
      const [u, v] = project(pose, FOOT_KP_3D[o.i], cam), s = Math.sqrt(w[k]) / cam.f;
      r.push((u - o.u) * s, (v - o.v) * s);
    });
    const sg = Math.sqrt(wg);
    r.push((pose.R[1] - up[0]) * sg, (pose.R[4] - up[1]) * sg, (pose.R[7] - up[2]) * sg);
    const sd = 1e-2, st = 1e-2 / prof;   // amortiguación mínima (condicionamiento)
    r.push(p[0] * sd, p[1] * sd, p[2] * sd, p[3] * st, p[4] * st, p[5] * st);
    return r;
  };
  const costo = r => r.reduce((a, x) => a + x * x, 0);
  let p = [0, 0, 0, 0, 0, 0];
  for (let ronda = 0; ronda < 3; ronda++) {
    let r = res(p), cc = costo(r), mu = 1e-3;
    for (let it = 0; it < 15; it++) {
      const J = [];
      for (let j = 0; j < 6; j++) {
        const h = j < 3 ? 1e-5 : 1e-5 * prof, q = p.slice();
        q[j] += h;
        const rq = res(q);
        J.push(rq.map((x, k) => (x - r[k]) / h));
      }
      const A = J.map(a => J.map(b => a.reduce((s, x, k) => s + x * b[k], 0)));
      const g = J.map(a => -a.reduce((s, x, k) => s + x * r[k], 0));
      let mejoro = false;
      for (let intento = 0; intento < 8; intento++) {
        const dp = resolver6(A.map((row, a) => row.map((x, b) => (a === b ? x * (1 + mu) + 1e-12 : x))), g);
        if (!dp) { mu *= 10; continue; }
        const q = p.map((x, k) => x + dp[k]), rq = res(q), cq = costo(rq);
        if (cq < cc) {
          mejoro = cc - cq > 1e-12 * Math.max(cc, 1e-12);
          p = q; r = rq; cc = cq; mu = Math.max(mu * 0.3, 1e-9);
          break;
        }
        mu *= 10;
      }
      if (!mejoro) break;
    }
    // reponderar: keypoints que no encajan y gravedad si la planta se aleja mucho del piso
    const pose = perturbada(pose0, p, anc);
    w = obj.map(o => {
      const [u, v] = project(pose, FOOT_KP_3D[o.i], cam);
      return o.w / (1 + (Math.hypot(u - o.u, v - o.v) / (CAUCHY_KP * largoPx)) ** 2);
    });
    const ang = Math.acos(clamp(pose.R[1] * up[0] + pose.R[4] * up[1] + pose.R[7] * up[2], -1, 1));
    wg = lamG / (1 + (ang / SIGMA_G) ** 2);
  }
  const pose = perturbada(pose0, p, anc);
  let e = 0, sw = 0;
  obj.forEach(o => {
    const [u, v] = project(pose, FOOT_KP_3D[o.i], cam);
    e += o.w * ((u - o.u) ** 2 + (v - o.v) ** 2); sw += o.w;
  });
  return { ...pose, err: Math.sqrt(e / Math.max(sw, 1e-9)) / largoPx };
}

// Inclinación de una pose respecto del piso: cabeceo (+ = punta arriba) y alabeo (giro sobre el
// largo del pie), los dos en rad. Mismas definiciones que usa el renderer para aplicarla.
export function inclinacion(pose, up) {
  const f = matvec(pose.R, [D_RIG[0] * pose.mirror, 0, D_RIG[2]]);
  const u = [pose.R[1], pose.R[4], pose.R[7]];
  const l = cross(f, u);
  return { pitch: Math.asin(clamp(dot(f, up), -1, 1)), roll: Math.asin(clamp(dot(l, up), -1, 1)) };
}

const zonaMuerta = a => Math.sign(a) * Math.max(Math.abs(a) - ZONA_MUERTA, 0);
const mediana = a => { const s = a.slice().sort((x, y) => x - y), n = s.length; return n % 2 ? s[n >> 1] : (s[n / 2 - 1] + s[n / 2]) / 2; };

export class FootTilt {
  constructor() { this.base = { left: [0, 0], right: [0, 0] }; this.reset(); }

  // La línea de base (sesgo fijo por lado) sobrevive a reset: no depende del pie seguido sino del
  // armado (rig, FOV, sensor)
  reset() {
    this.f = null; this.est = null; this.disp = null; this.tDisp = 0; this.tOk = -Infinity;
    this.side = null; this.debug = null; this.period = 0.1; this.tLast = null; this.ult = [];
  }

  // Una detección: lms = landmarks del pie seguido (tracker.lastLms) si el seguidor la aceptó, si no
  // null. cam = {f, cx, cy} en píxeles del video; up = gravedad ("arriba") en ejes de la cámara o null.
  update(lms, W, H, cam, up, t) {
    const dt = this.tLast === null ? 0 : t - this.tLast;
    if (this.tLast !== null) this.period += 0.2 * (dt - this.period);
    this.tLast = t;
    if (!lms || !lms.raw || lms.source !== 'kp' || !up) {
      if (t - this.tOk > SIN_DATOS_S && this.est) { this.est = { pitch: 0, roll: 0 }; this.f = null; this.ult = []; }
      return;
    }
    const mirror = lms.side === 'left' ? -1 : 1;
    if (lms.side !== this.side || t - this.tOk > SIN_DATOS_S) { this.f = null; this.ult = []; this.side = lms.side; }
    const largoPx = Math.hypot((lms.toe.x - lms.heel.x) * W, (lms.toe.y - lms.heel.y) * H);
    const pose0 = apoyada(lms, W, H, cam, up, mirror);
    if (!pose0 || largoPx < 20) return;
    const obj = lms.raw.map(([x, y, c], i) => ({
      i, u: x * W, v: y * H, w: Math.max(c, 0.05) * (lms.dropped?.includes(i) ? 0.25 : 1),
    }));
    const sol = ajustarPie(pose0, obj, cam, up, largoPx);
    const { pitch, roll } = inclinacion(sol, up);
    const creible = Number.isFinite(pitch) && Number.isFinite(roll) && sol.err < ERR_MAX;
    const base = this.base[lms.side];
    this.debug = {
      pitch, roll, err: sol.err, creible, base: base.slice(),
      pts: FOOT_KP_3D.map(X => { const [u, v] = project(sol, X, cam); return [u / W, v / H]; }),
    };
    if (!creible) return;
    this.ult.push([pitch, roll]);
    if (this.ult.length > MEDIANA_N) this.ult.shift();
    const m = [mediana(this.ult.map(x => x[0])), mediana(this.ult.map(x => x[1]))];
    if (!this.f) this.f = [new OneEuroFilter(30, ...F_INCL), new OneEuroFilter(30, ...F_INCL)];
    const fil = [this.f[0].filter(m[0], t), this.f[1].filter(m[1], t)];
    // línea de base: solo aprende con el pie casi apoyado, lento, y con tope
    if (Math.abs(fil[0] - base[0]) < BASE_CERCA && Math.abs(fil[1] - base[1]) < BASE_CERCA) {
      const k = 1 - Math.exp(-Math.min(dt, 0.5) / BASE_TAU);
      for (const i of [0, 1]) base[i] = clamp(base[i] + (fil[i] - base[i]) * k, -BASE_MAX, BASE_MAX);
    }
    this.est = {
      pitch: clamp(zonaMuerta(fil[0] - base[0]), -MAX_INCL, MAX_INCL),
      roll: clamp(zonaMuerta(fil[1] - base[1]), -MAX_INCL, MAX_INCL),
    };
    this.tOk = t;
  }

  // Inclinación a dibujar en t (s), interpolada a la frecuencia de pantalla como el seguidor
  display(t) {
    if (!this.est) return null;
    if (!this.disp) { this.disp = { ...this.est }; this.tDisp = t; return this.disp; }
    const k = 1 - Math.exp(-Math.max(t - this.tDisp, 0) / clamp(this.period, 0.02, 0.15));
    this.tDisp = t;
    this.disp.pitch += (this.est.pitch - this.disp.pitch) * k;
    this.disp.roll += (this.est.roll - this.disp.roll) * k;
    return this.disp;
  }
}
