// Three.js — render del GLB sobre el feed de cámara, con oclusión (fase D5) e inclinación del pie (D1)
import { geometriaOclusor } from './occluder.js';

// models/shoe_web.glb (mocasín de Sketchfab), medido desde sus vértices: la punta apunta a +Z,
// arriba es +Y y es un zapato IZQUIERDO. La escala sale de su largo real, no de una constante.
const SHOE_IS_LEFT = true;
// Largo del zapato respecto de la distancia talón→punta del dedo entre keypoints. En el pie del
// rig, el zapato sobresale ~0.5 cm detrás del talón y ~1.5 cm delante de la punta.
const SHOE_OVER_KP = 1.13;
// Altura del plano de talón y punta del dedo sobre la suela, en largos de zapato (~1 cm): en 3D el
// zapato se apoya en el piso en vez de quedar con la mitad hundida bajo esos keypoints.
const KP_SOBRE_SUELA = 0.04;

const PARAMS = new URLSearchParams(location.search);
// Campo visual del LADO LARGO del video. El navegador no lo informa; la cámara principal de los
// teléfonos (24–28 mm equivalentes) da 63–70°. Mirando hacia abajo, ±10° casi no se nota.
const FOV_LARGO = (Number(PARAMS.get('fov')) || 65) * Math.PI / 180;
// 3D (perspectiva apoyada en el piso) cuando hay gravedad del sensor; sin sensor, la vista cenital 2D
// de antes, que no supone una inclinación. ?modo=2d o ?modo=3d fuerzan uno (para comparar).
const MODO = PARAMS.get('modo');
// Oclusión: ?ocl=0 la apaga; ?ocl=3d deja solo el oclusor 3D (tapa + pierna); ?ocl=mascara solo la
// máscara de pierna; ?ocl=ver además dibuja el oclusor en alambre (para revisarlo).
const OCL = PARAMS.get('ocl') ?? '1';
const OCL_3D = OCL !== '0' && OCL !== 'mascara';
const OCL_MASCARA = OCL !== '0' && OCL !== '3d';
// Máscara de pierna: dónde corta el zapato (fracción del largo desde el talón: entera hasta ZONA[0],
// nada desde ZONA[1]) y desde qué valor suavizado cuenta como pierna. La punta no se corta nunca: ahí
// la pierna no puede estar delante y la máscara se equivoca más (pantalón sobre el empeine).
const ZONA = [0.50, 0.72];
const MASK = 256;             // lado de la máscara del modelo (recorte cuadrado del video)
// Pierna del oclusor: no va vertical sino hacia donde está la pierna real. En POV la pierna sale del
// tobillo hacia el cuerpo, que está del lado de la cámara: de pie casi vertical, sentado inclinada
// hacia la cámara. Vertical, sentado, el tubo se proyectaba hacia la punta y borraba el empeine. La
// dirección sale de la máscara de pierna alrededor del tobillo (sin máscara: hacia abajo de la imagen)
// y se elige la más vertical que se vea en esa dirección, a no menos de PIERNA_PSI[0] de apuntar
// derecho a la cámara (ahí el tubo se vería como un disco tapando el zapato).
const PIERNA_PSI = [12 * Math.PI / 180, 60 * Math.PI / 180];
const PIERNA_HASTA = 0.5;     // el tubo no se acerca a la cámara más que esta fracción de su distancia
const N_PIES = 2;             // zapatos en escena (uno por pie seguido)

let renderer, bgScene, fgScene, orthoCam, perspCam, activeCam;
let canvasEl, videoSrc;
let videoMesh, shoeModel;
// un zapato por pie: { root (posición, orientación, escala), side (espejo), model, legPivot, dir, lm }
let zapatos = [];
let videoTexture;
let THREE_ref;
let debugCanvas, debugCtx;
let shoeLen = 1, shoeHalfH = 0, shoeZ0 = 0, largoTubo = 0;
let aspect = 1, planeW = 2, planeH = 2, lastVW = 0, lastVH = 0, focal = 1;
let upCam;                    // "arriba" (contra la gravedad) en ejes de la cámara
let gravityKnown = false;
let _m4, _p, _q, _side, _up2d, _u, _f, _l, _bufSize;
let legTex = null, legAcc = null, legBlur = null, legCrop = null;
let _qi, _u2, _y, _a, _c, _w;
const oclUniforms = {};       // compartidos por todos los materiales del zapato

