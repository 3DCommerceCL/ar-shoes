"""
Tapiz (decisión 042): lo que hace que una tela parezca tela en el GLB. Corre dentro de Blender; lo usa construir.py.

1. Forma blanda (cojin_blando, panel_blando): la superficie de una caja en grilla llevada a una caja de cantos redondos,
   con cada cara abombada, arrugas suaves de ruido y un ribete en las costuras. Va en todo «cojin» (de cualquier
   material) y en los paneles de tela (la base o el respaldo tapizados).
2. Brillo de borde de las fibras (sheen, KHR_materials_sheen en el GLB): lo que hace ver el terciopelo como terciopelo.
3. La trama de una tela escaneada de la biblioteca (telas.py): relieve (mapa de normales), aspereza y variación de tono.
   La trama es gris y el color del plan va como factor (textura × color), así una trama sirve para cualquier color. Se
   proyecta en coordenadas de mundo con la medida real de la muestra, para que no se estire con el tamaño de la pieza.
4. Sombras de contacto: oclusión horneada con Cycles en un atlas, por un segundo mapa UV («sombras»); en el GLB va como
   occlusionTexture y three.js la aplica a la luz ambiente.

Lo que no sabe hacer Quick Look (el USDZ del iPhone): el brillo de borde. El resto llega igual.
"""
import math
import time

import bmesh
import bpy
import numpy as np
from mathutils import Vector, noise

import blender_util as bu
import telas

ASPEREZA_TELA = 0.92          # sin trama (no debería pasar: la biblioteca viene con el servicio)
# Las sombras horneadas se aclaran y se difuminan (pedido del 26-11: «muy negras», y los ribetes y bordes chicos
# marcaban demasiado). FUERZA: cuánto de la oscuridad queda (0,5 = lo más oscuro llega a gris medio, no a negro).
# DIFUMINADO: en píxeles del atlas de 1024; una ranura fina pierde fuerza y la sombra grande entre cojines se mantiene.
SOMBRA_FUERZA = 0.5
SOMBRA_DIFUMINADO = 2.5


def _lineal(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_lineal(h):
    h = (h or "#cccccc").lstrip("#")
    if len(h) != 6:
        h = "cccccc"
    return tuple(_lineal(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))


def _imagen(ruta, no_color=False):
    img = bpy.data.images.load(str(ruta), check_existing=True)
    if no_color:
        img.colorspace_settings.name = "Non-Color"
    return img


# ---------------- material ----------------
def material(nombre, color_hex, tejido=None):
    """El material de una tela: la trama del tejido (o la de por defecto) teñida con el color, relieve, aspereza y brillo
    de borde. Devuelve (material, datos del tejido usado)."""
    lin = hex_lineal(color_hex)
    t = telas.elegir(tejido)
    m = bpy.data.materials.new(nombre)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*lin, 1)
    b.inputs["Metallic"].default_value = 0.0
    b.inputs["Roughness"].default_value = ASPEREZA_TELA
    fuerza = t["brillo"] if t else 0.6
    # el brillo de las fibras es del color de la tela, más claro
    b.inputs["Sheen Weight"].default_value = 1.0
    b.inputs["Sheen Tint"].default_value = (*[min(1.0, (0.5 * c + 0.5 * c ** 0.5) * fuerza) for c in lin], 1)
    b.inputs["Sheen Roughness"].default_value = t["brillo_aspereza"] if t else 0.5
    if not t:
        return m, None
    d = t["carpeta"]
    gris = t.get("gris", 0.8)
    uvn = nt.nodes.new("ShaderNodeUVMap")
    uvn.uv_map = "UVMap"
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = _imagen(d / "trama.jpg")
    nt.links.new(uvn.outputs["UV"], tex.inputs["Vector"])
    mix = nt.nodes.new("ShaderNodeMix")                     # trama × color: en el GLB, baseColorTexture × baseColorFactor
    mix.data_type, mix.blend_type = "RGBA", "MULTIPLY"
    mix.inputs["Factor"].default_value = 1.0
    a_col = next(s for s in mix.inputs if s.name == "A" and s.type == "RGBA")
    b_col = next(s for s in mix.inputs if s.name == "B" and s.type == "RGBA")
    b_col.default_value = (*[min(1.0, c / gris) for c in lin], 1)
    nt.links.new(tex.outputs["Color"], a_col)
    nt.links.new(next(s for s in mix.outputs if s.type == "RGBA"), b.inputs["Base Color"])
    nor = nt.nodes.new("ShaderNodeTexImage")
    nor.image = _imagen(d / "normal.jpg", no_color=True)
    nt.links.new(uvn.outputs["UV"], nor.inputs["Vector"])
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.inputs["Strength"].default_value = 1.0
    nt.links.new(nor.outputs["Color"], nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], b.inputs["Normal"])
    ru = nt.nodes.new("ShaderNodeTexImage")
    ru.image = _imagen(d / "aspereza.jpg", no_color=True)
    nt.links.new(uvn.outputs["UV"], ru.inputs["Vector"])
    sep = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(ru.outputs["Color"], sep.inputs["Color"])
    nt.links.new(sep.outputs["Green"], b.inputs["Roughness"])
    m["tejido"] = t["id"]
    m["muestra_m"] = [t["mm"][0] / 1000, t["mm"][1] / 1000]
    return m, t


