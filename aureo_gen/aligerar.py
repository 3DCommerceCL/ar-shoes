"""
La versión liviana de un modelo de Meshy para el visor de Jarvis, la realidad aumentada y el USDZ (Iga, 27-11-2026). Con
la calidad alta (Meshy 7.1, geometría 2K, PBR, texturas 4K, 300.000 triángulos) un mueble pesa 30 a 45 MB: demasiado
para abrirlo en el teléfono. Aquí queda en ~100.000 triángulos y texturas de 2048 px en JPEG, sin Draco (el visor de
Jarvis no carga decodificadores: su CSP no deja WebAssembly). El relieve (mapa de normales) y el PBR se conservan.

    blender -b --factory-startup --python aligerar.py -- <entrada.glb> <salida.glb> [--tris 100000] [--lado 2048]

Escribe una línea «[aligerar] {json}» con lo que hizo. La escala y la posición no se tocan.
"""
import json
import sys
from pathlib import Path

import bpy

args = sys.argv[sys.argv.index("--") + 1:]
entrada, salida = args[0], args[1]
TRIS = int(args[args.index("--tris") + 1]) if "--tris" in args else 100_000
LADO = int(args[args.index("--lado") + 1]) if "--lado" in args else 2048

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=entrada)
mallas = [o for o in bpy.data.objects if o.type == "MESH"]


def triangulos():
    n = 0
    for o in mallas:
        o.data.calc_loop_triangles()
        n += len(o.data.loop_triangles)
    return n


antes = triangulos()
if antes > TRIS * 1.1:
    razon = TRIS / antes
    for o in mallas:
        bpy.context.view_layer.objects.active = o
        mod = o.modifiers.new("aligerar", "DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.ratio = razon
        mod.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=mod.name)
despues = triangulos()

texturas = []
for img in bpy.data.images:
    if img.size[0] > LADO or img.size[1] > LADO:
        k = LADO / max(img.size[0], img.size[1])
        img.scale(max(1, round(img.size[0] * k)), max(1, round(img.size[1] * k)))
    texturas.append(f"{img.size[0]}x{img.size[1]}")

bpy.ops.export_scene.gltf(filepath=salida, export_format="GLB", export_image_format="JPEG", export_image_quality=88,
                          export_apply=True, export_animations=False, export_draco_mesh_compression_enable=False)
print("[aligerar] " + json.dumps({"tris_antes": antes, "tris": despues, "texturas": texturas,
                                   "bytes": Path(salida).stat().st_size}))
