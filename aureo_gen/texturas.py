"""
Texturas que no son una imagen plana (Iga, 26-11-2026: el ratán del buffet Argés salía como un color crema liso).

ratan(): la rejilla de ratán tejida (esterilla), con hebras verticales, horizontales y en diagonal alrededor de huecos
octogonales calados. Sale en RGBA sRGB 0-1: el alfa es 0 en los huecos. material_ratan() la monta con recorte de alfa
(un nodo Math «Round» entre el alfa y el BSDF: el exportador de glTF lo escribe como alphaMode MASK), así se ve el
interior del mueble a través de la rejilla, como en la foto.

Los colores van en sRGB (el de la foto): una imagen de 8 bits de Blender guarda sRGB. Pasarle valores ya en lineal la deja
más oscura y saturada (era lo que dejaba naranjo café la madera de los muebles hechos con Blender).
"""
import numpy as np

# cuántas veces se repite la textura por metro (uv_mundo): la rejilla de 1.024 px cubre 25 cm y cada hueco mide ~1,2 cm
ESCALA = {"ratan": 4.0}


def ratan(n=1024, color=(0.86, 0.76, 0.58), periodo=48, semilla=3):
    rng = np.random.default_rng(semilla)
    y, x = np.mgrid[0:n, 0:n].astype(np.float32)
    P = float(periodo)
    u = (x % P) - P / 2          # desde el centro de la celda (el centro de un hueco)
    v = (y % P) - P / 2
    au, av = np.abs(u), np.abs(v)
    a, b = 0.34 * P, 0.48 * P     # el hueco: un cuadrado de lado 2a con las esquinas cortadas (octógono)
    hueco = (au < a) & (av < a) & (au + av < b)
    # el sombreado de cada hebra: redonda (más clara al centro), con su veta
    t = np.ones((n, n), np.float32)
    vert = (au >= a) & (au >= av)
    hori = (av >= a) & (av > au)
    diag = ~hueco & ~vert & ~hori
    perfil_v = np.cos((P / 2 - au) / (P / 2 - a + 1e-6) * np.pi / 2)            # 1 al centro de la hebra, 0 al borde
    perfil_h = np.cos((P / 2 - av) / (P / 2 - a + 1e-6) * np.pi / 2)
    sentido = np.sign(u) * np.sign(v)
    d = np.where(sentido > 0, (u - v), (u + v)) / np.sqrt(2)
    perfil_d = 0.5 + 0.5 * np.cos(d / (0.13 * P) * np.pi)
    t = np.where(vert, 0.80 + 0.20 * (1 - perfil_v), t)
    t = np.where(hori, 0.80 + 0.20 * (1 - perfil_h), t)
    t = np.where(diag, 0.74 + 0.22 * perfil_d, t)
    # las hebras de arriba en cada cruce (alternan) un poco más claras: se lee el tejido
    celda = ((x // P) + (y // P)) % 2
    t = np.where(vert & (celda == 0), t * 1.05, t)
    t = np.where(hori & (celda == 1), t * 1.05, t)
    # un borde más oscuro alrededor del hueco (la sombra de la hebra)
    dist = np.minimum(np.minimum(a - au, a - av), (b - au - av) / np.sqrt(2))
    t = np.where(~hueco & (dist > -1.5), t * 0.88, t)
    veta = rng.normal(0, 0.035, (n, n)).astype(np.float32)
    veta = (veta + np.roll(veta, 1, 0) + np.roll(veta, 2, 0) + np.roll(veta, -1, 0)) / 4    # alargada a lo largo
    t = t + veta
    rgb = np.stack([np.clip(c * t, 0, 1) for c in color], axis=2)
    alfa = (~hueco).astype(np.float32)[..., None]
    return np.concatenate([rgb, alfa], axis=2).astype(np.float32)


def material_ratan(nombre, color, aspereza=0.7):
    """Material de ratán calado: la imagen en el color base y su alfa recortado (MASK en el GLB)."""
    import bpy
    rgba = ratan(color=color)
    h, w, _ = rgba.shape
    img = bpy.data.images.new(f"tex_ratan_{nombre}", w, h, alpha=True)
    img.pixels.foreach_set(rgba.ravel())
    img.pack()
    m = bpy.data.materials.new(nombre)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = aspereza
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    recorte = nt.nodes.new("ShaderNodeMath")
    recorte.operation = "ROUND"
    nt.links.new(tex.outputs["Alpha"], recorte.inputs[0])
    nt.links.new(recorte.outputs[0], bsdf.inputs["Alpha"])
    m.use_backface_culling = False
    return m