function initRenderer(canvas, videoEl, THREE, GLTFLoader) {
  THREE_ref = THREE;
  canvasEl = canvas;
  videoSrc = videoEl;

  renderer = new THREE.WebGLRenderer({
    canvas,
    alpha: false,
    antialias: true,
    powerPreference: 'high-performance',
    preserveDrawingBuffer: false,
    stencil: false,
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setSize(canvas.clientWidth, canvas.clientHeight);
  renderer.autoClear = false;   // dos pasadas: video (ortográfica) y zapato (perspectiva)

  // Video: cámara ortográfica isótropa. Zapato: perspectiva en el origen mirando a −Z, con el mismo
  // campo visual que el video (layout), así los dos coinciden en pantalla.
  bgScene  = new THREE.Scene();
  fgScene  = new THREE.Scene();
  orthoCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 100);
  orthoCam.position.z = 5;
  perspCam = new THREE.PerspectiveCamera(60, 1, 0.01, 100);
  activeCam = orthoCam;

  upCam = new THREE.Vector3(0, 0, 1);
  _m4 = new THREE.Matrix4();
  _p = new THREE.Vector3(); _q = new THREE.Vector3(); _side = new THREE.Vector3();
  _up2d = new THREE.Vector3(0, 0, 1);
  _u = new THREE.Vector3(); _f = new THREE.Vector3(); _l = new THREE.Vector3();
  _bufSize = new THREE.Vector2();
  _qi = new THREE.Quaternion(); _u2 = new THREE.Vector3(); _y = new THREE.Vector3(0, 1, 0);
  _a = new THREE.Vector3(); _c = new THREE.Vector3(); _w = new THREE.Vector3();

  // Máscara de pierna del modelo (256×256, recorte del centro del video), suavizada; el shader del
  // zapato la lee para no dibujarse donde la pierna real está delante
  const fmt = renderer.capabilities.isWebGL2 ? THREE.RedFormat : THREE.LuminanceFormat;
  legTex = new THREE.DataTexture(new Uint8Array(MASK * MASK), MASK, MASK, fmt, THREE.UnsignedByteType);
  legTex.magFilter = legTex.minFilter = THREE.LinearFilter;
  legTex.needsUpdate = true;
  legAcc = new Float32Array(MASK * MASK);
  legBlur = new Float32Array(MASK * MASK);
  Object.assign(oclUniforms, {
    uPierna: { value: legTex },
    uMapa: { value: new THREE.Vector4(0, 0, -1, -1) },   // fuera de la máscara hasta el primer frame
    uOcl: { value: OCL_MASCARA ? 1 : 0 },
    uZona: { value: new THREE.Vector4(0, 1, ZONA[0], ZONA[1]) },
  });

  // Fondo: feed de cámara en un plano en z=0 (layout() le da el tamaño)
  videoTexture = new THREE.VideoTexture(videoEl);
  videoTexture.colorSpace = THREE.SRGBColorSpace;
  const bgGeo = new THREE.PlaneGeometry(2, 2);
  const bgMat = new THREE.MeshBasicMaterial({ map: videoTexture });
  videoMesh   = new THREE.Mesh(bgGeo, bgMat);
  bgScene.add(videoMesh);

  // Luces
  const ambLight = new THREE.AmbientLight(0xffffff, 1.0);
  const dirLight = new THREE.DirectionalLight(0xffffff, 1.5);
  dirLight.position.set(1, 2, 3);
  fgScene.add(ambLight, dirLight);

  // Canvas 2D para debug de landmarks — solo con ?debug=1 en producción
  if (PARAMS.get('debug') === '1') {
    debugCanvas = document.createElement('canvas');
    debugCanvas.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:5';
    document.body.appendChild(debugCanvas);
    debugCtx = debugCanvas.getContext('2d');
  }

  layout();
  window.addEventListener('resize', () => onResize(canvas));

  return { renderer, scene: fgScene, camera: activeCam };
}

// Cámara isótropa (una unidad mide lo mismo en x que en y) y video en modo "cover": llena la
// pantalla sin deformarse. Landmarks, zapato y puntos de debug pasan todos por toWorld.
function layout() {
  aspect = (canvasEl.clientWidth || 1) / (canvasEl.clientHeight || 1);
  orthoCam.left = -aspect; orthoCam.right = aspect; orthoCam.top = 1; orthoCam.bottom = -1;
  orthoCam.updateProjectionMatrix();
  lastVW = videoSrc.videoWidth || 0;
  lastVH = videoSrc.videoHeight || 0;
  const va = lastVW && lastVH ? lastVW / lastVH : aspect;
  if (va > aspect) { planeH = 2; planeW = 2 * va; } else { planeW = 2 * aspect; planeH = 2 * aspect / va; }
  videoMesh.scale.set(planeW / 2, planeH / 2, 1);
  // Perspectiva equivalente: el lado largo del video abarca FOV_LARGO. Con la distancia focal en
  // unidades de mundo (la pantalla mide 2 de alto), un punto 3D (X,Y,Z) cae en (focal·X/−Z,
  // focal·Y/−Z): el mismo plano donde toWorld pone los keypoints.
  focal = Math.max(planeW, planeH) / 2 / Math.tan(FOV_LARGO / 2);
  perspCam.fov = 2 * Math.atan(1 / focal) * 180 / Math.PI;
  perspCam.aspect = aspect;
  perspCam.updateProjectionMatrix();
}

// El video recién informa su tamaño al cargar (y puede cambiarlo al rotar el teléfono)
function syncLayout() {
  if ((videoSrc.videoWidth || 0) !== lastVW || (videoSrc.videoHeight || 0) !== lastVH) layout();
}

// Coordenadas normalizadas del frame de video → mundo / píxeles de pantalla
function toWorld(lm) {
  return { x: (lm.x - 0.5) * planeW, y: -(lm.y - 0.5) * planeH };
}
function toScreen(lm, W, H) {
  const w = toWorld(lm);
  return { x: (w.x / aspect + 1) / 2 * W, y: (1 - w.y) / 2 * H };
}

// Gravedad del teléfono en ejes de la cámara trasera: x a la derecha de la imagen, y hacia arriba de
// la imagen, z hacia el usuario (la cámara mira a −z). null = sin sensor (?modo=3d supone entonces
// que el teléfono mira recto hacia abajo).
function setGravityUp(v) {
  if (!upCam) return;
  gravityKnown = !!v;
  if (v) upCam.set(v.x, v.y, v.z).normalize();
  else upCam.set(0, 0, 1);
}

// Para el giro 3D (pose3d.js): gravedad usada por el modo 3D (null en 2D) y la cámara del video en
// píxeles, con el mismo campo visual que la perspectiva del zapato
function getGravityUp() {
  const usar3D = MODO === '3d' || (MODO !== '2d' && gravityKnown);
  return usar3D && upCam ? [upCam.x, upCam.y, upCam.z] : null;
}
function camaraVideo(W, H) {
  return { f: Math.max(W, H) / 2 / Math.tan(FOV_LARGO / 2), cx: W / 2, cy: H / 2 };
}

// Shader del zapato: además del Lambert de siempre, deja ver el video donde la máscara de pierna dice
// pierna, solo en la parte trasera del zapato (ZONA) y con borde suave. vZap = posición en coordenadas
// del zapato (caja centrada, punta +Z) para saber qué parte del zapato es cada píxel.
function parchearMaterial(mat, meshToShoe) {
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, oclUniforms, { uZapM: { value: meshToShoe } });
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nuniform mat4 uZapM;\nvarying vec3 vZap;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvZap = (uZapM * vec4(transformed, 1.0)).xyz;');
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>',
        '#include <common>\nuniform sampler2D uPierna;\nuniform vec4 uMapa;\nuniform float uOcl;\nuniform vec4 uZona;\nvarying vec3 vZap;')
      .replace('#include <opaque_fragment>', `#include <opaque_fragment>
        {
          vec2 uvm = gl_FragCoord.xy * uMapa.xy + uMapa.zw;
          float dentro = step(0.0, uvm.x) * step(uvm.x, 1.0) * step(0.0, uvm.y) * step(uvm.y, 1.0);
          float pierna = smoothstep(0.3, 0.7, texture2D(uPierna, clamp(uvm, 0.0, 1.0)).r) * dentro;
          float zona = 1.0 - smoothstep(uZona.z, uZona.w, (vZap.z - uZona.x) / uZona.y);
          gl_FragColor.a *= 1.0 - pierna * zona * uOcl;
        }`);
  };
  mat.customProgramCacheKey = () => 'zapato-ocl';
}

