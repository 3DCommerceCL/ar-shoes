"""
Herramientas comunes para construir modelos paramétricos en Blender (se importan desde los
scripts que corren con `blender -b --python`).

Convención: X ancho, Y fondo (el FRENTE mira a -Y), Z alto, metros.
Trampas ya vistas (Blender 5.1, ver memoria): emparentar SIEMPRE con view_layer.update antes;
renders con save_render (render.filepath se reescribe); las pistas NLA desfasadas no se exportan.
"""
import math

import bmesh
import bpy
import numpy as np
from mathutils import Vector


def limpiar(fps=30):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = fps
    return bpy.context.scene


def material(nombre, color, metal=0.0, aspereza=0.5, imagen=None, alfa=None):
    m = bpy.data.materials.new(nombre)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Metallic"].default_value = metal
    b.inputs["Roughness"].default_value = aspereza
    if imagen is not None:
        tex = m.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = imagen
        m.node_tree.links.new(tex.outputs["Color"], b.inputs["Base Color"])
    if alfa is not None:
        b.inputs["Alpha"].default_value = alfa
        try:
            m.surface_render_method = "BLENDED"
        except AttributeError:
            m.blend_method = "BLEND"
    return m


def textura(nombre, rgb):
    """Imagen empaquetada (se exporta dentro del GLB) desde un arreglo (alto, ancho, 3) 0-1."""
    h, w, _ = rgb.shape
    img = bpy.data.images.new(nombre, w, h)
    rgba = np.concatenate([rgb, np.ones((h, w, 1))], axis=2).astype(np.float32)
    img.pixels.foreach_set(rgba.ravel())
    img.pack()
    return img


def textura_granito(n=1024, base=0.86, semilla=1):
    rng = np.random.default_rng(semilla)
    r = rng.random((n, n))
    v = np.full((n, n), base) + (rng.random((n, n)) - 0.5) * 0.04
    v[r > 0.90] = base - 0.14
    v[r > 0.965] = base - 0.32
    v[r > 0.99] = base - 0.50
    rgb = np.stack([v, v * 0.995, v * 0.985], axis=2)
    return np.clip(rgb, 0, 1)


def textura_roble(n=1024, color=(0.80, 0.68, 0.53), semilla=2):
    """Veta vertical (a lo largo de V)."""
    rng = np.random.default_rng(semilla)
    x = np.linspace(0, 1, n)
    deriva = np.cumsum(rng.normal(0, 0.004, n))                 # la veta serpentea en V
    fase = (x[None, :] * 60 + deriva[:, None] * 40 + rng.normal(0, 0.15, (n, n)).cumsum(0) * 0.02)
    veta = 0.5 + 0.5 * np.sin(fase * 2 * math.pi)
    fino = rng.normal(0, 0.02, (n, n))
    k = 1 - 0.09 * veta ** 3 + fino
    rgb = np.stack([np.full((n, n), c) * k for c in color], axis=2)
    return np.clip(rgb, 0, 1)


def seleccionar(objs, activo=None):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = activo or objs[0]


def uv_mundo(obj, escala=1.0):
    """UV por proyección de caja en coordenadas de mundo: la textura no se estira con el tamaño."""
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    uv = bm.loops.layers.uv.verify()
    mw = obj.matrix_world
    for f in bm.faces:
        n = f.normal
        eje = max(range(3), key=lambda i: abs(n[i]))
        a, b = [(1, 2), (0, 2), (0, 1)][eje]
        for lp in f.loops:
            p = mw @ lp.vert.co
            lp[uv].uv = (p[a] * escala, p[b] * escala)
    bm.to_mesh(obj.data)
    bm.free()


def caja(nombre, x, y, z, mat, bisel=0.0, uv=None):
    """Caja entre (x0,x1), (y0,y1), (z0,z1); bisel real; uv=escala para texturas de mundo."""
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.active_object
    o.name = nombre
    o.scale = (x[1] - x[0], y[1] - y[0], z[1] - z[0])
    o.location = ((x[0] + x[1]) / 2, (y[0] + y[1]) / 2, (z[0] + z[1]) / 2)
    seleccionar([o])
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    o.data.materials.append(mat)
    if bisel:
        m = o.modifiers.new("bisel", "BEVEL")
        m.width, m.segments, m.limit_method = bisel, 3, "ANGLE"
        bpy.ops.object.modifier_apply(modifier=m.name)
    if uv:
        uv_mundo(o, uv)
    return o


def restar(obj, cortador):
    """Boolean de diferencia aplicado; borra el cortador."""
    m = obj.modifiers.new("corte", "BOOLEAN")
    m.operation, m.object = "DIFFERENCE", cortador
    try:
        m.solver = "EXACT"
    except TypeError:
        pass
    seleccionar([obj])
    bpy.ops.object.modifier_apply(modifier=m.name)
    bpy.data.objects.remove(cortador, do_unlink=True)


