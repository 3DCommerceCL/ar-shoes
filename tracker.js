// tracker.js — sigue al pie entre detecciones del modelo y decide el lado.
//
// Medido en los 15 videos reales (training/_temblor_medir.py, sin teléfono): lo que hacía tiritar
// al zapato no era el ruido fino de los keypoints, sino que el lado se elegía frame a frame por la
// confianza de cada bloque. Con los dos pies a la vista esa confianza alterna y el zapato saltaba de
// un pie al otro varias veces por minuto. Además había saltos sueltos de un frame. Por eso:
//   · se sigue al MISMO pie físico (el candidato más cercano a la pose actual);
//   · una medición fuera de la ventana (centro, ángulo, largo) se ignora; si durante REINIT
//     detecciones seguidas no hay nada dentro y sí un pie estable en otro lado, el seguidor se muda;
//   · se mide siempre con el bloque del lado seguido: el otro bloque, sobre el mismo pie, ajusta la
//     forma espejada y da otro ángulo y otro largo;
//   · el lado se decide por evidencia acumulada: qué bloque ve a este pie y, si el otro pie está a la
//     vista, de qué lado está (en POV el izquierdo queda a la izquierda: 17 de 17 etiquetas);
//   · se filtra la pose (centro, ángulo, log del largo) y al dibujar se interpola hacia ella a la
//     frecuencia de pantalla, sin los escalones de la frecuencia de detección.
// Port 1:1 de la clase Seguidor de _temblor_medir.py: si se cambia uno, cambiar el otro.
import { OneEuroFilter } from './filter.js';

const GATE_C = 0.40;               // ventana: distancia entre centros, en largos de pie (+1 por s)
const GATE_A = 35 * Math.PI / 180; // ventana: diferencia de ángulo (+90° por s)
const GATE_L = 0.35;               // ventana: |log(largo medido / largo actual)| (el talón es el punto flojo)
const REINIT = 3;                  // detecciones seguidas fuera de la ventana antes de mudarse
const LOST_S = 0.6;                // s sin medición dentro de la ventana → se oculta el zapato
const TAU_SIDE = 1.0;              // s de memoria de la evidencia de lado
const SIDE_TH = 0.5;               // evidencia acumulada (−1 izq … +1 der) para cambiar de lado
// OneEuro [minCutoff Hz, beta]: centro (beta en largos de pie/s), ángulo (rad/s), log del largo
const F_CENTER = [1.0, 0.3], F_ANGLE = [1.0, 0.3], F_LEN = [0.3, 0.0];

const wrap = a => Math.atan2(Math.sin(a), Math.cos(a));
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));

// Pose del candidato para un lado: la de ese bloque si existe, si no la del bloque más confiable
function poseFor(c, side) {
  if (c.poses[side]) return c.poses[side];
  let best = null, bc = -Infinity;
  for (const s of Object.keys(c.poses)) {
    const cf = c.conf[s] ?? 0;
    if (cf > bc) { bc = cf; best = s; }
  }
  return c.poses[best];
}
function lmsFor(c, side) {
  if (c.lms[side]) return c.lms[side];
  let best = null, bc = -Infinity;
  for (const s of Object.keys(c.lms)) {
    const cf = c.conf[s] ?? 0;
    if (cf > bc) { bc = cf; best = s; }
  }
  return c.lms[best];
}

function near(p, q, dt = 0) {
  return Math.hypot(p.cx - q.cx, p.cy - q.cy) / q.len < GATE_C + 1.0 * dt &&
         Math.abs(wrap(p.a - q.a)) < GATE_A + (Math.PI / 2) * dt &&
         Math.abs(Math.log(p.len / q.len)) < GATE_L;
}

export class FootTracker {
  constructor() { this.manual = null; this.reset(); }

  reset() {
    this.est = null; this.side = this.manual; this.S = 0; this.miss = 0; this.prev = [];
    this.tOk = 0; this.tSide = 0; this.f = null; this.L = 1; this.ua = 0;
    this.disp = null; this.tDisp = 0; this.period = 0.1; this.tLast = null;
    this.W = 1; this.H = 1; this.lastLms = null;
  }

  // Lado fijado con el botón: manda hasta que se llame setManualSide(null) (Reiniciar)
  setManualSide(side) {
    this.manual = side;
    if (side) this.side = side;
  }

  get tracking() { return this.est !== null; }

  // feet: footCandidates() de pose.js; W×H: tamaño del frame de video; t en segundos
  update(feet, W, H, t) {
    if (this.tLast !== null) this.period += 0.2 * ((t - this.tLast) - this.period);
    this.tLast = t; this.W = W; this.H = H;

    if (!this.est) {
      // arrancar con un pie que ya estaba en la detección anterior; el más centrado en la imagen
      const st = this._stable(feet.filter(c => !c.mask));
      if (st.length) {
        const pie = argmin(st, c => { const p = poseFor(c, 'right'); return Math.hypot(p.cx - W / 2, p.cy - H / 2); });
        this._start(pie, this._initialSide(pie, feet.filter(c => c !== pie)), t);
      }
      this.prev = feet;
      return;
    }
    const dt = t - this.tOk;
    const inside = feet.filter(c => near(poseFor(c, this.side), this.est, dt));
    if (inside.length) {
      const pie = argmin(inside, c => { const p = poseFor(c, this.side); return Math.hypot(p.cx - this.est.cx, p.cy - this.est.cy); });
      this._evidence(pie, feet.filter(c => c !== pie), t);
      this.miss = 0;
      if (pie.poses[this.side] || pie.mask) {
        this.est = this._filter(poseFor(pie, this.side), t);
        this.lastLms = lmsFor(pie, this.side);
        this.tOk = t;
      }
    } else {
      this.miss++;
      const st = this._stable(feet.filter(c => !c.mask));
      if (this.miss >= REINIT && st.length) {
        const pie = argmin(st, c => { const p = poseFor(c, 'right'); return Math.hypot(p.cx - this.est.cx, p.cy - this.est.cy); });
        this._start(pie, this._initialSide(pie, feet.filter(c => c !== pie)), t);
      } else if (t - this.tOk > LOST_S) {
        this.est = null; this.disp = null;
      }
    }
    this.prev = feet;
  }