// Oclusor: tapa sobre la boca + pierna, solo profundidad, colgado del mismo grupo que el GLB. La
// geometría se mide una vez (con el primer zapato, todavía sin pose) y la comparten todos.
function armarOclusor(THREE) {
  const pos = [], idx = [];
  const z0 = zapatos[0];
  z0.root.updateMatrixWorld(true);
  const inv = new THREE.Matrix4().copy(z0.side.matrixWorld).invert();
  const v = new THREE.Vector3();
  z0.model.traverse(o => {
    if (!o.isMesh) return;
    const m = new THREE.Matrix4().multiplyMatrices(inv, o.matrixWorld);
    const g = o.geometry, pa = g.attributes.position, base = pos.length / 3;
    for (let i = 0; i < pa.count; i++) {
      v.fromBufferAttribute(pa, i).applyMatrix4(m);
      pos.push(v.x, v.y, v.z);
    }
    if (g.index) for (let i = 0; i < g.index.count; i++) idx.push(base + g.index.getX(i));
    else for (let i = 0; i < pa.count; i++) idx.push(base + i);
  });
  const t0 = performance.now();
  const geo = geometriaOclusor(new Float32Array(pos), new Uint32Array(idx));
  if (!geo) { console.warn('[renderer] el zapato no tiene boca medible: sin oclusor 3D'); return; }
  console.log('[renderer] oclusor:', (performance.now() - t0).toFixed(0), 'ms', JSON.stringify(geo.info));
  const mat = new THREE.MeshBasicMaterial({ colorWrite: false, side: THREE.DoubleSide });
  const ver = OCL === 'ver' && new THREE.MeshBasicMaterial({ color: 0xff00ff, wireframe: true, depthTest: false });
  // la pierna cuelga de un grupo con pivote en el centro de la boca, a la altura del borde: así se
  // orienta hacia la pierna real sin importar cómo esté apoyado el zapato
  const { cx, cz, borde } = geo.info.pierna;
  const piezas = [geo.tapa, geo.pierna].map((pieza, k) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(pieza.pos, 3));
    g.setIndex(new THREE.BufferAttribute(pieza.idx, 1));
    if (k === 1) g.translate(-cx, -borde, -cz);
    return g;
  });
  piezas[1].computeBoundingBox();
  largoTubo = piezas[1].boundingBox.max.y;      // del borde a la punta del tubo, en unidades del GLB
  for (const z of zapatos) {
    z.legPivot = new THREE.Group();
    z.legPivot.position.set(cx, borde, cz);
    z.side.add(z.legPivot);
    piezas.forEach((g, k) => {
      const padre = k === 1 ? z.legPivot : z.side;
      const m = new THREE.Mesh(g, mat);
      m.renderOrder = -1;                  // antes que el zapato: escribe la profundidad primero
      padre.add(m);
      if (ver) padre.add(Object.assign(new THREE.Mesh(g, ver), { renderOrder: 10 }));
    });
  }
}

