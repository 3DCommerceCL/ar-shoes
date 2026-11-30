// occluder.js — oclusor de solo profundidad a la medida del zapato cargado (fase D5 del roadmap).
//
// Sin oclusor el zapato virtual se ve vacío: por la boca se ven la plantilla y el forro, y el talón
// queda dibujado encima de la pierna aunque en POV la pierna lo tapa. Esto mide la boca del GLB desde
// arriba (mapa de alturas de sus triángulos) y arma dos piezas que solo escriben profundidad:
//   · una TAPA sobre la boca, a la altura del borde: lo que hay adentro deja de dibujarse y se ve el
//     video, o sea el pie real;
//   · una PIERNA (tubo elíptico que se ensancha hacia arriba) desde la parte trasera de la boca: tapa
//     el contrafuerte y el talón, que en POV quedan detrás de la pierna.
// Todo en coordenadas del zapato (caja centrada, punta +Z, arriba +Y): las piezas cuelgan del mismo
// grupo que el GLB y siguen su pose y su espejo. Sin dependencias (se prueba en Node).
//
// No toca el GLB: solo lo lee. Si no encuentra una boca (sandalia, zapato sin agujero arriba),
// devuelve null y el visor sigue sin tapa ni pierna.

const N_CELDAS = 128;     // celdas del mapa de alturas en el lado más largo del zapato
const BAJO = 0.45;        // la boca: celdas cuyo techo está en el 45% inferior de la altura
const MARGEN_Y = 0.02;    // la tapa queda esto (en alturas del zapato) bajo el borde
const TRASERA = 0.6;      // la pierna se apoya en el 60% trasero de la boca
const LADOS = 24;         // segmentos del tubo

// Mapa de alturas visto desde arriba: máximo Y por celda (x, z). pos en coords del zapato.
export function mapaAlturas(pos, idx, n = N_CELDAS) {
  let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (let k = 0; k < pos.length; k += 3) {
    const x = pos[k], y = pos[k + 1], z = pos[k + 2];
    if (x < x0) x0 = x; if (x > x1) x1 = x;
    if (y < y0) y0 = y; if (y > y1) y1 = y;
    if (z < z0) z0 = z; if (z > z1) z1 = z;
  }
  const cel = Math.max(x1 - x0, z1 - z0) / n;
  const nx = Math.ceil((x1 - x0) / cel) + 1, nz = Math.ceil((z1 - z0) / cel) + 1;
  const techo = new Float32Array(nx * nz).fill(-Infinity);
  const gx = new Float32Array(pos.length / 3), gz = new Float32Array(pos.length / 3);
  for (let v = 0; v < gx.length; v++) {
    gx[v] = (pos[v * 3] - x0) / cel; gz[v] = (pos[v * 3 + 2] - z0) / cel;
    const c = Math.min(nz - 1, gz[v] | 0) * nx + Math.min(nx - 1, gx[v] | 0);   // vértices sueltos
    if (pos[v * 3 + 1] > techo[c]) techo[c] = pos[v * 3 + 1];
  }
  // triángulos: muestrear el centro de cada celda que cubren
  for (let k = 0; k < idx.length; k += 3) {
    const a = idx[k], b = idx[k + 1], c = idx[k + 2];
    const ax = gx[a], az = gz[a], bx = gx[b], bz = gz[b], cx = gx[c], cz = gz[c];
    const d = (bz - cz) * (ax - cx) + (cx - bx) * (az - cz);
    if (Math.abs(d) < 1e-12) continue;
    const ya = pos[a * 3 + 1], yb = pos[b * 3 + 1], yc = pos[c * 3 + 1];
    const i0 = Math.max(0, Math.floor(Math.min(ax, bx, cx) - 0.5)), i1 = Math.min(nx - 1, Math.ceil(Math.max(ax, bx, cx) - 0.5));
    const j0 = Math.max(0, Math.floor(Math.min(az, bz, cz) - 0.5)), j1 = Math.min(nz - 1, Math.ceil(Math.max(az, bz, cz) - 0.5));
    for (let j = j0; j <= j1; j++) {
      const pz = j + 0.5;
      for (let i = i0; i <= i1; i++) {
        const px = i + 0.5;
        const l1 = ((bz - cz) * (px - cx) + (cx - bx) * (pz - cz)) / d;
        const l2 = ((cz - az) * (px - cx) + (ax - cx) * (pz - cz)) / d;
        const l3 = 1 - l1 - l2;
        if (l1 < -1e-6 || l2 < -1e-6 || l3 < -1e-6) continue;
        const y = l1 * ya + l2 * yb + l3 * yc, q = j * nx + i;
        if (y > techo[q]) techo[q] = y;
      }
    }
  }
  return { techo, nx, nz, cel, x0, z0, y0, y1, zMax: z1 };
}

