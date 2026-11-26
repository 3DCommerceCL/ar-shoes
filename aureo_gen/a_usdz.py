"""GLB → USDZ para AR Quick Look (iPhone y iPad), dentro de Blender.

    blender -b --factory-startup --python a_usdz.py -- modelo.glb modelo.usdz [--animar] [--nombre "Velador"]

Sirve para cualquier GLB: un mueble del generador, una pieza de la biblioteca o uno importado.

- El USDZ queda «Y arriba» y en metros, como lo leen Quick Look y RealityKit (Blender trabaja con Z arriba).
- Sin --animar queda cerrado y quieto: Quick Look reproduce sola, en bucle, toda la línea de tiempo, y un mueble
  abriendo todas sus puertas a la vez no ayuda a verlo en la pieza. Con --animar va la línea de tiempo completa.
- Texturas dentro del archivo, a 2048 px como máximo, con «preview surface», que es el material que Quick Look sabe
  mostrar (los mismos ajustes del generador de Aureo, que ya funcionan en iPhone).
- Después lo vuelve a abrir con la biblioteca USD que trae Blender y compara la caja con la del GLB: si no calza en
  medidas, en eje vertical o en metros, falla en vez de entregar un modelo que en el teléfono se vería mal.

Imprime una línea «[usdz] {json}» con lo medido.
"""
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if len(argv) < 2:
    raise SystemExit("uso: a_usdz.py -- entrada.glb salida.usdz [--animar] [--nombre N]")
GLB, USDZ = Path(argv[0]).resolve(), Path(argv[1]).resolve()
ANIMAR = "--animar" in argv
NOMBRE = argv[argv.index("--nombre") + 1] if "--nombre" in argv and argv.index("--nombre") + 1 < len(argv) else GLB.stem

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(GLB))
escena = bpy.context.scene

# lo que no es el producto no viaja (el importador puede traer cámaras o luces del archivo)
for o in [o for o in bpy.data.objects if o.type in ("CAMERA", "LIGHT")]:
    bpy.data.objects.remove(o, do_unlink=True)

acciones = [o for o in bpy.data.objects if o.animation_data and o.animation_data.action]
if ANIMAR and acciones:
    # el importador deja cada clip en su objeto; la línea de tiempo cubre el más largo
    fin = max(int(o.animation_data.action.frame_range[1]) for o in acciones)
    escena.frame_start, escena.frame_end = 0, max(1, fin)
escena.frame_set(0)                                   # cuadro 0 = todo cerrado (así se construyen los clips)
if not ANIMAR:
    bpy.context.view_layer.update()
    for o in acciones:                                # se fija la pose cerrada y se quita el clip
        mw = o.matrix_world.copy()
        o.animation_data.action = None
        o.matrix_world = mw
    bpy.context.view_layer.update()

mallas = [o for o in bpy.data.objects if o.type == "MESH"]
if not mallas:
    raise SystemExit("[usdz] el GLB no tiene mallas")
pts = [o.matrix_world @ Vector(c) for o in mallas for c in o.bound_box]
lo = [min(p[i] for p in pts) for i in range(3)]
hi = [max(p[i] for p in pts) for i in range(3)]
# Blender (Z arriba): ancho X, fondo Y, alto Z
glb_m = {"ancho": hi[0] - lo[0], "fondo": hi[1] - lo[1], "alto": hi[2] - lo[2]}

USDZ.parent.mkdir(parents=True, exist_ok=True)
if USDZ.exists():
    USDZ.unlink()
bpy.ops.wm.usd_export(
    filepath=str(USDZ), check_existing=False, export_animation=ANIMAR, export_materials=True, generate_preview_surface=True,
    export_textures_mode="NEW", overwrite_textures=True, relative_paths=False, usdz_downscale_size="2048",
    evaluation_mode="RENDER", convert_orientation=True, export_global_forward_selection="NEGATIVE_Z",
    export_global_up_selection="Y", convert_scene_units="METERS", export_lights=False, export_cameras=False,
    convert_world_material=False, triangulate_meshes=True, export_custom_properties=False, export_hair=False,
    accessibility_label=NOMBRE[:120])
if not USDZ.exists() or USDZ.stat().st_size < 200:
    raise SystemExit("[usdz] Blender no escribió el USDZ")

# ---- comprobación con la biblioteca USD de Blender ----
from pxr import Usd, UsdGeom  # noqa: E402

etapa = Usd.Stage.Open(str(USDZ))
arriba = UsdGeom.GetStageUpAxis(etapa)
metros = UsdGeom.GetStageMetersPerUnit(etapa)
cache = UsdGeom.BBoxCache(Usd.TimeCode.Default(), [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
caja = cache.ComputeWorldBound(etapa.GetPseudoRoot()).ComputeAlignedRange()
tam = caja.GetSize()
usd_m = {"ancho": tam[0] * metros, "alto": tam[1] * metros, "fondo": tam[2] * metros}   # USD con Y arriba
texturas = 0
import zipfile  # noqa: E402
with zipfile.ZipFile(USDZ) as z:
    nombres = z.namelist()
    texturas = sum(1 for n in nombres if n.lower().endswith((".png", ".jpg", ".jpeg")))
    comprimidos = [i.filename for i in z.infolist() if i.compress_type != zipfile.ZIP_STORED]

problemas = []
if arriba != UsdGeom.Tokens.y:
    problemas.append(f"el eje vertical quedó {arriba}, no Y")
if abs(metros - 1.0) > 1e-6:
    problemas.append(f"unidades {metros} m, no metros")
for k in ("ancho", "fondo", "alto"):
    if abs(usd_m[k] - glb_m[k]) > max(0.005, glb_m[k] * 0.01):
        problemas.append(f"{k}: GLB {glb_m[k]*100:.1f} cm, USDZ {usd_m[k]*100:.1f} cm")
if not nombres or not nombres[0].endswith((".usdc", ".usda", ".usd")):
    problemas.append("el primer archivo del paquete no es la escena USD")
if comprimidos:
    problemas.append("el paquete trae archivos comprimidos (Quick Look los pide guardados tal cual)")

informe = {"ok": not problemas, "problemas": problemas, "bytes": USDZ.stat().st_size, "animado": ANIMAR and bool(acciones),
           "texturas": texturas, "medidas_cm": {k: round(v * 100, 1) for k, v in usd_m.items()},
           "glb_cm": {k: round(v * 100, 1) for k, v in glb_m.items()}}
print("[usdz] " + json.dumps(informe, ensure_ascii=False), flush=True)
if problemas:
    raise SystemExit(1)