// Orienta la pierna del oclusor hacia la pierna real (ver PIERNA_PSI). En 2D (vista cenital) no se
// usa: apuntaría derecho a la cámara y haría un agujero en el talón; ahí la tapa solo la máscara.
// Todo en ejes de la cámara; al final la dirección pasa a coordenadas del grupo del zapato (con su
// espejo). z.dir = dirección 2D de la pierna en pantalla (de updateMask) o null.
function orientarPierna(z, en3D) {
  if (!z.legPivot) return;
  z.legPivot.visible = en3D;
  if (!en3D) return;
  z.root.updateMatrixWorld(true);
  z.legPivot.getWorldPosition(_a);
  _c.copy(_a).negate().normalize();                        // del tobillo hacia la cámara
  if (z.dir) _w.set(z.dir.x, z.dir.y, 0); else _w.set(0, -1, 0);   // sin máscara: hacia abajo (POV)
  _w.addScaledVector(_c, -_w.dot(_c));
  if (_w.lengthSq() < 1e-8) _w.copy(upCam).addScaledVector(_c, -upCam.dot(_c));
  _w.normalize();
  // ψ = ángulo desde "hacia la cámara" hacia la dirección de la pierna en pantalla: el más vertical
  const psi = Math.min(PIERNA_PSI[1], Math.max(PIERNA_PSI[0], Math.atan2(_w.dot(upCam), _c.dot(upCam))));
  _u2.copy(_c).multiplyScalar(Math.cos(psi)).addScaledVector(_w, Math.sin(psi));
  _qi.copy(z.root.quaternion).invert();
  _u2.applyQuaternion(_qi);
  _u2.x *= z.side.scale.x;
  z.legPivot.quaternion.setFromUnitVectors(_y, _u2.normalize());
  // más corto si la punta quedaría muy cerca de la cámara (se vería enorme)
  const largo = largoTubo * z.root.scale.x;
  z.legPivot.scale.set(1, largo > 0 ? Math.min(1, PIERNA_HASTA * _a.length() / largo) : 1, 1);
}