// La boca: la mancha baja más grande que no toca el contorno (la punta también es baja, pero está
// en el borde de la silueta). Devuelve las celdas de la boca o null.
export function buscarBoca(m) {
  const { techo, nx, nz, y0, y1 } = m;
  const lim = y0 + BAJO * (y1 - y0);
  const bajo = new Uint8Array(nx * nz);
  for (let q = 0; q < bajo.length; q++) bajo[q] = techo[q] > -Infinity && techo[q] < lim ? 1 : 0;
  const comp = new Int32Array(nx * nz).fill(-1);
  let mejor = null;
  for (let s = 0; s < bajo.length; s++) {
    if (!bajo[s] || comp[s] >= 0) continue;
    const celdas = [s]; comp[s] = s;
    let tocaBorde = false;
    for (let h = 0; h < celdas.length; h++) {
      const q = celdas[h], i = q % nx, j = (q / nx) | 0;
      for (const [di, dj] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const ii = i + di, jj = j + dj;
        if (ii < 0 || jj < 0 || ii >= nx || jj >= nz) { tocaBorde = true; continue; }
        const r = jj * nx + ii;
        if (techo[r] === -Infinity) { tocaBorde = true; continue; }
        if (bajo[r] && comp[r] < 0) { comp[r] = s; celdas.push(r); }
      }
    }
    if (!tocaBorde && (!mejor || celdas.length > mejor.length)) mejor = celdas;
  }
  // descartar manchitas (costuras, relieves): la boca de un zapato es una fracción visible del total
  let cubiertas = 0;
  for (let q = 0; q < techo.length; q++) if (techo[q] > -Infinity) cubiertas++;
  if (!mejor || mejor.length < 0.03 * cubiertas) return null;
  const boca = new Uint8Array(nx * nz);
  for (const q of mejor) boca[q] = 1;
  return boca;
}

