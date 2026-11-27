"""
La versión liviana de un modelo de Meshy para el visor de Jarvis, la realidad aumentada y el USDZ (Iga, 27-11-2026). Con
la calidad alta (Meshy 7.1, geometría 2K, PBR, texturas 4K, 300.000 triángulos) un mueble pesa 30 a 45 MB: demasiado
para abrirlo en el teléfono. Aquí queda en ~100.000 triángulos y texturas de 2048 px en JPEG, sin Draco (el visor de
Jarvis no carga decodificadores: su CSP no deja WebAssembly). El relieve (mapa de normales) y el PBR se conservan.

    blender -b --factory-startup --python aligerar.py -- <entrada.glb> <salida.glb> [--tris 100000] [--lado 2048]

Escribe una línea «[aligerar] {json}» con lo que hizo. La escala y la posición no se tocan.

Además rehornea la piel en un mapa UV nuevo con separación entre los recortes (--sin-margen lo apaga). La piel de Meshy
viene como un mosaico de recortes pegados unos a otros (el cuero café junto a la madera clara): al verla de lejos o en
ángulo, el visor mezcla el color del recorte vecino y salen rayas claras sobre el tapiz (el Banco N, Iga 27-11). Con
recortes separados y los bordes rellenos con el color de su propio recorte, no hay de dónde mezclar.
"""
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np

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

def empacar(o, capa, margen):
    """Los recortes del mapa UV `capa` reacomodados en filas dentro del cuadro, todos a la misma escala, con `margen` de
    separación (en unidades UV). Se hace a mano: el empaque de Blender (uv.pack_islands) en segundo plano deja la malla en
    un estado en que el horneado no escribe nada (probado el 27-11). -> True si cupo."""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    uv = bm.loops.layers.uv[capa]
    bm.faces.ensure_lookup_table()
    padre = list(range(len(bm.faces)))

    def raiz(i):
        while padre[i] != i:
            padre[i] = padre[padre[i]]
            i = padre[i]
        return i

    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        f1, f2 = e.link_faces
        uv1 = {l.vert.index: l[uv].uv for l in f1.loops if l.vert in e.verts}
        if all((uv1[l.vert.index] - l[uv].uv).length < 1e-5 for l in f2.loops if l.vert in e.verts):
            a, b = raiz(f1.index), raiz(f2.index)
            if a != b:
                padre[a] = b
    islas = {}
    for f in bm.faces:
        islas.setdefault(raiz(f.index), []).append(f)
    cajas = []
    for caras in islas.values():
        us = [l[uv].uv for f in caras for l in f.loops]
        x0, y0 = min(u.x for u in us), min(u.y for u in us)
        cajas.append([caras, x0, y0, max(u.x for u in us) - x0, max(u.y for u in us) - y0])
    cajas.sort(key=lambda c: -c[4])

    def acomodar(k):
        """Filas de izquierda a derecha con escala k; -> las posiciones, o None si no cabe."""
        pos, x, y, alto = [], margen, margen, 0.0
        for _, _, _, w, h in cajas:
            w, h = w * k, h * k
            if x + w + margen > 1:
                x, y, alto = margen, y + alto + margen, 0.0
            if y + h + margen > 1 or w + 2 * margen > 1:
                return None
            pos.append((x, y))
            x += w + margen
            alto = max(alto, h)
        return pos

    lo, hi = 0.05, 4.0
    for _ in range(30):                          # la escala más grande que cabe
        medio = (lo + hi) / 2
        lo, hi = (medio, hi) if acomodar(medio) else (lo, medio)
    pos = acomodar(lo)
    if not pos:
        bm.free()
        return False
    for (caras, x0, y0, _, _), (px, py) in zip(cajas, pos):
        for f in caras:
            for l in f.loops:
                u = l[uv].uv
                l[uv].uv = ((u.x - x0) * lo + px, (u.y - y0) * lo + py)
    bm.to_mesh(o.data)
    bm.free()
    print(f"[aligerar] {len(cajas)} recortes reacomodados a escala {lo:.3f}", flush=True)
    return True