async function loadShoeGLB(path, THREE, GLTFLoader) {
  return new Promise((resolve, reject) => {
    const loader = new GLTFLoader();
    loader.load(
      path,
      (gltf) => {
        shoeModel = gltf.scene;

        // Centrar el modelo dentro de su contenedor y tomar su largo real (eje de la punta)
        const box    = new THREE.Box3().setFromObject(shoeModel, true);
        const center = box.getCenter(new THREE.Vector3());
        shoeModel.position.sub(center);
        const size = box.getSize(new THREE.Vector3());
        shoeLen = size.z; shoeHalfH = size.y / 2; shoeZ0 = -size.z / 2;
        oclUniforms.uZona.value.x = shoeZ0;
        oclUniforms.uZona.value.y = shoeLen;

        // Jerarquía por pie: root (posición, orientación completa, escala) → side (espejo izq/der)
        // → GLB. La orientación se arma como base ortonormal (costado, arriba, punta) en vez de
        // ángulos de Euler: con Euler el giro en pantalla terminaba haciendo rodar al zapato.
        zapatos = [crearZapato(THREE, shoeModel)];
        zapatos[0].root.updateMatrixWorld(true);
        const inv = new THREE.Matrix4().copy(zapatos[0].side.matrixWorld).invert();

        // Materiales simplificados para iOS WebGL. Transparentes: la máscara de pierna baja su alfa
        // donde la pierna está delante (escriben profundidad igual, así no se ven por dentro).
        shoeModel.traverse(child => {
          if (child.isMesh) {
            const oldMat = child.material;
            // Reemplazar con MeshLambertMaterial simple para máxima compatibilidad
            child.material = new THREE_ref.MeshLambertMaterial({
              color: oldMat.color ?? 0xffffff,
              map:   oldMat.map   ?? null,
              depthTest:  true,
              depthWrite: true,
              transparent: true,
              side: THREE_ref.FrontSide,
            });
            parchearMaterial(child.material, new THREE.Matrix4().multiplyMatrices(inv, child.matrixWorld));
          }
        });
        // el otro pie: copia que comparte geometría y materiales (mismo shader y misma máscara)
        for (let i = 1; i < N_PIES; i++) zapatos.push(crearZapato(THREE, shoeModel.clone()));
        if (OCL_3D) armarOclusor(THREE);

        console.log('[renderer] GLB cargado:', path, '| largo', shoeLen.toFixed(3));
        resolve(shoeModel);
      },
      (progress) => {
        const pct = Math.round((progress.loaded / (progress.total || 1)) * 100);
        console.log(`[renderer] GLB cargando: ${pct}%`);
      },
      (err) => {
        console.error('[renderer] Error cargando GLB:', err);
        reject(err);
      }
    );
  });
}

function crearZapato(THREE, modelo) {
  const side = new THREE.Group();
  side.add(modelo);
  const root = new THREE.Group();
  root.add(side);
  root.visible = false;
  fgScene.add(root);
  return { root, side, model: modelo, legPivot: null, dir: null, lm: null, en3D: false };
}

// Orienta el zapato: +Z del modelo (punta) → fwd, +Y (arriba) → up, +X → up × fwd
function orientar(root, up, fwd) {
  _side.crossVectors(up, fwd);
  root.quaternion.setFromRotationMatrix(_m4.makeBasis(_side, up, fwd));
}

// 3D: los rayos de la cámara por el talón y por la punta cortan un plano perpendicular a `up` (el
// piso, de la gravedad, o la planta inclinada) y el zapato se apoya en ese plano con su "arriba" = up.
// La distancia al plano es arbitraria (1): en perspectiva, alejar el plano y agrandar el zapato en la
// misma proporción da la misma imagen. Talón y punta del zapato caen siempre sobre los keypoints; lo
// que cambia respecto del 2D es la inclinación y el escorzo cuando el teléfono no mira recto abajo.
// Devuelve el adelante (talón→punta) o null si el plano no se ve.
function planoPie(h, t, up) {
  const P = _p.set(h.x, h.y, -focal), Q = _q.set(t.x, t.y, -focal);
  const dp = up.dot(P), dq = up.dot(Q);
  // rayo casi horizontal (≲6° bajo el horizonte) o hacia arriba: el plano queda lejísimos o detrás
  if (dp > -0.1 * P.length() || dq > -0.1 * Q.length()) return null;
  P.multiplyScalar(-1 / dp);
  Q.multiplyScalar(-1 / dq);
  return Q.sub(P);                         // P = talón en 3D; Q queda como adelante (sin normalizar)
}