// Geometría del oclusor (arreglos planos, sin THREE) o null si el zapato no tiene boca.
export function geometriaOclusor(pos, idx) {
  const m = mapaAlturas(pos, idx);
  const boca = buscarBoca(m);
  if (!boca) return null;
  const { techo, nx, nz, cel, x0, z0, y0, y1 } = m;
  const alto = y1 - y0;
  const X = i => x0 + (i + 0.5) * cel, Z = j => z0 + (j + 0.5) * cel;
  const k = Math.max(2, Math.round(0.04 * nx));     // banda donde se busca el borde a cada lado

  // por fila (z): tramo de la boca y altura del borde a cada lado
  const filas = [];
  for (let j = 0; j < nz; j++) {
    let il = -1, ir = -1;
    for (let i = 0; i < nx; i++) if (boca[j * nx + i]) { if (il < 0) il = i; ir = i; }
    if (il < 0) continue;
    let bl = -Infinity, br = -Infinity;
    for (let i = Math.max(0, il - k); i < il; i++) bl = Math.max(bl, techo[j * nx + i]);
    for (let i = ir + 1; i <= Math.min(nx - 1, ir + k); i++) br = Math.max(br, techo[j * nx + i]);
    let piso = Infinity;
    for (let i = il; i <= ir; i++) piso = Math.min(piso, techo[j * nx + i]);
    filas.push({ j, il, ir, borde: Math.min(bl, br), piso });
  }
  if (filas.length < 3) return null;

  // TAPA: franja por filas a la altura del borde (un poco más abajo); la delantera y la trasera se
  // cierran con la fila siguiente, que ya está adentro de la boca
  const tp = [], ti = [];
  for (const f of filas) {
    const h = f.borde - MARGEN_Y * alto;
    tp.push(X(f.il) - 0.5 * cel, h, Z(f.j), X(f.ir) + 0.5 * cel, h, Z(f.j));
  }
  for (let r = 0; r + 1 < filas.length; r++) {
    if (filas[r + 1].j !== filas[r].j + 1) continue;
    const a = 2 * r, b = a + 1, c = a + 2, d = a + 3;
    ti.push(a, b, d, a, d, c);
  }

  // PIERNA: sección = contorno real del tramo trasero de la boca (radios desde su centro, un poco
  // adentro del borde: si se sale, el tubo muerde el cuello y se ve una muesca). Va del piso de la
  // plantilla hacia arriba y se ensancha un 35% en el primer largo de zapato sobre el borde
  // (tobillo → pantorrilla).
  const zA = Z(filas[0].j), zB = Z(filas[filas.length - 1].j);
  const zTras = zA + TRASERA * (zB - zA);
  let n = 0, sx = 0, sz = 0, piso = Infinity, borde = 0, nb = 0;
  for (const f of filas) {
    const z = Z(f.j);
    if (z > zTras) continue;
    for (let i = f.il; i <= f.ir; i++) { n++; sx += X(i); sz += z; }
    piso = Math.min(piso, f.piso); borde += f.borde; nb++;
  }
  const cx = sx / n, cz = sz / n;
  borde /= nb;
  const adentro = (x, z) => {
    if (z > zTras) return false;
    const i = Math.floor((x - x0) / cel), j = Math.floor((z - z0) / cel);
    return i >= 0 && j >= 0 && i < nx && j < nz && boca[j * nx + i] === 1;
  };
  const radios = [];
  for (let q = 0; q < LADOS; q++) {
    const t = (q / LADOS) * 2 * Math.PI, c = Math.cos(t), sn = Math.sin(t);
    let r = 0;
    while (adentro(cx + (r + 0.25 * cel) * c, cz + (r + 0.25 * cel) * sn)) r += 0.25 * cel;
    radios.push(Math.max(r - 0.5 * cel, cel));
  }
  const L = m.zMax - z0;
  const anillos = [[piso, 1], [borde, 1], [borde + 0.5 * L, 1.2], [borde + L, 1.35], [borde + 2.2 * L, 1.35]];
  const pp = [], pi = [];
  for (const [y, s] of anillos) {
    for (let q = 0; q < LADOS; q++) {
      const t = (q / LADOS) * 2 * Math.PI;
      pp.push(cx + radios[q] * s * Math.cos(t), y, cz + radios[q] * s * Math.sin(t));
    }
  }
  for (let r = 0; r + 1 < anillos.length; r++) {
    for (let q = 0; q < LADOS; q++) {
      const a = r * LADOS + q, b = r * LADOS + (q + 1) % LADOS, c = a + LADOS, d = b + LADOS;
      pi.push(a, b, d, a, d, c);
    }
  }
  const tope = (anillos.length - 1) * LADOS;   // tapa de arriba del tubo
  pp.push(cx, anillos.at(-1)[0], cz);
  for (let q = 0; q < LADOS; q++) pi.push(tope + q, tope + (q + 1) % LADOS, pp.length / 3 - 1);

  return {
    tapa: { pos: new Float32Array(tp), idx: new Uint32Array(ti) },
    pierna: { pos: new Float32Array(pp), idx: new Uint32Array(pi) },
    info: {
      boca: { zDesde: zA, zHasta: zB, filas: filas.length },
      pierna: { cx, cz, radioMin: Math.min(...radios), radioMax: Math.max(...radios), piso, borde },
    },
  };
}