def rehornear(o):
    """La piel del objeto en un mapa UV nuevo (proyección inteligente con margen) y horneada a LADO: color, aspereza, metal
    y relieve. -> True si se hizo (un objeto sin material con texturas queda como estaba)."""
    mat = o.active_material
    if mat is None or not mat.use_nodes or not o.data.uv_layers:
        return False
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None or not bsdf.inputs["Base Color"].is_linked:
        return False
    viejo = o.data.uv_layers[0].name
    # cada textura lee el mapa de Meshy, explícito: al agregar el mapa nuevo, el activo cambia
    for n in [n for n in nt.nodes if n.type == "TEX_IMAGE"]:
        if not n.inputs["Vector"].is_linked:
            u = nt.nodes.new("ShaderNodeUVMap")
            u.uv_map = viejo
            nt.links.new(u.outputs["UV"], n.inputs["Vector"])
    for n in nt.nodes:
        if n.type == "NORMAL_MAP":
            n.uv_map = viejo
    # los mismos recortes de Meshy (copia de su mapa), reacomodados con separación entre ellos. Una proyección nueva no
    # sirve: en una malla escaneada salen miles de recortes diminutos y la piel queda borrosa y con huecos negros
    nuevo = o.data.uv_layers.new(name="UVHorneado", do_init=True)
    o.data.uv_layers.active = nuevo
    for x in bpy.context.scene.objects:
        x.select_set(False)
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    if not empacar(o, "UVHorneado", margen=6 / LADO):
        o.data.uv_layers.remove(o.data.uv_layers["UVHorneado"])
        return False
    o.data.uv_layers.active = o.data.uv_layers["UVHorneado"]

    esc = bpy.context.scene
    esc.render.engine = "CYCLES"
    esc.cycles.device = "CPU"
    esc.cycles.samples = 4
    esc.render.bake.margin = 16
    esc.render.bake.margin_type = "EXTEND"
    esc.render.bake.use_selected_to_active = False
    salida_mat = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")
    superficie = salida_mat.inputs["Surface"].links[0].from_socket if salida_mat.inputs["Surface"].is_linked else bsdf.outputs["BSDF"]

    def imagen(nombre, color):
        i = bpy.data.images.new(nombre, LADO, LADO, alpha=False)
        i.colorspace_settings.name = "sRGB" if color else "Non-Color"
        return i

    def hornear(tipo, img, emision=None):
        destino = nt.nodes.new("ShaderNodeTexImage")
        destino.image = img
        for n in nt.nodes:
            n.select = False
        destino.select = True
        nt.nodes.active = destino
        em = None
        if emision is not None:
            em = nt.nodes.new("ShaderNodeEmission")
            if isinstance(emision, float):
                em.inputs["Color"].default_value = (emision, emision, emision, 1)
            else:
                nt.links.new(emision, em.inputs["Color"])
            nt.links.new(em.outputs["Emission"], salida_mat.inputs["Surface"])
        bpy.ops.object.bake(type=tipo, **({"normal_space": "TANGENT"} if tipo == "NORMAL" else {}))
        if em is not None:
            nt.nodes.remove(em)
            nt.links.new(superficie, salida_mat.inputs["Surface"])
        nt.nodes.remove(destino)

    origen = lambda nombre: bsdf.inputs[nombre].links[0].from_socket if bsdf.inputs[nombre].is_linked else float(bsdf.inputs[nombre].default_value)
    i_col, i_asp, i_met = imagen("color_horneado", True), imagen("aspereza_horneada", False), imagen("metal_horneado", False)
    hornear("EMIT", i_col, bsdf.inputs["Base Color"].links[0].from_socket)
    hornear("ROUGHNESS", i_asp)
    hornear("EMIT", i_met, origen("Metallic"))
    i_nor = None
    if bsdf.inputs["Normal"].is_linked:
        i_nor = imagen("normal_horneada", False)
        hornear("NORMAL", i_nor)
    mr = np.ones((LADO, LADO, 4), dtype=np.float32)
    mr[..., 1] = np.array(i_asp.pixels[:], dtype=np.float32).reshape(LADO, LADO, 4)[..., 0]
    mr[..., 2] = np.array(i_met.pixels[:], dtype=np.float32).reshape(LADO, LADO, 4)[..., 0]
    i_mr = imagen("metal_aspereza_horneada", False)
    i_mr.pixels[:] = mr.ravel()

    # el material de nuevo, con las imágenes horneadas en el mapa nuevo, y sin el mapa de Meshy
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(b.outputs["BSDF"], out.inputs["Surface"])

    def tex(img):
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = img
        return t

    nt.links.new(tex(i_col).outputs["Color"], b.inputs["Base Color"])
    sep = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(tex(i_mr).outputs["Color"], sep.inputs["Color"])
    nt.links.new(sep.outputs["Green"], b.inputs["Roughness"])
    nt.links.new(sep.outputs["Blue"], b.inputs["Metallic"])
    if i_nor is not None:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.uv_map = "UVHorneado"     # por nombre: la referencia al mapa no sobrevive al modo edición
        nt.links.new(tex(i_nor).outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    o.data.uv_layers.remove(o.data.uv_layers[viejo])
    for i in (i_col, i_mr) + ((i_nor,) if i_nor else ()):
        i.pack()
    return True


con_margen = False
if "--sin-margen" not in args:
    con_margen = any([rehornear(o) for o in mallas])

texturas = []
for img in bpy.data.images:
    if img.users == 0:
        continue
    if img.size[0] > LADO or img.size[1] > LADO:
        k = LADO / max(img.size[0], img.size[1])
        img.scale(max(1, round(img.size[0] * k)), max(1, round(img.size[1] * k)))
    texturas.append(f"{img.size[0]}x{img.size[1]}")

bpy.ops.export_scene.gltf(filepath=salida, export_format="GLB", export_image_format="JPEG", export_image_quality=88,
                          export_apply=True, export_animations=False, export_draco_mesh_compression_enable=False)
print("[aligerar] " + json.dumps({"tris_antes": antes, "tris": despues, "texturas": texturas, "margen": con_margen,
                                   "bytes": Path(salida).stat().st_size}))
