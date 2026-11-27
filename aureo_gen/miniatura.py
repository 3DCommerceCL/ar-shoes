"""
La miniatura de un modelo de la biblioteca, hecha con Blender en el servidor (Iga, 26-11-2026: las piezas de Meshy que
entraban solas a la biblioteca salían sin imagen, porque la miniatura la sacaba el navegador solo al guardar a mano).

    blender -b --factory-startup --python miniatura.py -- <modelo.glb> <miniatura.jpg>

De frente y un poco de lado y desde arriba, sobre gris claro, con Cycles en CPU (sin GPU en el servidor) y la vista
«Standard» (AgX, la de Blender 5, deslava los colores). La cámara se ajusta al tamaño del modelo, también a uno de 2 cm:
con el recorte de cerca de Blender (10 cm) una manilla quedaba fuera de cuadro.
"""
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

glb, salida = sys.argv[sys.argv.index("--") + 1:][:2]
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
esc = bpy.context.scene
esc.frame_set(0)
mallas = [o for o in bpy.data.objects if o.type == "MESH"]
if not mallas:
    sys.exit("sin mallas")
bpy.context.view_layer.update()
pts = [o.matrix_world @ Vector(c) for o in mallas for c in o.bound_box]
lo = Vector([min(p[i] for p in pts) for i in range(3)])
hi = Vector([max(p[i] for p in pts) for i in range(3)])
centro, radio = (lo + hi) / 2, max((hi - lo).length / 2, 0.005)

esc.render.engine = "CYCLES"
esc.cycles.device = "CPU"
esc.cycles.samples = 32
esc.cycles.use_denoising = True
esc.render.resolution_x = esc.render.resolution_y = 480
esc.render.film_transparent = False
esc.view_settings.view_transform = "Standard"
esc.render.image_settings.file_format = "JPEG"
esc.render.image_settings.quality = 88
mundo = bpy.data.worlds.new("fondo")
esc.world = mundo
mundo.use_nodes = True
mundo.node_tree.nodes["Background"].inputs[0].default_value = (0.86, 0.87, 0.89, 1)
mundo.node_tree.nodes["Background"].inputs[1].default_value = 0.8
sol = bpy.data.objects.new("sol", bpy.data.lights.new("sol", "SUN"))
sol.data.energy = 2.0
sol.rotation_euler = (math.radians(50), 0, math.radians(-30))
esc.collection.objects.link(sol)

cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
cam.data.lens = 50
esc.collection.objects.link(cam)
esc.camera = cam
az, el = math.radians(-30), math.radians(18)
dist = radio / math.sin(math.radians(17)) * 1.08
cam.data.clip_start = dist * 0.01
cam.data.clip_end = dist * 10
cam.location = centro + Vector((-dist * math.cos(el) * math.sin(az), -dist * math.cos(el) * math.cos(az), dist * math.sin(el)))
cam.rotation_euler = (centro - cam.location).to_track_quat("-Z", "Y").to_euler()

bpy.ops.render.render()
bpy.data.images["Render Result"].save_render(filepath=str(Path(salida)))
print("[miniatura] ok", salida)