// tilt = inclinación propia del pie (pose3d.js): cabeceo alrededor del costado del pie apoyado y
// alabeo alrededor de su largo, con las mismas definiciones que inclinacion() de pose3d.js
function poner3D(root, h, t, k, tilt) {
  let up = upCam;
  if (tilt && (tilt.pitch || tilt.roll)) {
    const f0 = planoPie(h, t, upCam);
    if (!f0) return false;
    _f.copy(f0).normalize();
    const cp = Math.cos(tilt.pitch), sp = Math.sin(tilt.pitch);
    _u.copy(upCam).multiplyScalar(cp).addScaledVector(_f, -sp);            // cabeceo (+ = punta arriba)
    _f.multiplyScalar(cp).addScaledVector(upCam, sp);
    _l.crossVectors(_f, _u);
    _u.multiplyScalar(Math.cos(tilt.roll)).addScaledVector(_l, -Math.sin(tilt.roll)).normalize();   // alabeo
    up = _u;
  }
  const fwd = planoPie(h, t, up);
  if (!fwd) return false;
  const len = fwd.length();
  const s = k * SHOE_OVER_KP * len / shoeLen;
  // centro entre talón y punta, levantado para que la suela quede en el piso y no media altura abajo
  root.position.copy(_p).addScaledVector(fwd, 0.5).addScaledVector(up, (shoeHalfH - KP_SOBRE_SUELA * shoeLen) * s);
  orientar(root, up, fwd.divideScalar(len));
  root.scale.setScalar(s);
  return true;
}

// 2D: vista cenital plana con la cámara ortográfica (lo de antes; también si no hay piso visible)
function poner2D(root, h, t, k) {
  const len = Math.hypot(t.x - h.x, t.y - h.y);
  root.position.set((h.x + t.x) / 2, (h.y + t.y) / 2, 1);
  orientar(root, _up2d, _q.set((t.x - h.x) / len, (t.y - h.y) / len, 0));
  root.scale.setScalar(k * SHOE_OVER_KP * len / shoeLen);
}

// Posicionar los zapatos con el talón y la punta del dedo de cada pie (coordenadas normalizadas del
// frame). lista[i] = landmarks del pie i o null. Una sola cámara para todos: si alguno no se puede
// apoyar en el piso (rayo casi horizontal), todos van en 2D.
function updateShoeTransforms(lista, scaleFactor = 1) {
  if (!zapatos.length) return;
  syncLayout();
  const activos = [];
  zapatos.forEach((z, i) => {
    const lm = lista[i] || null;
    z.lm = lm;
    const ok = lm && Math.hypot(lm.toe.x - lm.heel.x, lm.toe.y - lm.heel.y) > 1e-6;
    if (!ok) { z.root.visible = false; z.dir = null; return; }   // el próximo pie puede ser otro
    activos.push(z);
  });
  const usar3D = MODO === '3d' || (MODO !== '2d' && gravityKnown);
  let en3D = usar3D && activos.length > 0;
  for (const z of activos) {
    if (en3D) en3D = poner3D(z.root, toWorld(z.lm.heel), toWorld(z.lm.toe), scaleFactor, z.lm.tilt);
  }
  if (!en3D) for (const z of activos) poner2D(z.root, toWorld(z.lm.heel), toWorld(z.lm.toe), scaleFactor);
  activeCam = en3D ? perspCam : orthoCam;
  for (const z of activos) {
    // El asset es un zapato izquierdo: para el pie derecho se espeja su contenedor
    z.side.scale.x = (z.lm.side === 'left') === SHOE_IS_LEFT ? 1 : -1;
    z.en3D = en3D;
    orientarPierna(z, en3D);
    z.root.visible = true;
  }
  drawDebugDots(activos);
}

// Un solo pie (como antes)
function updateShoeTransform(footLandmarks, scaleFactor = 1) {
  updateShoeTransforms([footLandmarks], scaleFactor);
}

// Dibujar landmarks sobre el canvas de debug: grandes los que usa el zapato, chicos los 6
// keypoints crudos del modelo (tachados los que el ajuste de forma descartó), cuadraditos el rig de
// pose3d.js y una flecha blanca la dirección de la pierna que sale de la máscara
const KP_COLORS = ['#ff3333', '#33ff33', '#3399ff', '#3399ff', '#ffcc00', '#33ff33'];

function drawDebugDots(activos) {
  if (!debugCtx || !debugCanvas) return;

  const W = window.innerWidth;
  const H = window.innerHeight;
  if (debugCanvas.width !== W || debugCanvas.height !== H) {
    debugCanvas.width  = W;
    debugCanvas.height = H;
  }
  debugCtx.clearRect(0, 0, W, H);
  for (const z of activos) dibujarPie(z, W, H);
}

