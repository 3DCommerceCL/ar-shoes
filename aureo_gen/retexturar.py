"""
Cambiar la textura de un mueble de Meshy (Iga, 27-11-2026: el Sillón Arko salió bien de forma, pero su tapiz parecía
cuero). Corre dentro de Blender; lo llama servicio.py.

    blender -b --factory-startup --python retexturar.py -- <entrada.glb> <salida.glb> <mascara.png> [--tela <carpeta>]
            [--escala 1] [--relieve 0.35] [--tono 0.35] [--brillo 1] [--contraste 1] [--saturacion 1] [--matiz 0]

- Conserva la forma y los pliegues que hizo Meshy (su mapa de normales original) y su color.
- Con --tela: suma el relieve de la trama (bump sobre la normal original), su aspereza y una variación de tono. La trama
  va proyectada en caja con la medida real de la muestra, así no se estira con el tamaño del mueble.
- Los ajustes de color (brillo, contraste, saturación, matiz) van sobre el color horneado.
- Todo solo donde la máscara es blanca (el tapiz); lo negro (las patas) queda como estaba.
- Hornea color, normal y aspereza en el mapa UV del modelo (el mismo tamaño que su color) y exporta un GLB con esas
  imágenes en JPEG. Escribe una línea «[retexturar] {json}» con lo que hizo.
"""
import colorsys
import json
import sys
from pathlib import Path

import bpy
import numpy as np

args = sys.argv[sys.argv.index("--") + 1:]
entrada, salida, mascara = args[0], args[1], args[2]


def opcion(nombre, defecto):
    return float(args[args.index(nombre) + 1]) if nombre in args else defecto


TELA = Path(args[args.index("--tela") + 1]) if "--tela" in args else None
ESCALA, RELIEVE, TONO = opcion("--escala", 1.0), opcion("--relieve", 0.35), opcion("--tono", 0.35)
BRILLO, CONTRASTE, SATURACION, MATIZ = opcion("--brillo", 1.0), opcion("--contraste", 1.0), opcion("--saturacion", 1.0), opcion("--matiz", 0.0)
datos = json.loads((TELA / "tela.json").read_text(encoding="utf-8")) if TELA else {}

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=entrada)
mallas = [o for o in bpy.data.objects if o.type == "MESH" and o.active_material and o.data.uv_layers]
if not mallas:
    raise SystemExit("[retexturar] el modelo no tiene una malla con material y mapa UV")
obj = max(mallas, key=lambda o: len(o.data.polygons))
mat = obj.active_material
nt = mat.node_tree
bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
UV = obj.data.uv_layers[0].name


def origen(socket):
    """La imagen que llega a un socket del material (pasando por nodos intermedios), o None."""
    n = socket.links[0].from_node if socket.is_linked else None
    while n is not None and n.type != "TEX_IMAGE":
        entradas = [i for i in n.inputs if i.is_linked]
        n = entradas[0].links[0].from_node if entradas else None
    return n.image if n else None


img_color = origen(bsdf.inputs["Base Color"])
img_mr = origen(bsdf.inputs["Roughness"])
img_nor = origen(bsdf.inputs["Normal"])
if img_color is None:
    raise SystemExit("[retexturar] el modelo no tiene textura de color: no es de Meshy")
LADO = max(img_color.size[0], 512)
aspereza_fija = bsdf.inputs["Roughness"].default_value
metal_fijo = bsdf.inputs["Metallic"].default_value


def nuevo(tipo, **kw):
    n = nt.nodes.new(tipo)
    for k, v in kw.items():
        setattr(n, k, v)
    return n


def imagen(nombre, color):
    i = bpy.data.images.new(nombre, LADO, LADO, alpha=False)
    i.colorspace_settings.name = "sRGB" if color else "Non-Color"
    return i


def textura(img):
    t = nuevo("ShaderNodeTexImage", image=img)
    nt.links.new(uv.outputs["UV"], t.inputs["Vector"])
    return t


def entrada_rgba(nodo, nombre):
    return next(s for s in nodo.inputs if s.name == nombre and s.type == "RGBA")


def salida_rgba(nodo):
    return next(s for s in nodo.outputs if s.type == "RGBA")


# ---- el árbol para hornear ----
uv = nuevo("ShaderNodeUVMap", uv_map=UV)
t_color = textura(img_color)
m_img = bpy.data.images.load(mascara)
m_img.colorspace_settings.name = "Non-Color"
sep_m = nuevo("ShaderNodeSeparateColor")
nt.links.new(textura(m_img).outputs["Color"], sep_m.inputs["Color"])
mask = sep_m.outputs["Red"]

normal_base = None
if img_nor is not None:
    nm = nuevo("ShaderNodeNormalMap", uv_map=UV)
    nt.links.new(textura(img_nor).outputs["Color"], nm.inputs["Color"])
    normal_base = nm.outputs["Normal"]
