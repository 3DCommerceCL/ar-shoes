// pnp.js — pose 3D de un pie rígido a partir de puntos 2D (PnP por Levenberg-Marquardt).
// Lo usa la herramienta de etiquetado 3D (training/etiquetar_3d/) y es la base del giro propio del
// pie en el visor (fase D1 del roadmap). Sin dependencias: matrices 3×3 como arreglos de 9 (filas).
//
// Cámara = convención de three.js: en el origen mirando a −Z, X a la derecha, Y arriba.
//   píxel: u = cx + f·X/(−Z),  v = cy − f·Y/(−Z)   (v crece hacia abajo, como en la imagen)
// Modelo: los empties kp_* de training/models/foot_rig.glb, en metros, pie DERECHO, Y arriba y −Z
// hacia la punta. El izquierdo es el espejo en X (pose.mirror = −1).
// Escala: no es un parámetro. En perspectiva, agrandar el pie y alejarlo en la misma proporción da
// la misma imagen, así que el tamaño queda fijo en el del rig (talón→punta del dedo = 24.4 cm) y lo
// que se ajusta es la distancia.

export const KP_NAMES = ['heel', 'toe', 'ankle_in', 'ankle_out', 'ball', 'toe_tip'];
export const FOOT_KP_3D = [
  [-0.00036,  0.00000, -0.03845],   // heel
  [-0.01731,  0.04073, -0.21464],   // toe
  [-0.04372,  0.08343, -0.08764],   // ankle_in
  [ 0.03680,  0.07614, -0.08764],   // ankle_out
  [-0.04391, -0.00080, -0.21464],   // ball
  [-0.04391,  0.02349, -0.27688],   // toe_tip
];

// ---------------------------------------------------------------- álgebra mínima
export function matmul(A, B) {
  const C = new Array(9);
  for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) {
    C[i * 3 + j] = A[i * 3] * B[j] + A[i * 3 + 1] * B[3 + j] + A[i * 3 + 2] * B[6 + j];
  }
  return C;
}
export function matvec(A, x) {
  return [A[0] * x[0] + A[1] * x[1] + A[2] * x[2], A[3] * x[0] + A[4] * x[1] + A[5] * x[2],
          A[6] * x[0] + A[7] * x[1] + A[8] * x[2]];
}
// Rodrigues: vector de rotación (eje·ángulo, rad) → matriz
export function rotvec(w) {
  const th = Math.hypot(w[0], w[1], w[2]);
  if (th < 1e-12) return [1, 0, 0, 0, 1, 0, 0, 0, 1];
  const k = [w[0] / th, w[1] / th, w[2] / th], c = Math.cos(th), s = Math.sin(th), v = 1 - c;
  return [c + k[0] * k[0] * v,        k[0] * k[1] * v - k[2] * s, k[0] * k[2] * v + k[1] * s,
          k[1] * k[0] * v + k[2] * s, c + k[1] * k[1] * v,        k[1] * k[2] * v - k[0] * s,
          k[2] * k[0] * v - k[1] * s, k[2] * k[1] * v + k[0] * s, c + k[2] * k[2] * v];
}
// Resuelve A·x = b (n×n, A simétrica definida positiva) por eliminación con pivote parcial
function solve(A, b, n) {
  const M = A.map((row, i) => [...row, b[i]]);
  for (let c = 0; c < n; c++) {
    let p = c;
    for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
    [M[c], M[p]] = [M[p], M[c]];
    if (Math.abs(M[c][c]) < 1e-18) return null;
    for (let r = c + 1; r < n; r++) {
      const f = M[r][c] / M[c][c];
      for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k];
    }
  }
  const x = new Array(n).fill(0);
  for (let r = n - 1; r >= 0; r--) {
    let s = M[r][n];
    for (let k = r + 1; k < n; k++) s -= M[r][k] * x[k];
    x[r] = s / M[r][r];
  }
  return x;
}

// ---------------------------------------------------------------- proyección
// pose = { R: [9], t: [3], mirror: ±1 }
export function transform(pose, X) {
  return matvec(pose.R, [X[0] * pose.mirror, X[1], X[2]]).map((v, i) => v + pose.t[i]);
}
// → [u, v, profundidad]
export function project(pose, X, cam) {
  const P = transform(pose, X);
  const d = Math.max(-P[2], 1e-6);
  return [cam.cx + cam.f * P[0] / d, cam.cy - cam.f * P[1] / d, -P[2]];
}
export function centroid(pts) {
  const c = [0, 0, 0];
  for (const p of pts) for (let i = 0; i < 3; i++) c[i] += p[i] / pts.length;
  return c;
}