function dibujarPie(z, W, H) {
  const footLandmarks = z.lm;
  if (z.en3D && z.legPivot) {
    z.legPivot.getWorldPosition(_a);
    const a = { x: (focal * _a.x / -_a.z / aspect + 1) / 2 * W, y: (1 - focal * _a.y / -_a.z) / 2 * H };
    const d = z.dir || { x: 0, y: -1 };
    debugCtx.beginPath();
    debugCtx.moveTo(a.x, a.y);
    debugCtx.lineTo(a.x + d.x * 60, a.y - d.y * 60);
    debugCtx.strokeStyle = z.dir ? '#ffffff' : '#888888';
    debugCtx.lineWidth = 3;
    debugCtx.stroke();
  }

  (footLandmarks.raw || []).forEach(([x, y], i) => {
    const p = toScreen({ x, y }, W, H);
    debugCtx.beginPath();
    debugCtx.arc(p.x, p.y, 5, 0, Math.PI * 2);
    debugCtx.strokeStyle = KP_COLORS[i];
    debugCtx.lineWidth = 2;
    debugCtx.stroke();
    if (footLandmarks.dropped?.includes(i)) {
      debugCtx.beginPath();
      debugCtx.moveTo(p.x - 7, p.y - 7); debugCtx.lineTo(p.x + 7, p.y + 7);
      debugCtx.moveTo(p.x + 7, p.y - 7); debugCtx.lineTo(p.x - 7, p.y + 7);
      debugCtx.stroke();
    }
  });

  // pie del rig ajustado por pose3d.js (cuadraditos): dónde caerían los 6 keypoints con esa pose
  (footLandmarks.pnp || []).forEach(([x, y], i) => {
    const p = toScreen({ x, y }, W, H);
    debugCtx.strokeStyle = KP_COLORS[i];
    debugCtx.lineWidth = 2;
    debugCtx.strokeRect(p.x - 4, p.y - 4, 8, 8);
  });

  const pts = [
    { lm: footLandmarks.heel,  color: '#ff3333', label: 'heel' },
    { lm: footLandmarks.toe,   color: '#33ff33', label: 'toe'  },
    { lm: footLandmarks.ankle, color: '#3399ff', label: 'ankle'},
  ];

  for (const { lm, color, label } of pts) {
    if (!lm) continue;
    const { x, y } = toScreen(lm, W, H);
    debugCtx.beginPath();
    debugCtx.arc(x, y, 10, 0, Math.PI * 2);
    debugCtx.fillStyle = color;
    debugCtx.fill();
    debugCtx.fillStyle = '#fff';
    debugCtx.font = 'bold 12px sans-serif';
    debugCtx.fillText(label, x + 14, y + 4);
  }
}

// Máscara de pierna de una detección (resultado de detectPose: seg 256×256 en el recorte cuadrado
// del video). Binaria → desenfoque de caja 5×5 (borde suave) → promedio con la anterior (menos
// parpadeo; poco, porque cada frame de atraso es pierna corrida respecto del video).
function updateMask(det) {
  if (!det?.seg || !det.crop) return;
  if (OCL_3D) direccionPierna(det.seg, det.crop);
  if (!legTex || !OCL_MASCARA) return;
  const seg = det.seg, N = MASK, R = 2, A = legAcc, B = legBlur, d = legTex.image.data;
  // si el recorte se movió (sigue a los pies), la máscara anterior ya no coincide: sin promedio
  const c0 = legCrop, nuevo = !c0 || c0.sx !== det.crop.sx || c0.sy !== det.crop.sy || c0.s !== det.crop.s;
  const viejo = nuevo ? 0 : 0.5;
  for (let y = 0; y < N; y++) {            // horizontal: suma corrida de la fila
    let s = 0;
    const o = y * N;
    for (let x = -R; x <= R; x++) s += x >= 0 && x < N && seg[o + x] === 1 ? 1 : 0;
    for (let x = 0; x < N; x++) {
      B[o + x] = s;
      const sale = x - R, entra = x + R + 1;
      if (sale >= 0 && seg[o + sale] === 1) s--;
      if (entra < N && seg[o + entra] === 1) s++;
    }
  }
  const k = 1 / ((2 * R + 1) * (2 * R + 1));
  for (let x = 0; x < N; x++) {            // vertical sobre lo horizontal, y promedio temporal
    let s = 0;
    for (let y = -R; y <= R; y++) if (y >= 0 && y < N) s += B[y * N + x];
    for (let y = 0; y < N; y++) {
      const i = y * N + x;
      A[i] = viejo * A[i] + (1 - viejo) * s * k;
      d[i] = Math.round(A[i] * 255);
      const sale = y - R, entra = y + R + 1;
      if (sale >= 0) s -= B[sale * N + x];
      if (entra < N) s += B[entra * N + x];
    }
  }
  legTex.needsUpdate = true;
  legCrop = det.crop;
}

