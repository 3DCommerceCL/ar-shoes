// Three.js — render del GLB sobre el feed de cámara (sin stencil por ahora)

// models/shoe_web.glb (mocasín de Sketchfab), medido desde sus vértices: la punta apunta a +Z,
// arriba es +Y y es un zapato IZQUIERDO. La escala sale de su largo real, no de una constante.
const SHOE_IS_LEFT = true;
// Largo del zapato respecto de la distancia talón→punta del dedo entre keypoints. En el pie del
// rig, el zapato sobresale ~0.5 cm detrás del talón y ~1.5 cm delante de la punta.
const SHOE_OVER_KP = 1.13;

const PARAMS = new URLSearchParams(location.search);
// Campo visual del LADO LARGO del video. El navegador no lo informa; la cámara principal de los
// teléfonos (24–28 mm equivalentes) da 63–70°. Mirando hacia abajo, ±10° casi no se nota.
const FOV_LARGO = (Number(PARAMS.get('fov')) || 65) * Math.PI / 180;
// 3D (perspectiva apoyada en el piso) cuando hay gravedad del sensor; sin sensor, la vista cenital 2D
// de antes, que no supone una inclinación. ?modo=2d o ?modo=3d fuerzan uno (para comparar).
const MODO = PARAMS.get('modo');

let renderer, bgScene, fgScene, orthoCam, perspCam, activeCam;
let canvasEl, videoSrc;
let videoMesh, shoeRoot, shoeSide, shoeModel;
let videoTexture;
let THREE_ref;
let debugCanvas, debugCtx;
let shoeLen = 1;
let aspect = 1, planeW = 2, planeH = 2, lastVW = 0, lastVH = 0, focal = 1;
let upCam;                    // "arriba" (contra la gravedad) en ejes de la cámara
let gravityKnown = false;
let _m4, _p, _q, _side, _up2d;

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
        shoeLen = box.getSize(new THREE.Vector3()).z;

        // Materiales simplificados para iOS WebGL
        shoeModel.traverse(child => {
          if (child.isMesh) {
            const oldMat = child.material;
            // Reemplazar con MeshLambertMaterial simple para máxima compatibilidad
            child.material = new THREE_ref.MeshLambertMaterial({
              color: oldMat.color ?? 0xffffff,
              map:   oldMat.map   ?? null,
              depthTest:  true,
              depthWrite: true,
              side: THREE_ref.FrontSide,
            });
          }
        });

        // Jerarquía: shoeRoot (posición, orientación completa, escala) → shoeSide (espejo
        // izq/der) → GLB. La orientación se arma como base ortonormal (costado, arriba, punta) en
        // vez de ángulos de Euler: con Euler el giro en pantalla terminaba haciendo rodar al zapato.
        shoeSide = new THREE.Group();
        shoeSide.add(shoeModel);
        shoeRoot = new THREE.Group();
        shoeRoot.add(shoeSide);
        shoeRoot.visible = false;
        fgScene.add(shoeRoot);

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

// Orienta el zapato: +Z del modelo (punta) → fwd, +Y (arriba) → up, +X → up × fwd
function orientar(up, fwd) {
  _side.crossVectors(up, fwd);
  shoeRoot.quaternion.setFromRotationMatrix(_m4.makeBasis(_side, up, fwd));
}

// 3D: los rayos de la cámara por el talón y por la punta cortan un plano paralelo al piso (el piso
// sale de la gravedad) y el zapato se apoya en ese plano con su "arriba" contra la gravedad. La
// distancia al plano es arbitraria (1): en perspectiva, alejar el plano y agrandar el zapato en la
// misma proporción da la misma imagen. Talón y punta del zapato caen siempre sobre los keypoints;
// lo que cambia respecto del 2D es la inclinación y el escorzo cuando el teléfono no mira recto abajo.
function poner3D(h, t, k) {
  const P = _p.set(h.x, h.y, -focal), Q = _q.set(t.x, t.y, -focal);
  const dp = upCam.dot(P), dq = upCam.dot(Q);
  // rayo casi horizontal (≲6° bajo el horizonte) o hacia arriba: el plano queda lejísimos o detrás
  if (dp > -0.1 * P.length() || dq > -0.1 * Q.length()) return false;
  P.multiplyScalar(-1 / dp);
  Q.multiplyScalar(-1 / dq);
  shoeRoot.position.addVectors(P, Q).multiplyScalar(0.5);
  const fwd = Q.sub(P);                    // Q ya no se usa como punto
  const len = fwd.length();
  orientar(upCam, fwd.divideScalar(len));
  shoeRoot.scale.setScalar(k * SHOE_OVER_KP * len / shoeLen);
  activeCam = perspCam;
  return true;
}

// 2D: vista cenital plana con la cámara ortográfica (lo de antes; también si no hay piso visible)
function poner2D(h, t, k) {
  const len = Math.hypot(t.x - h.x, t.y - h.y);
  shoeRoot.position.set((h.x + t.x) / 2, (h.y + t.y) / 2, 1);
  orientar(_up2d, _q.set((t.x - h.x) / len, (t.y - h.y) / len, 0));
  shoeRoot.scale.setScalar(k * SHOE_OVER_KP * len / shoeLen);
  activeCam = orthoCam;
}

// Posicionar zapato con el talón y la punta del dedo (coordenadas normalizadas del frame)
function updateShoeTransform(footLandmarks, scaleFactor = 1) {
  if (!shoeRoot) return;

  if (!footLandmarks) {
    shoeRoot.visible = false;
    clearDebug();
    return;
  }
  syncLayout();

  const h = toWorld(footLandmarks.heel);
  const t = toWorld(footLandmarks.toe);
  if (Math.hypot(t.x - h.x, t.y - h.y) < 1e-4) return;
  const usar3D = MODO === '3d' || (MODO !== '2d' && gravityKnown);
  if (!(usar3D && poner3D(h, t, scaleFactor))) poner2D(h, t, scaleFactor);
  // El asset es un zapato izquierdo: para el pie derecho se espeja su contenedor
  shoeSide.scale.x = (footLandmarks.side === 'left') === SHOE_IS_LEFT ? 1 : -1;
  shoeRoot.visible = true;

  drawDebugDots(footLandmarks);
}

// Dibujar landmarks sobre el canvas de debug: grandes los que usa el zapato, chicos los 6
// keypoints crudos del modelo (tachados los que el ajuste de forma descartó)
const KP_COLORS = ['#ff3333', '#33ff33', '#3399ff', '#3399ff', '#ffcc00', '#33ff33'];

function drawDebugDots(footLandmarks) {
  if (!debugCtx || !debugCanvas) return;

  const W = window.innerWidth;
  const H = window.innerHeight;
  if (debugCanvas.width !== W || debugCanvas.height !== H) {
    debugCanvas.width  = W;
    debugCanvas.height = H;
  }
  debugCtx.clearRect(0, 0, W, H);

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

function clearDebug() {
  if (debugCtx && debugCanvas) {
    debugCtx.clearRect(0, 0, debugCanvas.width, debugCanvas.height);
  }
}

// no-op — stencil eliminado
function buildOccluder() {}
function updateMask() {}

function setShoeOpacity(value) {
  if (!shoeModel) return;
  shoeModel.traverse(child => {
    if (child.isMesh) {
      child.material.opacity     = value;
      child.material.transparent = value < 1;
    }
  });
}

function renderFrame() {
  if (!renderer) return;
  syncLayout();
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
  initRenderer, loadShoeGLB, buildOccluder, setGravityUp,
  updateShoeTransform, updateMask, renderFrame, setShoeOpacity,
};