// Pose candidata a partir de una perturbación p = [rotación(3), traslación(3)] sobre pose0. La
// rotación es alrededor del centro del pie (no del origen de la cámara): así girar no lo desplaza.
function perturbed(pose0, p, cAnchor) {
  const Rw = rotvec([p[0], p[1], p[2]]);
  const R = matmul(Rw, pose0.R);
  const d = [pose0.t[0] - cAnchor[0], pose0.t[1] - cAnchor[1], pose0.t[2] - cAnchor[2]];
  const rd = matvec(Rw, d);
  return { R, t: [rd[0] + cAnchor[0] + p[3], rd[1] + cAnchor[1] + p[4], rd[2] + cAnchor[2] + p[5]], mirror: pose0.mirror };
}

// Ajusta la pose para que los keypoints con objetivo caigan donde se pide, cambiando lo mínimo
// respecto de pose0. targets: [{ i, u, v, w }] (i = índice del keypoint, w = peso).
// Con 1 objetivo casi solo traslada; con 2 gira en el plano y ajusta la distancia; con 3 o más
// fija también la inclinación. lamR/lamT: cuánto "cuesta" alejarse de pose0 (rotación en rad,
// traslación relativa a la distancia). cauchy (px, opcional): repondera objetivos que no encajan.
export function solvePose(pose0, targets, cam, pts3d = FOOT_KP_3D, opts = {}) {
  const { iters = 20, lamR = 1e-3, lamT = 1e-3, cauchy = 0 } = opts;
  if (!targets.length) return { ...pose0, err: 0 };
  const cAnchor = transform(pose0, centroid(pts3d));
  const depth = Math.max(-cAnchor[2], 1e-3);
  let w = targets.map(t => t.w ?? 1);

  const residuals = (p) => {
    const pose = perturbed(pose0, p, cAnchor);
    const r = [];
    targets.forEach((t, k) => {
      const [u, v] = project(pose, pts3d[t.i], cam);
      const s = Math.sqrt(w[k]) / cam.f;
      r.push((u - t.u) * s, (v - t.v) * s);
    });
    const sr = Math.sqrt(lamR), st = Math.sqrt(lamT) / depth;
    r.push(p[0] * sr, p[1] * sr, p[2] * sr, p[3] * st, p[4] * st, p[5] * st);
    return r;
  };
  const cost = r => r.reduce((a, x) => a + x * x, 0);

  let p = [0, 0, 0, 0, 0, 0];
  for (let ronda = 0; ronda < (cauchy ? 3 : 1); ronda++) {
    let r = residuals(p), c = cost(r), mu = 1e-3;
    for (let it = 0; it < iters; it++) {
      // Jacobiano numérico (6 parámetros, pocos residuos: barato)
      const J = [];
      for (let j = 0; j < 6; j++) {
        const h = j < 3 ? 1e-5 : 1e-5 * depth;
        const q = p.slice(); q[j] += h;
        const rq = residuals(q);
        J.push(rq.map((x, k) => (x - r[k]) / h));
      }
      const A = [...Array(6)].map((_, a) => [...Array(6)].map((_, b) => J[a].reduce((s, x, k) => s + x * J[b][k], 0)));
      const g = [...Array(6)].map((_, a) => -J[a].reduce((s, x, k) => s + x * r[k], 0));
      let mejoró = false;
      for (let intento = 0; intento < 8; intento++) {
        const Ad = A.map((row, a) => row.map((x, b) => (a === b ? x * (1 + mu) + 1e-12 : x)));
        const dp = solve(Ad, g, 6);
        if (!dp) { mu *= 10; continue; }
        const q = p.map((x, k) => x + dp[k]);
        const rq = residuals(q), cq = cost(rq);
        if (cq < c) {
          p = q; r = rq; mu = Math.max(mu * 0.3, 1e-9); mejoró = Math.abs(c - cq) > 1e-14 * Math.max(c, 1e-12);
          c = cq; break;
        }
        mu *= 10;
      }
      if (!mejoró) break;
    }
    if (cauchy) {   // IRLS: los objetivos con residuo grande pierden peso (un keypoint malo no tuerce todo)
      const pose = perturbed(pose0, p, cAnchor);
      w = targets.map((t, k) => {
        const [u, v] = project(pose, pts3d[t.i], cam);
        return (t.w ?? 1) / (1 + (Math.hypot(u - t.u, v - t.v) / cauchy) ** 2);
      });
    }
  }
  const pose = perturbed(pose0, p, cAnchor);
  let e = 0;
  targets.forEach(t => { const [u, v] = project(pose, pts3d[t.i], cam); e += (u - t.u) ** 2 + (v - t.v) ** 2; });
  return { ...pose, err: Math.sqrt(e / targets.length) };
}