def cubeta(nombre, x, y, z, mat, radio=0.03, espesor=0.0012):
    """Caja abierta arriba, con esquinas redondeadas y pared delgada (cubeta de lavaplatos)."""
    o = caja(nombre, x, y, z, mat)
    bm = bmesh.new()
    bm.from_mesh(o.data)
    arriba = max(bm.faces, key=lambda f: f.calc_center_median().z)
    bmesh.ops.delete(bm, geom=[arriba], context="FACES")
    bm.to_mesh(o.data)
    bm.free()
    b = o.modifiers.new("redondeo", "BEVEL")
    b.width, b.segments, b.limit_method = radio, 6, "ANGLE"
    s = o.modifiers.new("pared", "SOLIDIFY")
    s.thickness = espesor
    seleccionar([o])
    bpy.ops.object.modifier_apply(modifier=b.name)
    bpy.ops.object.modifier_apply(modifier=s.name)
    return o


def varilla(nombre, p1, p2, radio, mat, lados=12):
    p1, p2 = Vector(p1), Vector(p2)
    d = p2 - p1
    bpy.ops.mesh.primitive_cylinder_add(radius=radio, depth=d.length, vertices=lados,
                                        location=(p1 + p2) / 2)
    o = bpy.context.active_object
    o.name = nombre
    o.rotation_euler = Vector((0, 0, 1)).rotation_difference(d.normalized()).to_euler()
    o.data.materials.append(mat)
    return o


def tubo(nombre, puntos, radio, mat, resolucion=12):
    """Tubo suave por puntos (curva Bézier con manijas automáticas), convertido a malla."""
    cu = bpy.data.curves.new(nombre, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = radio
    cu.bevel_resolution = 4
    cu.resolution_u = resolucion
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(len(puntos) - 1)
    for bp, p in zip(sp.bezier_points, puntos):
        bp.co = p
        bp.handle_left_type = bp.handle_right_type = "AUTO"
    cu.use_fill_caps = True
    o = bpy.data.objects.new(nombre, cu)
    bpy.context.scene.collection.objects.link(o)
    o.data.materials.append(mat)
    seleccionar([o])
    bpy.ops.object.convert(target="MESH")
    return bpy.context.active_object


def unir(nombre, objs):
    seleccionar(objs)
    bpy.ops.object.join()
    o = bpy.context.active_object
    o.name = nombre
    o.data.name = nombre
    seleccionar([o])
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    return o


def vacio(nombre, loc=(0, 0, 0)):
    e = bpy.data.objects.new(nombre, None)
    bpy.context.scene.collection.objects.link(e)
    e.location = loc
    return e


def emparentar(hijo, padre):
    bpy.context.view_layer.update()
    m = hijo.matrix_world.copy()
    hijo.parent = padre
    hijo.matrix_parent_inverse = padre.matrix_world.inverted()
    hijo.matrix_world = m


def accion(obj, nombre, ruta, i, claves):
    obj.animation_data_create()
    act = bpy.data.actions.new(nombre)
    obj.animation_data.action = act
    for f, val in claves:
        getattr(obj, ruta)[i] = val
        obj.keyframe_insert(data_path=ruta, index=i, frame=f)
    return act


def exportar(ruta):
    bpy.ops.export_scene.gltf(filepath=str(ruta), export_format="GLB", export_animations=True,
                              export_animation_mode="ACTIONS", export_apply=True)


def renders(salida, prefijo, poses, mira=(0, 0, 0.5), dist=3.0, alto_cam=1.4, size=(1100, 900)):
    """poses: lista de (nombre, función_que_pone_la_pose, azimut_grados)."""
    escena = bpy.context.scene
    escena.render.engine = "BLENDER_WORKBENCH"
    sh = escena.display.shading
    sh.light, sh.color_type, sh.show_shadows, sh.show_cavity = "STUDIO", "TEXTURE", True, True
    escena.render.resolution_x, escena.render.resolution_y = size
    objetivo = vacio("mira", mira)
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    escena.collection.objects.link(cam)
    escena.camera = cam
    cam.data.lens = 40
    t = cam.constraints.new(type="TRACK_TO")
    t.target, t.track_axis, t.up_axis = objetivo, "TRACK_NEGATIVE_Z", "UP_Y"
    for nombre, poner, az in poses:
        poner()
        a = math.radians(az)
        cam.location = (-dist * math.sin(a), -dist * math.cos(a), alto_cam)
        bpy.ops.render.render()
        bpy.data.images["Render Result"].save_render(filepath=str(salida / f"{prefijo}_{nombre}.png"))