# ---------------- forma blanda ----------------
def _ejes(h, r, paso, m):
    """Coordenadas de la grilla en un eje de -h a h: m pasos en cada zona redondeada y pasos de ~paso en el medio."""
    medio = max(1, round(2 * (h - r) / paso))
    return ([-h + r * i / m for i in range(m)] + [-(h - r) + 2 * (h - r) * j / medio for j in range(medio + 1)] +
            [h - r + r * i / m for i in range(1, m + 1)])


def caja_blanda(nombre, x, y, z, mat, r, abombado=0.035, arrugas=0.0025, ribete=0.0, paso=0.05, m=4, asentado=True):
    """Caja tapizada: la superficie de una caja en grilla, llevada a una caja de cantos redondos (radio r), con cada cara
    abombada (abombado × su lado menor, hasta 0,3 × su grosor) y arrugas suaves de ruido. Con ribete (radio en m), un
    cordón en las dos costuras que rodean las caras del lado más delgado (arriba y abajo en un asiento; adelante y atrás
    en un respaldo). La cara de abajo no se abomba (asentado): descansa sobre la base."""
    (x0, x1), (y0, y1), (z0, z1) = x, y, z
    C = Vector(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    H = Vector(((x1 - x0) / 2, (y1 - y0) / 2, (z1 - z0) / 2))
    r = max(1e-4, min(r, 0.9 * min(H)))
    E = [_ejes(H[i], r, paso, m) for i in range(3)]
    N = [len(e) - 1 for e in E]
    A = {}
    for ax in range(3):
        o1, o2 = [i for i in range(3) if i != ax]
        A[(ax, 1)] = A[(ax, -1)] = min(abombado * 2 * min(H[o1], H[o2]), 0.3 * 2 * H[ax])
    if asentado:
        A[(2, -1)] = 0.0

    def deformar(s):
        c = Vector([max(-(H[i] - r), min(H[i] - r, s[i])) for i in range(3)])
        n = (s - c).normalized()
        p = c + n * r
        b = 0.0
        for ax in range(3):
            if abs(abs(s[ax]) - H[ax]) < 1e-9:
                o1, o2 = [i for i in range(3) if i != ax]
                u, v = s[o1] / H[o1], s[o2] / H[o2]
                b = A[(ax, 1 if s[ax] > 0 else -1)] * max(0.0, 1 - u * u) ** 1.3 * max(0.0, 1 - v * v) ** 1.3
                break
        w = C + p
        a = arrugas * (noise.noise(w * 8.0) + 0.45 * noise.noise(w * 21.0 + Vector((3.1, 1.7, 5.3))))
        return p + n * (b + a), n

    bm = bmesh.new()
    V = {}

    def vert(ijk):
        if ijk not in V:
            V[ijk] = bm.verts.new(deformar(Vector((E[0][ijk[0]], E[1][ijk[1]], E[2][ijk[2]])))[0] + C)
        return V[ijk]

    def indice(ax, lado, o1, a, o2, b):
        k = [0, 0, 0]
        k[ax], k[o1], k[o2] = lado, a, b
        return tuple(k)

    for ax in range(3):
        o1, o2 = [i for i in range(3) if i != ax]
        for lado in (0, N[ax]):
            for a in range(N[o1]):
                for b in range(N[o2]):
                    f = bm.faces.new([vert(indice(ax, lado, o1, a, o2, b)), vert(indice(ax, lado, o1, a + 1, o2, b)),
                                      vert(indice(ax, lado, o1, a + 1, o2, b + 1)), vert(indice(ax, lado, o1, a, o2, b + 1))])
                    f.smooth = True
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(nombre)
    bm.to_mesh(me)
    bm.free()
    me.uv_layers.new(name="UVMap")
    me.materials.append(mat)
    o = bpy.data.objects.new(nombre, me)
    bpy.context.scene.collection.objects.link(o)
    if not ribete:
        return o
    t = min(range(3), key=lambda i: H[i])
    o1, o2 = [i for i in range(3) if i != t]
    partes = [o]
    for lado in (0, N[t]):
        borde = ([(a, 0) for a in range(N[o1])] + [(N[o1], b) for b in range(N[o2])] +
                 [(a, N[o2]) for a in range(N[o1], 0, -1)] + [(0, b) for b in range(N[o2], 0, -1)])
        puntos = []
        for a, b in borde:
            ijk = indice(t, lado, o1, a, o2, b)
            p, n = deformar(Vector((E[0][ijk[0]], E[1][ijk[1]], E[2][ijk[2]])))
            puntos.append(C + p - n * ribete * 0.5)       # medio hundido: la ranura junto al ribete es menos honda
        partes.append(_cordon(f"{nombre}_ribete", puntos, ribete, mat))
    return bu.unir(nombre, partes)


def _cordon(nombre, puntos, radio, mat):
    cu = bpy.data.curves.new(nombre, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = radio
    cu.bevel_resolution = 1
    sp = cu.splines.new("POLY")
    sp.points.add(len(puntos) - 1)
    for pt, q in zip(sp.points, puntos):
        pt.co = (q.x, q.y, q.z, 1)
    sp.use_cyclic_u = True
    o = bpy.data.objects.new(nombre, cu)
    bpy.context.scene.collection.objects.link(o)
    o.data.materials.append(mat)
    bu.seleccionar([o])
    bpy.ops.object.convert(target="MESH")
    o = bpy.context.active_object
    for pl in o.data.polygons:
        pl.use_smooth = True
    if "UVMap" not in o.data.uv_layers:
        o.data.uv_layers.new(name="UVMap")
    return o


def cojin_blando(nombre, x, y, z, mat):
    d = min(x[1] - x[0], y[1] - y[0], z[1] - z[0])
    return caja_blanda(nombre, x, y, z, mat, r=min(0.3 * d, 0.05), abombado=0.035, arrugas=0.0025, ribete=0.005)


def panel_blando(nombre, x, y, z, mat):
    """Una base o un respaldo tapizado: cantos redondos y casi nada de arruga, sin abombar ni ribete."""
    return caja_blanda(nombre, x, y, z, mat, r=0.02, abombado=0.0, arrugas=0.001, ribete=0.0, paso=0.06, m=3)


# ---------------- después de armar ----------------
def proyectar(o, su, sv):
    """Proyección de caja en coordenadas de mundo: cada cara toma los dos ejes que no son su normal, divididos por lo que
    mide la muestra (su × sv metros). Así la trama tiene su tamaño real en cualquier pieza."""
    me = o.data
    if "UVMap" not in me.uv_layers:
        me.uv_layers.new(name="UVMap")
    mw = o.matrix_world
    rot = mw.to_3x3()
    bm = bmesh.new()
    bm.from_mesh(me)
    uv = bm.loops.layers.uv.get("UVMap")
    for f in bm.faces:
        n = rot @ f.normal
        eje = max(range(3), key=lambda i: abs(n[i]))
        a, b = [(1, 2), (0, 2), (0, 1)][eje]
        for lp in f.loops:
            p = mw @ lp.vert.co
            lp[uv].uv = (p[a] / su, p[b] / sv)
    bm.to_mesh(me)
    bm.free()


def _grupo_gltf():
    """El grupo de nodos que el exportador glTF de Blender lee para la oclusión («glTF Material Output»)."""
    g = bpy.data.node_groups.get("glTF Material Output")
    if g is None:
        g = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        g.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
        g.nodes.new("NodeGroupInput")
        g.nodes.new("NodeGroupOutput")
    return g


def _difuminar(x, sigma):
    """Gaussiano separable (bordes repetidos): el atlas tiene márgenes entre islas, así que casi no cruza de una a otra."""
    r = max(1, int(sigma * 3))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    for eje in (0, 1):
        p = np.pad(x, [(r, r) if i == eje else (0, 0) for i in range(2)], mode="edge")
        x = sum(k[i] * np.take(p, range(i, i + x.shape[eje]), axis=eje) for i in range(len(k)))
    return x


def suavizar_sombras(img, fuerza=None, sigma=None):
    """La oclusión horneada, más clara (1 − fuerza × oscuridad) y difuminada para que los detalles chicos no marquen."""
    fuerza = SOMBRA_FUERZA if fuerza is None else fuerza
    sigma = SOMBRA_DIFUMINADO if sigma is None else sigma
    w, h = img.size
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(h, w, 4)
    ao = _difuminar(px[..., 0].astype(np.float64), sigma) if sigma else px[..., 0]
    ao = 1.0 - fuerza * (1.0 - np.clip(ao, 0, 1))
    px[..., 0] = px[..., 1] = px[..., 2] = ao
    img.pixels.foreach_set(px.ravel())


def hornear_sombras(objs, mats, res=1024, muestras=32, distancia=0.3):
    """Oclusión horneada con Cycles en un atlas para todas las piezas de tela (segundo mapa UV, «sombras»)."""
    escena = bpy.context.scene
    if escena.world is None:
        escena.world = bpy.data.worlds.new("mundo")
    escena.world.light_settings.distance = distancia
    for o in objs:
        me = o.data
        if "UVMap" not in me.uv_layers:
            me.uv_layers.new(name="UVMap")
        me.uv_layers["UVMap"].active_render = True
        me.uv_layers.active = me.uv_layers.get("sombras") or me.uv_layers.new(name="sombras")
    bu.seleccionar(objs)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=0.003)
    bpy.ops.uv.pack_islands(margin=0.003, rotate=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    img = bpy.data.images.new("sombras", res, res, alpha=False)
    img.colorspace_settings.name = "Non-Color"
    nodos = []
    for m in mats:
        nt = m.node_tree
        uvn = nt.nodes.new("ShaderNodeUVMap")
        uvn.uv_map = "sombras"
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        nt.links.new(uvn.outputs["UV"], tex.inputs["Vector"])
        for n in nt.nodes:
            n.select = False
        tex.select = True
        nt.nodes.active = tex
        nodos.append((m, tex))
    motor = escena.render.engine
    escena.render.engine = "CYCLES"
    escena.cycles.samples = muestras
    escena.cycles.device = "CPU"
    try:
        bpy.ops.object.bake(type="AO", margin=4, use_clear=True)
    finally:
        escena.render.engine = motor
    suavizar_sombras(img)
    img.pack()
    g = _grupo_gltf()
    for m, tex in nodos:
        nt = m.node_tree
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(tex.outputs["Color"], sep.inputs["Color"])
        gn = nt.nodes.new("ShaderNodeGroup")
        gn.node_tree = g
        nt.links.new(sep.outputs["Red"], gn.inputs["Occlusion"])
    for o in objs:
        o.data.uv_layers.active = o.data.uv_layers["UVMap"]


def terminar(mats_tela, avisos):
    """Después de armar: la proyección de la trama y las sombras horneadas, en toda malla con un material de tela (también
    las piezas unidas y las de código). Si algo falla, el mueble sale igual, con un aviso."""
    objs = [o for o in bpy.data.objects if o.type == "MESH" and any(s.material in mats_tela for s in o.material_slots)]
    if not objs:
        return
    for o in objs:
        m = next(s.material for s in o.material_slots if s.material in mats_tela)
        su, sv = m.get("muestra_m", [0.27, 0.27])
        proyectar(o, su, sv)
    t0 = time.time()
    try:
        hornear_sombras(objs, mats_tela)
        print(f"[aureo] sombras de la tela horneadas en {time.time() - t0:.1f} s ({len(objs)} piezas)")
    except Exception as e:  # sin sombras horneadas el mueble igual sirve
        avisos.append(f"tela: no se pudieron hornear las sombras ({e})")
        if bpy.context.object and bpy.context.object.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