rough_base = None
if img_mr is not None:
    sep_mr = nuevo("ShaderNodeSeparateColor")
    nt.links.new(textura(img_mr).outputs["Color"], sep_mr.inputs["Color"])
    rough_base = sep_mr.outputs["Green"]

normal_final, rough_final, color_final = normal_base, rough_base, t_color.outputs["Color"]
if TELA:
    muestra = [datos["mm"][0] / 1000 * ESCALA, datos["mm"][1] / 1000 * ESCALA]
    gris = datos.get("gris", 0.8)
    tc = nuevo("ShaderNodeTexCoord")
    mp = nuevo("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1 / muestra[0], 1 / muestra[1], 1 / muestra[0])
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    def caja(archivo, color):
        i = bpy.data.images.load(str(TELA / archivo))
        i.colorspace_settings.name = "sRGB" if color else "Non-Color"
        t = nuevo("ShaderNodeTexImage", image=i, projection="BOX", projection_blend=0.3)
        nt.links.new(mp.outputs["Vector"], t.inputs["Vector"])
        return t

    t_trama, t_asp = caja("trama.jpg", True), caja("aspereza.jpg", False)
    alto = nuevo("ShaderNodeRGBToBW")
    nt.links.new(t_trama.outputs["Color"], alto.inputs["Color"])
    fuerza = nuevo("ShaderNodeMath", operation="MULTIPLY")
    fuerza.inputs[1].default_value = RELIEVE
    nt.links.new(mask, fuerza.inputs[0])
    bump = nuevo("ShaderNodeBump")
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(fuerza.outputs[0], bump.inputs["Strength"])
    nt.links.new(alto.outputs["Val"], bump.inputs["Height"])
    if normal_base is not None:
        nt.links.new(normal_base, bump.inputs["Normal"])
    normal_final = bump.outputs["Normal"]
    sep_a = nuevo("ShaderNodeSeparateColor")
    nt.links.new(t_asp.outputs["Color"], sep_a.inputs["Color"])
    rough = nuevo("ShaderNodeMix", data_type="FLOAT")
    nt.links.new(mask, rough.inputs["Factor"])
    if rough_base is not None:
        nt.links.new(rough_base, rough.inputs["A"])
    else:
        rough.inputs["A"].default_value = aspereza_fija
    nt.links.new(sep_a.outputs["Green"], rough.inputs["B"])
    rough_final = rough.outputs["Result"]
    # el color de Meshy por la variación de tono de la trama (trama / gris), solo en el tapiz
    div = nuevo("ShaderNodeMix", data_type="RGBA", blend_type="DIVIDE")
    div.inputs["Factor"].default_value = 1.0
    nt.links.new(t_trama.outputs["Color"], entrada_rgba(div, "A"))
    entrada_rgba(div, "B").default_value = (gris, gris, gris, 1)
    var = nuevo("ShaderNodeMix", data_type="RGBA", blend_type="MULTIPLY")
    nt.links.new(t_color.outputs["Color"], entrada_rgba(var, "A"))
    nt.links.new(salida_rgba(div), entrada_rgba(var, "B"))
    fac = nuevo("ShaderNodeMath", operation="MULTIPLY")
    fac.inputs[1].default_value = TONO
    nt.links.new(mask, fac.inputs[0])
    nt.links.new(fac.outputs[0], var.inputs["Factor"])
    color_final = salida_rgba(var)

# ---- hornear ----
esc = bpy.context.scene
esc.render.engine = "CYCLES"
esc.cycles.device = "CPU"
esc.cycles.samples = 4
esc.render.bake.margin = 8
esc.render.bake.use_selected_to_active = False
for o in bpy.context.scene.objects:          # el GLB trae un vacío («ar_scale_root») que no se hornea
    o.select_set(False)
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
salida_mat = next(n for n in nt.nodes if n.type == "OUTPUT_MATERIAL")


def hornear(tipo, img, preparar):
    destino = nuevo("ShaderNodeTexImage", image=img)
    for n in nt.nodes:
        n.select = False
    destino.select = True
    nt.nodes.active = destino
    preparar()
    bpy.ops.object.bake(type=tipo, **({"normal_space": "TANGENT"} if tipo == "NORMAL" else {}))
    nt.nodes.remove(destino)


i_col = imagen("color_nuevo", True)


def para_color():
    em = nuevo("ShaderNodeEmission")
    nt.links.new(color_final, em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], salida_mat.inputs["Surface"])


i_nor = None
if normal_final is not None:
    i_nor = imagen("normal_nueva", False)
    hornear("NORMAL", i_nor, lambda: nt.links.new(normal_final, bsdf.inputs["Normal"]))
i_rough = None
if rough_final is not None:
    i_rough = imagen("aspereza_nueva", False)
    hornear("ROUGHNESS", i_rough, lambda: nt.links.new(rough_final, bsdf.inputs["Roughness"]))