// Dirección 2D de la pierna de cada zapato en pantalla (mundo de la cámara ortográfica, y hacia
// arriba): centroide de los píxeles de pierna en un anillo alrededor del tobillo (0.25–1.2 largos de
// pie), solo los más cercanos a ese tobillo que al del otro pie. Promediada en el tiempo.
function direccionPierna(seg, c) {
  const vis = zapatos.filter(z => z.root.visible && z.en3D && z.legPivot && z.lm);
  if (!vis.length) return;
  const N = MASK, k = N / c.s;
  const pts = vis.map(z => {
    z.legPivot.getWorldPosition(_a);
    const nx = focal * _a.x / -_a.z / planeW + 0.5, ny = 0.5 - focal * _a.y / -_a.z / planeH;
    const largo = Math.hypot((z.lm.toe.x - z.lm.heel.x) * c.w, (z.lm.toe.y - z.lm.heel.y) * c.h) * k;
    return { z, u: (nx * c.w - c.sx) * k, v: (ny * c.h - c.sy) * k, largo };
  });
  for (const p of pts) {
    const r0 = 0.25 * p.largo, r1 = 1.2 * p.largo;
    const x0 = Math.max(0, Math.floor(p.u - r1)), x1 = Math.min(N - 1, Math.ceil(p.u + r1));
    const y0 = Math.max(0, Math.floor(p.v - r1)), y1 = Math.min(N - 1, Math.ceil(p.v + r1));
    let sx = 0, sy = 0, n = 0;
    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        if (seg[y * N + x] !== 1) continue;
        const dx = x - p.u, dy = y - p.v, d2 = dx * dx + dy * dy;
        if (d2 < r0 * r0 || d2 > r1 * r1) continue;
        if (pts.some(o => o !== p && (x - o.u) ** 2 + (y - o.v) ** 2 < d2)) continue;
        sx += dx; sy += dy; n++;
      }
    }
    const nm = Math.hypot(sx, sy);
    if (n < 40 || nm < 1e-6) continue;           // sin pierna a la vista: queda la dirección anterior
    const d = { x: sx / nm, y: -sy / nm };       // máscara (y abajo) → mundo (y arriba), isótropo
    if (!p.z.dir) p.z.dir = d;
    else {
      const ax = 0.6 * p.z.dir.x + 0.4 * d.x, ay = 0.6 * p.z.dir.y + 0.4 * d.y, m = Math.hypot(ax, ay) || 1;
      p.z.dir = { x: ax / m, y: ay / m };
    }
  }
}

// Píxel de pantalla (gl_FragCoord, en píxeles del buffer) → coordenadas de la máscara: pantalla →
// mundo de la cámara ortográfica → frame del video → recorte del modelo. Afín por eje.
function mapaMascara() {
  const c = legCrop;
  if (!c) return;
  renderer.getDrawingBufferSize(_bufSize);
  const W = c.w, H = c.h, m = oclUniforms.uMapa.value;
  m.set(2 * aspect * W / (_bufSize.x * planeW * c.s),
        -2 * H / (_bufSize.y * planeH * c.s),
        ((0.5 - aspect / planeW) * W - c.sx) / c.s,
        ((0.5 + 1 / planeH) * H - c.sy) / c.s);
}

function buildOccluder() {}   // el oclusor se arma al cargar el GLB (armarOclusor)

function setShoeOpacity(value) {
  if (!shoeModel) return;
  shoeModel.traverse(child => {   // los materiales son compartidos por todos los zapatos
    if (child.isMesh) child.material.opacity = value;   // siempre transparentes (máscara de pierna)
  });
}

function renderFrame() {
  if (!renderer) return;
  syncLayout();
  if (OCL_MASCARA) mapaMascara();
  renderer.clear();
  renderer.render(bgScene, orthoCam);
  renderer.clearDepth();
  renderer.render(fgScene, activeCam);
}

function onResize(canvas) {
  renderer.setSize(canvas.clientWidth, canvas.clientHeight);
  layout();
}

export {
  initRenderer, loadShoeGLB, buildOccluder, setGravityUp, getGravityUp, camaraVideo,
  updateShoeTransform, updateShoeTransforms, updateMask, renderFrame, setShoeOpacity, N_PIES,
};