// Pose inicial razonable para una toma POV: pie con la punta hacia arriba de la imagen, su "arriba"
// inclinado `tiltDeg` hacia la cámara, centrado en (u0, v0) a una distancia tal que el pie mida
// ~`frac` del ancho de la imagen. Desde ahí, solvePose ajusta.
export function canonicalPose(cam, mirror = 1, { u0 = cam.cx, v0 = cam.cy, tiltDeg = 30, frac = 0.45, pts3d = FOOT_KP_3D } = {}) {
  const a = tiltDeg * Math.PI / 180, s = Math.sin(a), c = Math.cos(a);
  const R = [1, 0, 0, 0, s, -c, 0, c, s];
  const len = Math.hypot(...[0, 1, 2].map(i => pts3d[5][i] - pts3d[0][i]));
  const depth = cam.f * len * c / (frac * 2 * cam.cx);
  const ray = [(u0 - cam.cx) / cam.f, -(v0 - cam.cy) / cam.f, -1];
  const target = ray.map(x => x * depth);
  const cm = matvec(R, (() => { const k = centroid(pts3d); return [k[0] * mirror, k[1], k[2]]; })());
  return { R, t: [target[0] - cm[0], target[1] - cm[1], target[2] - cm[2]], mirror };
}

// Pose desde puntos 2D sin pose previa (etiquetas a mano o predicción del modelo): primero alinea en
// el plano con talón y punta (giro, centro, distancia), después ajusta los 6 con pesos de Cauchy.
export function poseFromPoints(targets, cam, mirror = 1, pts3d = FOOT_KP_3D, tiltDeg = 30) {
  const by = Object.fromEntries(targets.map(t => [t.i, t]));
  const cx = targets.reduce((a, t) => a + t.u, 0) / targets.length;
  const cy = targets.reduce((a, t) => a + t.v, 0) / targets.length;
  let pose = canonicalPose(cam, mirror, { u0: cx, v0: cy, tiltDeg, pts3d });
  if (by[0] && by[5]) {
    const [hu, hv] = project(pose, pts3d[0], cam), [tu, tv] = project(pose, pts3d[5], cam);
    const dAng = Math.atan2(-(by[5].v - by[0].v), by[5].u - by[0].u) - Math.atan2(-(tv - hv), tu - hu);
    const k = Math.hypot(by[5].u - by[0].u, by[5].v - by[0].v) / Math.max(Math.hypot(tu - hu, tv - hv), 1e-6);
    // giro alrededor del rayo de cámara que pasa por el centro del pie, y distancia según el largo
    const c3 = transform(pose, centroid(pts3d));
    const n = Math.hypot(...c3), axis = c3.map(x => -x / n);
    const Q = rotvec(axis.map(x => x * dAng));
    const R = matmul(Q, pose.R);
    const tq = matvec(Q, pose.t.map((x, i) => x - c3[i])).map((x, i) => x + c3[i]);
    const kk = 1 / Math.max(k, 1e-3);
    pose = { R, t: [c3[0] * kk + (tq[0] - c3[0]), c3[1] * kk + (tq[1] - c3[1]), c3[2] * kk + (tq[2] - c3[2])], mirror };
  }
  const L = by[0] && by[5] ? Math.hypot(by[5].u - by[0].u, by[5].v - by[0].v) : cam.cx * 0.5;
  return solvePose(pose, targets, cam, pts3d, { iters: 40, lamR: 1e-4, lamT: 1e-4, cauchy: 0.12 * L });
}

// Cámara de una imagen W×H con distancia focal f en píxeles y centro óptico al medio
export function cameraFor(W, H, f) { return { f, cx: W / 2, cy: H / 2, W, H }; }

// Rotación → cuaternión [x, y, z, w] (para guardar) y vuelta. Los dos normalizan: un cuaternión
// guardado con 6 decimales ya no es unitario, y sin normalizar la matriz que sale de él estira el pie;
// encadenando "frame anterior" el error se duplicaba en cada guardado (clip01: norma 1.0001 en el
// frame 26 → 1.31 en el 50, pie visiblemente alargado).
export function quatFromR(R) {
  const [m00, m01, m02, m10, m11, m12, m20, m21, m22] = R;
  const tr = m00 + m11 + m22;
  let x, y, z, w;
  if (tr > 0) { const s = 0.5 / Math.sqrt(tr + 1); w = 0.25 / s; x = (m21 - m12) * s; y = (m02 - m20) * s; z = (m10 - m01) * s; }
  else if (m00 > m11 && m00 > m22) { const s = 2 * Math.sqrt(1 + m00 - m11 - m22); w = (m21 - m12) / s; x = 0.25 * s; y = (m01 + m10) / s; z = (m02 + m20) / s; }
  else if (m11 > m22) { const s = 2 * Math.sqrt(1 + m11 - m00 - m22); w = (m02 - m20) / s; x = (m01 + m10) / s; y = 0.25 * s; z = (m12 + m21) / s; }
  else { const s = 2 * Math.sqrt(1 + m22 - m00 - m11); w = (m10 - m01) / s; x = (m02 + m20) / s; y = (m12 + m21) / s; z = 0.25 * s; }
  const n = Math.hypot(x, y, z, w) || 1;
  return [x / n, y / n, z / n, w / n];
}
export function RFromQuat(q) {
  const n = Math.hypot(q[0], q[1], q[2], q[3]) || 1;
  const x = q[0] / n, y = q[1] / n, z = q[2] / n, w = q[3] / n;
  return [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
          2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
          2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)];
}