hornear("EMIT", i_col, para_color)

# ---- ajustes de color, solo en el tapiz ----
px = np.array(i_col.pixels[:], dtype=np.float32).reshape(LADO, LADO, 4)
if tuple(m_img.size) != (LADO, LADO):        # ya se horneó: se puede escalar la máscara
    m_img.scale(LADO, LADO)
peso = np.array(m_img.pixels[:], dtype=np.float32).reshape(LADO, LADO, 4)[..., 0:1]
if (BRILLO, CONTRASTE, SATURACION, MATIZ) != (1.0, 1.0, 1.0, 0.0):
    rgb = px[..., :3]
    # en sRGB (como se ve), no en lineal
    s = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.power(np.clip(rgb, 1e-8, 1), 1 / 2.4) - 0.055)
    s = s * BRILLO
    s = (s - 0.5) * CONTRASTE + 0.5
    lum = (s * np.array([0.299, 0.587, 0.114], dtype=np.float32)).sum(-1, keepdims=True)
    s = lum + (s - lum) * SATURACION
    if MATIZ:
        a = np.radians(MATIZ)
        cos, sin = np.cos(a), np.sin(a)
        # giro del matiz alrededor del eje gris (matriz de Rodrigues sobre (1,1,1)/√3)
        k = 1 / 3
        r = np.array([[cos + (1 - cos) * k, (1 - cos) * k - sin * np.sqrt(k), (1 - cos) * k + sin * np.sqrt(k)],
                      [(1 - cos) * k + sin * np.sqrt(k), cos + (1 - cos) * k, (1 - cos) * k - sin * np.sqrt(k)],
                      [(1 - cos) * k - sin * np.sqrt(k), (1 - cos) * k + sin * np.sqrt(k), cos + (1 - cos) * k]],
                     dtype=np.float32)
        s = s @ r.T
    s = np.clip(s, 0, 1)
    lin = np.where(s <= 0.04045, s / 12.92, np.power((s + 0.055) / 1.055, 2.4))
    px[..., :3] = rgb * (1 - peso) + lin * peso
    i_col.pixels[:] = px.ravel()

# metal y aspereza en una imagen, como la pide glTF: G = aspereza, B = metal
mr = np.ones((LADO, LADO, 4), dtype=np.float32)
if i_rough is not None:
    mr[..., 1] = np.array(i_rough.pixels[:], dtype=np.float32).reshape(LADO, LADO, 4)[..., 0]
else:
    mr[..., 1] = aspereza_fija
if img_mr is not None and tuple(img_mr.size) == (LADO, LADO):
    mr[..., 2] = np.array(img_mr.pixels[:], dtype=np.float32).reshape(LADO, LADO, 4)[..., 2]
else:
    mr[..., 2] = metal_fijo
i_mr = imagen("metal_aspereza_nueva", False)
i_mr.pixels[:] = mr.ravel()

# ---- el material final ----
for n in list(nt.nodes):
    nt.nodes.remove(n)
out = nuevo("ShaderNodeOutputMaterial")
b = nuevo("ShaderNodeBsdfPrincipled")
nt.links.new(b.outputs["BSDF"], out.inputs["Surface"])
uv = nuevo("ShaderNodeUVMap", uv_map=UV)
nt.links.new(textura(i_col).outputs["Color"], b.inputs["Base Color"])
s2 = nuevo("ShaderNodeSeparateColor")
nt.links.new(textura(i_mr).outputs["Color"], s2.inputs["Color"])
nt.links.new(s2.outputs["Green"], b.inputs["Roughness"])
nt.links.new(s2.outputs["Blue"], b.inputs["Metallic"])
if i_nor is not None:
    nm2 = nuevo("ShaderNodeNormalMap", uv_map=UV)
    nt.links.new(textura(i_nor).outputs["Color"], nm2.inputs["Color"])
    nt.links.new(nm2.outputs["Normal"], b.inputs["Normal"])
if TELA:
    # brillo de borde de las fibras, como en los tapices de Blender (lo ignora el USDZ)
    c = px[..., :3].reshape(-1, 3).mean(0)
    b.inputs["Sheen Weight"].default_value = 1.0
    b.inputs["Sheen Tint"].default_value = (*[min(1.0, (0.5 * x + 0.5 * x ** 0.5) * datos.get("brillo", 0.5)) for x in c], 1)
    b.inputs["Sheen Roughness"].default_value = datos.get("brillo_aspereza", 0.5)
for i in (i_col, i_mr) + ((i_nor,) if i_nor else ()):
    i.pack()
bpy.ops.export_scene.gltf(filepath=salida, export_format="GLB", export_image_format="JPEG", export_jpeg_quality=90)
print("[retexturar] " + json.dumps({"tela": datos.get("id", ""), "lado": LADO, "bytes": Path(salida).stat().st_size,
                                    "normal": i_nor is not None}), flush=True)
