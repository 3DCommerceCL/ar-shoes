// Three.js — render del GLB sobre el feed de cámara (sin stencil por ahora)

// models/shoe_web.glb (mocasín de Sketchfab), medido desde sus vértices: la punta apunta a +Z,
// arriba es +Y y es un zapato IZQUIERDO. La escala sale de su largo real, no de una constante.
const SHOE_IS_LEFT = true;
// Largo del zapato respecto de la distancia talón→punta del dedo entre keypoints. En el pie del
// rig, el zapato sobresale ~0.5 cm detrás del talón y ~1.5 cm delante de la punta.
const SHOE_OVER_KP = 1.13;

let renderer, scene, camera;
let canvasEl, videoSrc;
let videoMesh, shoeRoot, shoeSide, shoeModel;
let videoTexture;
let THREE_ref;
let debugCanvas, debugCtx;
let shoeLen = 1;
let aspect = 1, planeW = 2, planeH = 2, lastVW = 0, lastVH = 0;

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
  renderer.autoClear = true;

  scene  = new THREE.Scene();
  camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, 100);
  camera.position.z = 5;

  // Fondo: feed de cámara en un plano en z=0 (layout() le da el tamaño)
  videoTexture = new THREE.VideoTexture(videoEl);
  videoTexture.colorSpace = THREE.SRGBColorSpace;
  const bgGeo = new THREE.PlaneGeometry(2, 2);
  const bgMat = new THREE.MeshBasicMaterial({ map: videoTexture });
  videoMesh   = new THREE.Mesh(bgGeo, bgMat);
  videoMesh.position.z = 0;
  videoMesh.renderOrder = 0;
  scene.add(videoMesh);

  // Luces
  const ambLight = new THREE.AmbientLight(0xffffff, 1.0);
  const dirLight = new THREE.DirectionalLight(0xffffff, 1.5);
  dirLight.position.set(1, 2, 3);
  scene.add(ambLight, dirLight);

  // Canvas 2D para debug de landmarks — solo con ?debug=1 en producción
  if (new URLSearchParams(location.search).get('debug') === '1') {
    debugCanvas = document.createElement('canvas');
    debugCanvas.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:5';
    document.body.appendChild(debugCanvas);
    debugCtx = debugCanvas.getContext('2d');
  }

  layout();
  window.addEventListener('resize', () => onResize(canvas));

  return { renderer, scene, camera };
}

// Cámara isótropa (una unidad mide lo mismo en x que en y; con el frustum cuadrado de antes el
// zapato se estiraba en vertical en un teléfono) y video en modo "cover": llena la pantalla sin
// deformarse. Landmarks, zapato y puntos de debug pasan todos por la misma cuenta (toWorld).
function layout() {
  aspect = (canvasEl.clientWidth || 1) / (canvasEl.clientHeight || 1);
  camera.left = -aspect; camera.right = aspect; camera.top = 1; camera.bottom = -1;
  camera.updateProjectionMatrix();
  lastVW = videoSrc.videoWidth || 0;
  lastVH = videoSrc.videoHeight || 0;
  const va = lastVW && lastVH ? lastVW / lastVH : aspect;
  if (va > aspect) { planeH = 2; planeW = 2 * va; } else { planeW = 2 * aspect; planeH = 2 * aspect / va; }
  videoMesh.scale.set(planeW / 2, planeH / 2, 1);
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

        // Jerarquía: shoeRoot (posición, giro en pantalla, escala) → base (orientación fija:
        // arriba del zapato hacia la cámara, punta hacia +X) → shoeSide (espejo izq/der) → GLB.
        // El giro en pantalla tiene que ir AFUERA de la orientación base: aplicado adentro, en
        // los ejes del propio modelo, el ángulo del pie hacía rodar al zapato sobre su largo.
        shoeSide = new THREE.Group();
        shoeSide.add(shoeModel);
        const base = new THREE.Group();
        base.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(
          new THREE.Vector3(0, 1, 0),   // +X del modelo (costado) → +Y de pantalla
          new THREE.Vector3(0, 0, 1),   // +Y del modelo (arriba)  → hacia la cámara
          new THREE.Vector3(1, 0, 0),   // +Z del modelo (punta)   → +X de pantalla
        ));
        base.add(shoeSide);
        shoeRoot = new THREE.Group();
        shoeRoot.add(base);
        shoeRoot.renderOrder = 2;
        shoeRoot.visible     = false;
        scene.add(shoeRoot);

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

// Posicionar zapato usando landmarks 2D: el talón y la punta del dedo fijan centro, giro y escala
function updateShoeTransform(footLandmarks, scaleFactor = 1) {
  if (!shoeRoot) return;

  if (!footLandmarks) {
    shoeRoot.visible = false;
    clearDebug();
    return;
  }
  syncLayout();

  shoeRoot.visible = true;

  const h = toWorld(footLandmarks.heel);
  const t = toWorld(footLandmarks.toe);
  const footLen = Math.hypot(t.x - h.x, t.y - h.y);

  shoeRoot.position.set((h.x + t.x) / 2, (h.y + t.y) / 2, 1);
  shoeRoot.rotation.set(0, 0, Math.atan2(t.y - h.y, t.x - h.x));
  shoeRoot.scale.setScalar(scaleFactor * SHOE_OVER_KP * footLen / shoeLen);
  // El asset es un zapato izquierdo: para el pie derecho se espeja su contenedor
  shoeSide.scale.x = (footLandmarks.side === 'left') === SHOE_IS_LEFT ? 1 : -1;

  // Dibujar puntos de debug
  drawDebugDots(footLandmarks);
}

// Dibujar landmarks sobre el canvas de debug: grandes los que usa el zapato, chicos los 6
// keypoints crudos del modelo (tachados los que el ajuste de forma descartó)
const KP_COLORS = ['#ff3333', '#33ff33', '#3399ff', '#3399ff', '#ffcc00', '#33ff33'];

function drawDebugDots(footLandmarks) {
  if (!debugCtx || !debugCanvas) return;

  const W = window.innerWidth;
  const H = window.innerHeight;
  debugCanvas.width  = W;
  debugCanvas.height = H;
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
  renderer.render(scene, camera);
}

function onResize(canvas) {
  renderer.setSize(canvas.clientWidth, canvas.clientHeight);
  layout();
}

export {
  initRenderer, loadShoeGLB, buildOccluder,
  updateShoeTransform, updateMask, renderFrame, setShoeOpacity,
};