  // Pose a dibujar en el instante t (s): se acerca a la última estimación con constante = período de
  // detección (medido), así el zapato se mueve a la frecuencia de pantalla y no a saltos.
  display(t) {
    if (!this.est) return null;
    if (!this.disp) { this.disp = { ...this.est }; this.tDisp = t; }
    else {
      const k = 1 - Math.exp(-Math.max(t - this.tDisp, 0) / clamp(this.period, 0.02, 0.15));
      this.tDisp = t;
      this.disp.cx += (this.est.cx - this.disp.cx) * k;
      this.disp.cy += (this.est.cy - this.disp.cy) * k;
      this.disp.a  += wrap(this.est.a - this.disp.a) * k;
      this.disp.len *= Math.exp(Math.log(this.est.len / this.disp.len) * k);
    }
    const d = this.disp, W = this.W, H = this.H;
    const ux = Math.cos(d.a) * d.len / 2, uy = Math.sin(d.a) * d.len / 2;
    return {
      heel: { x: (d.cx - ux) / W, y: (d.cy - uy) / H, visibility: 1 },
      toe:  { x: (d.cx + ux) / W, y: (d.cy + uy) / H, visibility: 1 },
      ankle: this.lastLms?.ankle,
      side: this.side,
      source: this.lastLms?.source,
      raw: this.lastLms?.raw, dropped: this.lastLms?.dropped,   // overlay de ?debug=1
    };
  }

  _stable(feet) {
    return feet.filter(c => this.prev.some(q => !q.mask && near(poseFor(c, 'right'), poseFor(q, 'right'))));
  }

  // [lado, fuerte]: un solo bloque o el otro pie a la vista son evidencia fuerte; la diferencia de
  // confianza con los dos bloques sobre el mismo pie es floja
  _initialSide(pie, others) {
    const sides = Object.keys(pie.poses);
    if (sides.length === 1) return [sides[0], true];
    for (const o of others) {   // dos pies a la vista: en POV el izquierdo está a la izquierda
      return [poseFor(pie, 'left').cx < poseFor(o, 'left').cx ? 'left' : 'right', true];
    }
    return [(pie.conf.left ?? 0) >= (pie.conf.right ?? 0) ? 'left' : 'right', false];
  }

  _start(pie, [side, strong], t) {
    if (!strong && this.side) side = this.side;   // evidencia floja: un frame no cambia el lado
    this.f = null;
    const S0 = this.S;
    this.S = S0 && (S0 > 0) === (side === 'right') ? S0 : (side === 'right' ? 1 : -1);
    this.side = this.manual || side;
    this.est = this._filter(poseFor(pie, this.side), t);
    this.lastLms = lmsFor(pie, this.side);
    this.tOk = t; this.tSide = t; this.miss = 0;
  }

  _evidence(pie, others, t) {
    let e;
    if (pie.mask) e = 0;
    else if (Object.keys(pie.poses).length === 1) e = pie.poses.right ? 1 : -1;
    else e = clamp((pie.conf.right - pie.conf.left) / 0.15, -1, 1) * 0.5;
    const me = poseFor(pie, 'right');
    for (const o of others) {   // el otro pie a la vista: si está a la derecha, este es el izquierdo
      const dx = poseFor(o, 'right').cx - me.cx;
      if (Math.abs(dx) > 0.3 * me.len) e += dx > 0 ? -1 : 1;
    }
    e = clamp(e, -1, 1);
    const dt = t - this.tSide; this.tSide = t;
    this.S += (e - this.S) * (1 - Math.exp(-dt / TAU_SIDE));
    if (this.manual) return;
    if (this.S > SIDE_TH) this.side = 'right';
    else if (this.S < -SIDE_TH) this.side = 'left';
  }

  // OneEuro sobre centro (píxeles; beta en largos de pie por segundo), ángulo y log del largo
  _filter(p, t) {
    if (!this.f) {
      this.f = [new OneEuroFilter(30, ...F_CENTER), new OneEuroFilter(30, ...F_CENTER),
                new OneEuroFilter(30, ...F_ANGLE), new OneEuroFilter(30, ...F_LEN)];
      this.L = p.len; this.ua = p.a;
    }
    this.ua += wrap(p.a - this.ua);   // ángulo sin saltos de 2π
    const cx = this.f[0].filter(p.cx, t, this.L), cy = this.f[1].filter(p.cy, t, this.L);
    const a = this.f[2].filter(this.ua, t), ll = this.f[3].filter(Math.log(p.len), t);
    this.L = Math.exp(ll);
    return { cx, cy, a, len: this.L };
  }
}

function argmin(arr, f) {
  let best = null, bv = Infinity;
  for (const x of arr) { const v = f(x); if (v < bv) { bv = v; best = x; } }
  return best;
}
