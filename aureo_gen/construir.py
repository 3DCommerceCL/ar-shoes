"""
Constructor general de muebles en Blender (Aureo, decisión 038 de Jarvis): arma un mueble desde un PLAN en JSON, sin un
script por producto. Generaliza lo que se hizo a mano con el refrigerador y el mueble de cocina (generator_partes).

    blender -b --python aureo_gen/construir.py -- <plan.json> <salida_dir>

El plan (lo arma planificar.py con IA y lo corrige la persona en Jarvis):
  medidas {ancho, fondo, alto} en cm · materiales [{id, tipo, color, textura, tejido}] · piezas [...]
Las telas (tipo «tela») las arma tapiz.py (decisión 042): trama de la biblioteca según «tejido», relieve, brillo de
borde, sombras horneadas; y todo «cojin» sale blando, con ribete.
Cada pieza es una caja en cm con origen en la esquina FRONTAL-IZQUIERDA-PISO del mueble: x hacia la derecha, y hacia atrás
(el frente está en y = 0; tiradores y llaves pueden salir hacia y < 0), z hacia arriba. En Blender: X ancho, Y fondo (el
frente mira a -Y), Z alto, metros, el mueble centrado en X e Y y apoyado en Z = 0 (la convención del generador).

Las piezas de Meshy llegan ya escaladas a su medida exacta (gltf_scale.escalar, modo exacto) en `glb`: aquí solo se
ubican. Sin GLB, una pieza orgánica se aproxima con geometría (forma) para que el mueble no quede incompleto.

Sale: modelo.glb (una acción por pieza que se mueve: abrir_<id> / sacar_<id>), piezas.json (para el visor de Jarvis:
botones, estados y qué requiere qué) y medidas.json (lo medido en el modelo armado).
Trampas de Blender 5.1 (ver blender_util): emparentar con view_layer.update antes; acciones por objeto y exportación en
modo ACTIONS.
"""
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blender_util as bu  # noqa: E402
import lavaplatos as lv  # noqa: E402
import seguro  # noqa: E402
import texturas as tx  # noqa: E402
import tapiz  # noqa: E402  (las telas: forma blanda, trama, brillo y sombras; decisión 042)

argv = sys.argv[sys.argv.index("--") + 1:]
PLAN = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
SALIDA = Path(argv[1])
SALIDA.mkdir(parents=True, exist_ok=True)

M = PLAN["medidas"]
A, F, H = M["ancho"] / 100, M["fondo"] / 100, M["alto"] / 100
FPS = 30
escena = bu.limpiar(FPS)


def X(x):
    return x / 100 - A / 2


def Y(y):
    return y / 100 - F / 2


def Z(z):
    return z / 100


def rangos(p):
    return ((X(p["x"]), X(p["x"] + p["ancho"])), (Y(p["y"]), Y(p["y"] + p["fondo"])), (Z(p["z"]), Z(p["z"] + p["alto"])))


def hex_rgb(h):
    h = (h or "#cccccc").lstrip("#")
    if len(h) != 6:
        h = "cccccc"
    srgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    # el color del plan es sRGB (el que se ve en la foto); Blender trabaja en lineal
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb)


def hex_srgb(h):
    """El color tal cual (sRGB 0-1): es lo que va en una TEXTURA (una imagen de 8 bits guarda sRGB). Con el color en lineal
    la madera salía más oscura y saturada, naranjo café (Iga, 26-11-2026)."""
    h = (h or "#cccccc").lstrip("#")
    if len(h) != 6:
        h = "cccccc"
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


# ---------------- materiales ----------------
TEXTURAS = {}
avisos = []


def textura(tipo, color):
    clave = (tipo, color)
    if clave not in TEXTURAS:
        if tipo == "madera":
            rgb = bu.textura_roble(n=512, color=color)
        elif tipo == "marmol":
            rgb = bu.textura_granito(n=512, base=0.93, semilla=7)
            rgb = rgb * (sum(color) / 3 / 0.9)
        else:  # granito
            rgb = bu.textura_granito(n=512, base=0.78)
            rgb = rgb * (sum(color) / 3 / 0.78)
        TEXTURAS[clave] = bu.textura(f"tex_{tipo}_{len(TEXTURAS)}", rgb.clip(0, 1))
    return TEXTURAS[clave]


PARAMS = {  # tipo → (metal, aspereza, alfa)
    "madera": (0, 0.6, None), "melamina": (0, 0.4, None), "laca": (0, 0.22, None), "metal": (0.85, 0.35, None),
    "cromo": (0.9, 0.14, None), "vidrio": (0, 0.05, 0.28), "piedra": (0, 0.35, None), "plastico": (0, 0.45, None),
    "tela": (0, 0.92, None), "cuero": (0, 0.5, None), "espejo": (1.0, 0.03, None),
}
MATS = {}
TELAS = {}          # id del material de tela → material de Blender (decisión 042)
for m in PLAN.get("materiales", []):
    tipo = m.get("tipo", "melamina")
    metal, asp, alfa = PARAMS.get(tipo, (0, 0.5, None))
    color = hex_rgb(m.get("color"))
    tex = m.get("textura", "ninguna")
    if tex == "ratan":
        MATS[m["id"]] = tx.material_ratan(m["id"], hex_srgb(m.get("color")))
    elif tipo == "tela":
        MATS[m["id"]], usado = tapiz.material(m["id"], m.get("color"), m.get("tejido"))
        TELAS[m["id"]] = MATS[m["id"]]
        if usado and m.get("tejido") and usado["id"] != m.get("tejido"):
            avisos.append(f"{m['id']}: no hay trama «{m.get('tejido')}», se usó «{usado['id']}»")
    elif tex in ("madera", "granito", "marmol"):
        MATS[m["id"]] = bu.material(m["id"], (1, 1, 1), metal, asp, imagen=textura(tex, hex_srgb(m.get("color"))), alfa=alfa)
    else:
        MATS[m["id"]] = bu.material(m["id"], color, metal, asp, alfa=alfa)
GRIS = bu.material("por_defecto", (0.8, 0.8, 0.8), 0, 0.5)
NEGRO = MATS.get("negro") or bu.material("negro_aureo", (0.03, 0.03, 0.03), 0, 0.4)
PVC = bu.material("pvc_aureo", (0.55, 0.56, 0.58), 0, 0.5)
OSCURO = bu.material("desague_aureo", (0.15, 0.15, 0.16), 0.6, 0.4)
FORRO = bu.material("forro_blanco_aureo", (0.93, 0.94, 0.95), 0, 0.45)
GOMA = bu.material("burlete_aureo", (0.12, 0.12, 0.13), 0, 0.75)
PLAST = bu.material("plastico_aureo", (0.95, 0.96, 0.97), 0, 0.3)
GRIS_OSC = bu.material("gris_aureo", (0.35, 0.36, 0.38), 0.6, 0.4)
CROMO = MATS.get("cromo") or bu.material("cromo_aureo", (0.95, 0.95, 0.97), 0.9, 0.15)
INTERIOR = bu.material("interior_aureo", (0.88, 0.88, 0.86), 0, 0.6)


def mat(p, defecto=None):
    return MATS.get(p.get("material")) or defecto or GRIS


def uv(p):
    m = next((x for x in PLAN.get("materiales", []) if x["id"] == p.get("material")), None)
    if not m or m.get("textura", "ninguna") == "ninguna":
        return None
    return tx.ESCALA.get(m["textura"], 1.0)


# ---------------- tipos de pieza ----------------
def t_panel(p, bisel=0.0015):
    if p.get("material") in TELAS:      # una base o un respaldo tapizado
        return tapiz.panel_blando(p["id"], *rangos(p), mat(p))
    return bu.caja(p["id"], *rangos(p), mat(p), bisel, uv(p))


def t_cubierta(p):
    return t_panel(p, 0.003)


def t_carcasa_refrigerador(p):
    """El cuerpo del refrigerador hecho a mano: chapa de acero por fuera, forro blanco por dentro (el espesor de pared que
    se ve en el canto), espalda gris, rieles donde apoya cada repisa o rejilla y cada cajón, y cuatro patas."""
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    m = mat(p)
    e = 0.006
    pared = max(0.02, (p.get("espesor") or 3.5) / 100)
    patas = 0.02 if z0 < 0.005 else 0
    zb = z0 + patas
    ix0, ix1, iy1, izb, izt = x0 + pared, x1 - pared, y1 - pared, zb + pared, z1 - pared
    partes = [
        bu.caja("lado_izq", (x0, x0 + e), (y0, y1), (zb, z1), m, 0.003), bu.caja("lado_der", (x1 - e, x1), (y0, y1), (zb, z1), m, 0.003),
        bu.caja("techo", (x0, x1), (y0, y1), (z1 - e, z1), m, 0.003), bu.caja("base", (x0, x1), (y0, y1), (zb, zb + e), m),
        bu.caja("espalda", (x0, x1), (y1 - e, y1), (zb, z1), GRIS_OSC),
        bu.caja("forro_izq", (x0 + e, ix0), (y0, iy1), (izb, izt), FORRO, 0.004), bu.caja("forro_der", (ix1, x1 - e), (y0, iy1), (izb, izt), FORRO, 0.004),
        bu.caja("forro_techo", (ix0, ix1), (y0, iy1), (izt, z1 - e), FORRO, 0.004), bu.caja("forro_piso", (ix0, ix1), (y0, iy1), (zb + e, izb), FORRO, 0.004),
        bu.caja("forro_fondo", (ix0, ix1), (iy1, y1 - e), (izb, izt), FORRO),
    ]
    for q in PLAN["piezas"]:          # rieles: a cada lado, bajo cada repisa, rejilla o cajón que está dentro
        if q["tipo"] in ("repisa", "rejilla", "cajon") and x0 <= X(q["x"] + q["ancho"] / 2) <= x1 and zb < Z(q["z"]) < z1:
            zz = Z(q["z"])
            for xs in ((ix0, ix0 + 0.012), (ix1 - 0.012, ix1)):
                partes.append(bu.caja("riel", xs, (y0 + 0.03, iy1 - 0.02), (zz - 0.012, zz - 0.004), FORRO))
    if patas:
        for px in (x0 + 0.05, x1 - 0.05):
            for py in (y0 + 0.05, y1 - 0.05):
                bpy.ops.mesh.primitive_cylinder_add(radius=0.018, depth=patas, location=(px, py, z0 + patas / 2))
                bpy.context.active_object.data.materials.append(NEGRO)
                partes.append(bpy.context.active_object)
    return bu.unir(p["id"], partes)


def t_carcasa(p):
    """Caja abierta al frente: costados, techo, piso y fondo delgado, con el espesor del plan."""
    if p.get("forma") == "refrigerador":
        return t_carcasa_refrigerador(p)
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    e = max(0.012, (p.get("espesor") or 1.8) / 100)
    m, u = mat(p), uv(p)
    partes = [
        bu.caja(p["id"] + "_izq", (x0, x0 + e), (y0, y1), (z0, z1), m, 0.001, u),
        bu.caja(p["id"] + "_der", (x1 - e, x1), (y0, y1), (z0, z1), m, 0.001, u),
        bu.caja(p["id"] + "_techo", (x0 + e, x1 - e), (y0, y1), (z1 - e, z1), m, 0.001, u),
        bu.caja(p["id"] + "_piso", (x0 + e, x1 - e), (y0, y1), (z0, z0 + e), m, 0.001, u),
        bu.caja(p["id"] + "_fondo", (x0 + e, x1 - e), (y1 - 0.006, y1), (z0 + e, z1 - e), INTERIOR),
    ]
    return bu.unir(p["id"], partes)


def t_puerta_refrigerador(p):
    """La puerta del refrigerador hecho a mano: frente de acero, marco, forro blanco, burlete de goma (un marco, no un
    panel) y balcones por dentro (cantidad). La caja es la puerta (unos 5 cm); los balcones entran al cuerpo."""
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    m, e = mat(p), 0.006
    partes = [bu.caja("frente", (x0, x1), (y0, y0 + e), (z0, z1), m, 0.004),
              bu.caja("marco", (x0 + 0.002, x1 - 0.002), (y0 + e, y1 - 0.012), (z0 + 0.002, z1 - 0.002), m, 0.003),
              bu.caja("forro", (x0 + 0.03, x1 - 0.03), (y1 - 0.012, y1 - 0.004), (z0 + 0.03, z1 - 0.03), FORRO, 0.004)]
    bz0, bz1, bx0, bx1, g = z0 + 0.012, z1 - 0.012, x0 + 0.012, x1 - 0.012, 0.014
    yb = (y1 - 0.006, y1 - 0.001)
    partes += [bu.caja("burlete", (bx0, bx1), yb, (bz0, bz0 + g), GOMA, 0.002), bu.caja("burlete", (bx0, bx1), yb, (bz1 - g, bz1), GOMA, 0.002),
               bu.caja("burlete", (bx0, bx0 + g), yb, (bz0, bz1), GOMA, 0.002), bu.caja("burlete", (bx1 - g, bx1), yb, (bz0, bz1), GOMA, 0.002)]
    n = max(0, min(5, int(p.get("cantidad") or 0)))
    for i in range(n):
        zb = z0 + (z1 - z0) * (i + 0.6) / (n + 0.4)
        partes.append(bu.caja("balcon_fondo", (x0 + 0.05, x1 - 0.05), (y1 - 0.004, y1 + 0.08), (zb, zb + 0.006), FORRO))
        partes.append(bu.caja("balcon_frente", (x0 + 0.05, x1 - 0.05), (y1 + 0.074, y1 + 0.08), (zb, zb + 0.07), PLAST, 0.002))
    return bu.unir(p["id"], partes)


def _hueco(p):
    """La abertura de un frente con panel rebajado (ratán, tela, vidrio: frentes.insertos): lo que cubren sus insertos."""
    ins = [q for q in PLAN["piezas"] if q.get("padre") == p["id"] and q.get("inserto")]
    if not ins:
        return None
    return (X(min(q["x"] for q in ins)), X(max(q["x"] + q["ancho"] for q in ins)),
            Z(min(q["z"] for q in ins)), Z(max(q["z"] + q["alto"] for q in ins)))


def _tablero(nombre, xr, yr, zr, m, bisel, escala, hueco):
    """Un frente entero; con hueco, un marco de cuatro listones alrededor de la abertura donde va el panel rebajado."""
    if not hueco:
        return bu.caja(nombre, xr, yr, zr, m, bisel, escala)
    (x0, x1), (z0, z1) = xr, zr
    hx0, hx1, hz0, hz1 = max(hueco[0], x0 + 0.005), min(hueco[1], x1 - 0.005), max(hueco[2], z0 + 0.005), min(hueco[3], z1 - 0.005)
    return bu.unir(nombre, [bu.caja(nombre + "_m1", (x0, hx0), yr, (z0, z1), m, bisel, escala),
                            bu.caja(nombre + "_m2", (hx1, x1), yr, (z0, z1), m, bisel, escala),
                            bu.caja(nombre + "_m3", (hx0, hx1), yr, (z0, hz0), m, bisel, escala),
                            bu.caja(nombre + "_m4", (hx0, hx1), yr, (hz1, z1), m, bisel, escala)])


def t_puerta(p):
    if p.get("forma") == "refrigerador":
        return t_puerta_refrigerador(p)
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    if p.get("forma") == "vidrio":
        marco = 0.06 if min(x1 - x0, z1 - z0) > 0.25 else 0.035
        m = mat(p)
        partes = [bu.caja(p["id"] + "_m1", (x0, x0 + marco), (y0, y1), (z0, z1), m, 0.0015),
                  bu.caja(p["id"] + "_m2", (x1 - marco, x1), (y0, y1), (z0, z1), m, 0.0015),
                  bu.caja(p["id"] + "_m3", (x0 + marco, x1 - marco), (y0, y1), (z0, z0 + marco), m, 0.0015),
                  bu.caja(p["id"] + "_m4", (x0 + marco, x1 - marco), (y0, y1), (z1 - marco, z1), m, 0.0015)]
        vid = MATS.get("vidrio") or bu.material("vidrio_aureo", (0.85, 0.92, 0.95), 0, 0.05, alfa=0.28)
        partes.append(bu.caja(p["id"] + "_vidrio", (x0 + marco, x1 - marco), ((y0 + y1) / 2 - 0.002, (y0 + y1) / 2 + 0.002),
                              (z0 + marco, z1 - marco), vid))
        return bu.unir(p["id"], partes)
    return _tablero(p["id"], (x0, x1), (y0, y1), (z0, z1), mat(p), 0.0025, uv(p), _hueco(p))


def t_cajon_verdulero(p):
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    m = mat(p, PLAST) if p.get("material") in MATS else PLAST
    alto, e = z1 - z0, 0.006
    cx = (x0 + x1) / 2
    return bu.unir(p["id"], [
        bu.caja("piso", (x0, x1), (y0, y1), (z0, z0 + e), m), bu.caja("frente", (x0, x1), (y0, y0 + 0.008), (z0, z1), m, 0.003),
        bu.caja("atras", (x0, x1), (y1 - e, y1), (z0, z0 + alto * 0.85), m), bu.caja("izq", (x0, x0 + e), (y0, y1), (z0, z0 + alto * 0.85), m),
        bu.caja("der", (x1 - e, x1), (y0, y1), (z0, z0 + alto * 0.85), m),
        bu.caja("tirador", (cx - min(0.12, (x1 - x0) * 0.25), cx + min(0.12, (x1 - x0) * 0.25)), (y0 - 0.02, y0), (z1 - 0.03, z1 - 0.012), m, 0.004)])


def t_cajon(p):
    if p.get("forma") == "verdulero":
        return t_cajon_verdulero(p)
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    ef = min(0.02, (y1 - y0) / 3)
    e = 0.012
    xi0, xi1 = x0 + 0.015, x1 - 0.015
    zi0, zi1 = z0 + 0.02, max(z0 + 0.05, z1 - 0.03)
    yi1 = y1 - 0.005
    return bu.unir(p["id"], [
        _tablero(p["id"] + "_frente", (x0, x1), (y0, y0 + ef), (z0, z1), mat(p), 0.0025, uv(p), _hueco(p)),
        bu.caja(p["id"] + "_piso", (xi0, xi1), (y0 + ef, yi1), (zi0, zi0 + e), INTERIOR),
        bu.caja(p["id"] + "_c1", (xi0, xi0 + e), (y0 + ef, yi1), (zi0, zi1), INTERIOR),
        bu.caja(p["id"] + "_c2", (xi1 - e, xi1), (y0 + ef, yi1), (zi0, zi1), INTERIOR),
        bu.caja(p["id"] + "_atras", (xi0, xi1), (yi1 - e, yi1), (zi0, zi1), INTERIOR),
    ])


def t_repisa(p):
    return bu.caja(p["id"], *rangos(p), mat(p, INTERIOR), 0.001, uv(p))


def t_rejilla(p):
    """Repisa de malla metálica (la del refrigerador a mano): marco, varillas de fondo a frente, dos travesaños abajo,
    baranda al frente y sus topes."""
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    z = z0 + 0.004
    r = 0.0035
    m = mat(p, CROMO)
    v = [bu.varilla("marco_f", (x0, y0, z), (x1, y0, z), r, m), bu.varilla("marco_t", (x0, y1, z), (x1, y1, z), r, m),
         bu.varilla("marco_i", (x0, y0, z), (x0, y1, z), r, m), bu.varilla("marco_d", (x1, y0, z), (x1, y1, z), r, m),
         bu.varilla("baranda", (x0, y0, z + 0.025), (x1, y0, z + 0.025), r, m)]
    n = max(8, int((x1 - x0) / 0.026))
    for i in range(1, n):
        xx = x0 + (x1 - x0) * i / n
        v.append(bu.varilla(f"v{i}", (xx, y0, z), (xx, y1, z), 0.0022, m, 8))
    for k in (1, 2):
        yy = y0 + (y1 - y0) * k / 3
        v.append(bu.varilla(f"t{k}", (x0, yy, z - 0.003), (x1, yy, z - 0.003), 0.0025, m, 8))
    for xx in (x0, x1):
        v.append(bu.varilla("tope", (xx, y0, z), (xx, y0, z + 0.025), r, m))
    return bu.unir(p["id"], v)


def cilindro_en(nombre, x, y, z, m, eje="z", r_abajo=None, lados=32):
    (x0, x1), (y0, y1), (z0, z1) = x, y, z
    c = Vector(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    if eje == "z":
        r, largo, rot = min(x1 - x0, y1 - y0) / 2, z1 - z0, (0, 0, 0)
    elif eje == "x":
        r, largo, rot = min(y1 - y0, z1 - z0) / 2, x1 - x0, (0, math.pi / 2, 0)
    else:
        r, largo, rot = min(x1 - x0, z1 - z0) / 2, y1 - y0, (math.pi / 2, 0, 0)
    if r_abajo is not None:
        bpy.ops.mesh.primitive_cone_add(radius1=r * r_abajo, radius2=r, depth=largo, vertices=lados, location=c, rotation=rot)
    else:
        bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=largo, vertices=lados, location=c, rotation=rot)
    o = bpy.context.active_object
    o.name = nombre
    o.data.materials.append(m)
    return o


def eje_largo(p):
    d = {"x": p["ancho"], "y": p["fondo"], "z": p["alto"]}
    return max(d, key=d.get)


def t_marco(p):
    """Un aro rectangular de pletina que abraza el mueble (el mueble TV de FurniMesh, 27-11): sube por delante, pasa
    sobre la cubierta, baja por atrás y cierra por el piso. La caja de la pieza es el aro por fuera; "espesor" es el
    grueso de la pletina (cm) y "ancho" lo que se ve de frente."""
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    e = max(0.006, min(0.04, (p.get("espesor") or 1.5) / 100, (y1 - y0) / 3, (z1 - z0) / 3))
    m, i = mat(p), p["id"]
    return bu.unir(i, [bu.caja(i + "_frente", (x0, x1), (y0, y0 + e), (z0, z1), m, 0.001),
                       bu.caja(i + "_atras", (x0, x1), (y1 - e, y1), (z0, z1), m, 0.001),
                       bu.caja(i + "_arriba", (x0, x1), (y0 + e, y1 - e), (z1 - e, z1), m, 0.001),
                       bu.caja(i + "_abajo", (x0, x1), (y0 + e, y1 - e), (z0, z0 + e), m, 0.001)])


def t_pata(p):
    forma = p.get("forma") or "cilindro"
    if forma == "marco":
        return t_marco(p)
    if forma == "cuadrada":
        return bu.caja(p["id"], *rangos(p), mat(p), 0.001, uv(p))
    return cilindro_en(p["id"], *rangos(p), mat(p), "z", 0.65 if forma == "conica" else None)


def t_cilindro(p):
    return cilindro_en(p["id"], *rangos(p), mat(p), eje_largo(p))


def t_tirador(p):
    """Tirador en su caja: barra con dos soportes hacia la cara de atrás (la puerta), pomo o perfil."""
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    m = mat(p, CROMO)
    forma = p.get("forma") or "barra"
    if forma == "barra_puntas":
        return t_barra_puntas(p, m)
    if forma == "perfil":
        return bu.caja(p["id"], (x0, x1), (y0, y1), (z0, z1), m, 0.001)
    if forma == "pomo":
        c = ((x0 + x1) / 2, y0 + (y1 - y0) * 0.35, (z0 + z1) / 2)
        r = min(x1 - x0, z1 - z0) / 2
        bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=c, segments=24, ring_count=12)
        bola = bpy.context.active_object
        bola.data.materials.append(m)
        tallo = bu.varilla("tallo", (c[0], c[1], c[2]), (c[0], y1, c[2]), r * 0.35, m, 12)
        return bu.unir(p["id"], [bola, tallo])
    vertical = (z1 - z0) >= (x1 - x0)
    largo = (z1 - z0) if vertical else (x1 - x0)
    r = max(0.004, min(0.012, min((x1 - x0) if vertical else (z1 - z0), y1 - y0) / 2.2))
    yb = y0 + r
    cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
    if vertical:
        a, b = (cx, yb, z0), (cx, yb, z1)
        s1, s2 = (cx, yb, z0 + largo * 0.12), (cx, yb, z1 - largo * 0.12)
    else:
        a, b = (x0, yb, cz), (x1, yb, cz)
        s1, s2 = (x0 + largo * 0.12, yb, cz), (x1 - largo * 0.12, yb, cz)
    partes = [bu.varilla("barra", a, b, r, m, 16)]
    for s in (s1, s2):
        partes.append(bu.varilla("soporte", s, (s[0], y1, s[2]), r * 0.7, m, 10))
    return bu.unir(p["id"], partes)


def t_barra_puntas(p, m):
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    vertical = (z1 - z0) >= (x1 - x0)
    cx, cz = (x0 + x1) / 2, (z0 + z1) / 2
    a = Vector((cx, y0 + 0.007, z0)) if vertical else Vector((x0, y0 + 0.007, cz))
    b = Vector((cx, y0 + 0.007, z1)) if vertical else Vector((x1, y0 + 0.007, cz))
    d = (b - a).normalized()
    largo = (b - a).length
    punta = min(0.035, largo * 0.2)
    piezas = [bu.varilla("barra", a, b, 0.0065, m, 16),
              bu.varilla("punta1", a - d * 0.005, a + d * punta, 0.0072, NEGRO, 16),
              bu.varilla("punta2", b - d * punta, b + d * 0.005, 0.0072, NEGRO, 16)]
    for q in (a + d * min(0.012, largo * 0.1), b - d * min(0.012, largo * 0.1)):
        piezas.append(bu.varilla("soporte", q, Vector((q.x, y1, q.z)), 0.0045, NEGRO, 10))
    return bu.unir(p["id"], piezas)


class Caja:
    """Lo único que ve el código de una pieza especial: su caja, sus materiales y las herramientas de geometría."""
    def __init__(self, p):
        (self.x0, self.x1), (self.y0, self.y1), (self.z0, self.z1) = rangos(p)
        self.ancho, self.fondo, self.alto = self.x1 - self.x0, self.y1 - self.y0, self.z1 - self.z0
        self.mat, self.interior, self.cromo, self.negro = mat(p), INTERIOR, CROMO, NEGRO
        self.materiales = dict(MATS)
        self.math, self.Vector = math, Vector
        self.caja = lambda nombre, x, y, z, m=None, bisel=0.0: bu.caja(str(nombre)[:40], x, y, z, m or self.mat, bisel)
        self.varilla = lambda nombre, p1, p2, r, m=None, lados=12: bu.varilla(str(nombre)[:40], p1, p2, r, m or self.mat, lados)
        self.tubo = lambda nombre, puntos, r, m=None: bu.tubo(str(nombre)[:40], [Vector(q) for q in puntos], r, m or self.mat)
        self.cubeta = lambda nombre, x, y, z, m=None, radio=0.03: bu.cubeta(str(nombre)[:40], x, y, z, m or self.mat, radio)
        self.cilindro = lambda nombre, x, y, z, m=None, eje="z": cilindro_en(str(nombre)[:40], x, y, z, m or self.mat, eje)
        self.unir = lambda nombre, objs: bu.unir(str(nombre)[:40], list(objs))
        self.restar = bu.restar


def t_codigo(p):
    """Pieza especial con su propio código (revisado por seguro.py). Sin código válido, una caja de su tamaño."""
    try:
        f = seguro.compilar(p.get("codigo") or "")
        r = f(Caja(p))
    except Exception as e:
        avisos.append(f"{p['id']}: su código falló ({e}); se puso una caja")
        return bu.caja(p["id"], *rangos(p), mat(p), 0.002)
    objs = [o for o in (r if isinstance(r, (list, tuple)) else [r]) if o is not None]
    if not objs:
        return bu.caja(p["id"], *rangos(p), mat(p), 0.002)
    return bu.unir(p["id"], objs) if len(objs) > 1 else objs[0]


def t_vidrio(p):
    vid = mat(p) if p.get("material") in MATS else (MATS.get("vidrio") or bu.material("vidrio_aureo", (0.85, 0.92, 0.95), 0, 0.05, alfa=0.28))
    return bu.caja(p["id"], *rangos(p), vid)


def t_cubeta(p):
    """Una o varias cubetas (cantidad) bajo un borde de acero calado, con desagüe y cañería hacia el muro."""
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    n = max(1, min(4, int(p.get("cantidad") or 1)))
    m = mat(p, CROMO)
    sep, marco = 0.015, 0.012
    ancho = (x1 - x0 - 2 * marco - sep * (n - 1)) / n
    borde = bu.caja(p["id"] + "_borde", (x0, x1), (y0, y1), (z1, z1 + 0.0025), m, 0.002)
    partes = [borde]
    for i in range(n):
        cx0 = x0 + marco + i * (ancho + sep)
        cx1 = cx0 + ancho
        cy0, cy1 = y0 + marco, y1 - marco
        bu.restar(borde, bu.caja(f"hueco{i}", (cx0, cx1), (cy0, cy1), (z1 - 0.05, z1 + 0.05), m))
        partes.append(bu.cubeta(f"{p['id']}_{i}", (cx0, cx1), (cy0, cy1), (z0, z1 + 0.001), m, 0.03))
        cx, cy = (cx0 + cx1) / 2, (cy0 + cy1) / 2 - 0.03
        bpy.ops.mesh.primitive_cylinder_add(radius=0.04, depth=0.004, location=(cx, cy, z0 + 0.003))
        bpy.context.active_object.data.materials.append(OSCURO)
        partes.append(bpy.context.active_object)
        if z0 > 0.2:          # cañería hacia el muro (se ve al abrir las puertas)
            partes.append(bu.varilla("bajada", (cx, cy, z0), (cx, cy, z0 - 0.12), 0.019, PVC))
            partes.append(bu.varilla("al_muro", (cx, cy, z0 - 0.12), (cx, F / 2 - 0.01, z0 - 0.12), 0.019, PVC))
    return bu.unir(p["id"], partes)


def t_llave(p):
    """Llave cuello de cisne (la del mueble de cocina): la base sobre la cubierta, detrás de la cubeta, y la salida hacia
    el frente, sobre la taza (lavaplatos). Sin cubeta en el plan, la base va atrás al centro de su caja."""
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    m = mat(p, CROMO)
    h = z1 - z0
    r = max(0.008, min(0.02, min(x1 - x0, y1 - y0) / 4))
    base = lv.base_de_llave(PLAN["piezas"], p, r * 1.6 * 100)
    if base:
        lx, ly, z0 = X(base[0]), Y(base[1]), Z(base[2])
        alcance = lv.alcance_de_llave(PLAN["piezas"], p, base[1], max(6.0, max(p["ancho"], p["fondo"]) * 0.8)) / 100
    else:
        lx, ly = (x0 + x1) / 2, y1 - min(0.03, (y1 - y0) * 0.15)
        alcance = max(0.06, (y1 - y0) * 0.8)
    piezas = [bu.varilla("base", (lx, ly, z0), (lx, ly, z0 + h * 0.05), r * 1.6, m, 32),
              bu.varilla("cuerpo", (lx, ly, z0 + h * 0.05), (lx, ly, z0 + h * 0.55), r, m, 32)]
    cuello = [(lx, ly, z0 + h * 0.5), (lx, ly, z0 + h * 0.8), (lx, ly - alcance * 0.2, z0 + h * 0.96),
              (lx, ly - alcance * 0.6, z0 + h), (lx, ly - alcance * 0.92, z0 + h * 0.86), (lx, ly - alcance, z0 + h * 0.72)]
    piezas.append(bu.tubo("cuello", [Vector(c) for c in cuello], r * 0.65, m, 24))
    piezas.append(bu.varilla("palanca", (lx + r, ly, z0 + h * 0.4), (lx + r * 2.6, ly, z0 + h * 0.62), r * 0.3, m, 12))
    return bu.unir(p["id"], piezas)


def t_cojin(p):
    """Cojín blando (decisión 042): cantos redondos, centro abombado, arrugas suaves y ribete en las costuras."""
    return tapiz.cojin_blando(p["id"], *rangos(p), mat(p))


MONTADAS = ("manilla", "tirador", "pomo", "perilla", "jalador", "asa")


def es_montada(p):
    """Una pieza que va atornillada en una puerta o un cajón (una manilla): tiene un lado que toca la puerta."""
    return p.get("era") == "tirador" or (bool(p.get("padre")) and any(m in (p.get("nombre") or "").lower() for m in MONTADAS))


def _vertices(nuevos):
    bpy.context.view_layer.update()
    return [o.matrix_world @ v.co for o in nuevos if o.type == "MESH" for v in o.data.vertices]


def _celdas(pts, eje_a, eje_b, lado):
    return len({(round(q[eje_a] / lado), round(q[eje_b] / lado)) for q in pts})


def orientar_montada(raiz, nuevos, p):
    """Meshy entrega la manilla como la vio en su imagen (a veces con los soportes hacia abajo). Se gira para que su largo
    vaya a lo largo de su caja y sus soportes queden hacia la puerta (+Y en Blender, detrás de la manilla), y se ajusta sin
    deformarla al tamaño de la caja. El lado de los soportes es el que ocupa menos (dos puntos contra una barra continua)."""
    pts = _vertices(nuevos)
    if not pts:
        return
    lo = [min(q[i] for q in pts) for i in range(3)]
    hi = [max(q[i] for q in pts) for i in range(3)]
    ext = [hi[i] - lo[i] for i in range(3)]
    caja = [p["ancho"] / 100, p["fondo"] / 100, p["alto"] / 100]
    # el eje más largo de la malla va al eje más largo de la caja, y así con los otros dos
    malla_orden = sorted(range(3), key=lambda i: ext[i], reverse=True)
    caja_orden = sorted(range(3), key=lambda i: caja[i], reverse=True)
    R = Matrix(((0, 0, 0), (0, 0, 0), (0, 0, 0)))
    for a, b in zip(malla_orden, caja_orden):
        R[b][a] = 1
    if R.determinant() < 0:
        b = caja_orden[2]
        R[b][malla_orden[2]] = -1
    raiz.rotation_euler = R.to_euler()
    pts = _vertices(nuevos)
    lo = [min(q[i] for q in pts) for i in range(3)]
    hi = [max(q[i] for q in pts) for i in range(3)]
    fondo = hi[1] - lo[1]
    lado = max(hi[0] - lo[0], hi[2] - lo[2]) / 40 or 0.001
    frente = [q for q in pts if q[1] < lo[1] + fondo * 0.25]
    atras = [q for q in pts if q[1] > hi[1] - fondo * 0.25]
    if frente and atras and _celdas(frente, 0, 2, lado) < _celdas(atras, 0, 2, lado) * 0.75:
        largo = 0 if (hi[0] - lo[0]) >= (hi[2] - lo[2]) else 2      # media vuelta en torno a su largo
        giro = Matrix.Rotation(math.pi, 3, "X" if largo == 0 else "Z")
        raiz.rotation_euler = (giro @ raiz.rotation_euler.to_matrix()).to_euler()
        pts = _vertices(nuevos)
        lo = [min(q[i] for q in pts) for i in range(3)]
        hi = [max(q[i] for q in pts) for i in range(3)]
    # sin deformar: que el largo calce con el de la caja
    eje = caja_orden[0]
    s = caja[eje] / max(1e-6, hi[eje] - lo[eje])
    raiz.scale = (s, s, s)


def _base_y_salida(pts):
    """En una llave: el centro de su base (lo más bajo), su radio, la punta de la salida (lo más lejos de la base, de la
    mitad para arriba: la palanca queda más abajo y más cerca) y su alto."""
    z0 = min(q.z for q in pts)
    h = max(q.z for q in pts) - z0
    base = [q for q in pts if q.z < z0 + h * 0.06]
    bx0, bx1 = min(q.x for q in base), max(q.x for q in base)
    by0, by1 = min(q.y for q in base), max(q.y for q in base)
    centro = Vector(((bx0 + bx1) / 2, (by0 + by1) / 2, z0))
    arriba = [q for q in pts if q.z > z0 + h * 0.45] or pts
    punta = max(arriba, key=lambda q: (q.x - centro.x) ** 2 + (q.y - centro.y) ** 2)
    return centro, max(bx1 - bx0, by1 - by0) / 2, punta, h


def asentar_llave(raiz, nuevos, p):
    """La llave de Meshy en su lugar: la salida hacia el frente (−Y) y la BASE, no el centro de su caja, donde va la base de
    una llave (lavaplatos.base_de_llave): sobre la cubierta, detrás de la cubeta. Antes se centraba la caja entera y, como
    la salida es larga, la base quedaba en medio de la taza (Iga, 26-11-2026)."""
    pts = _vertices(nuevos)
    if not pts:
        return raiz
    centro, radio, punta, h = _base_y_salida(pts)
    dx, dy = punta.x - centro.x, punta.y - centro.y
    if math.hypot(dx, dy) > h * 0.15:      # tiene salida: se gira en torno a la vertical hasta que mire al frente
        raiz.rotation_euler = (0, 0, -math.pi / 2 - math.atan2(dy, dx))
        pts = _vertices(nuevos)
        centro, radio, punta, h = _base_y_salida(pts)
    destino = lv.base_de_llave(PLAN["piezas"], p, radio * 100)
    if destino:
        objetivo = Vector((X(destino[0]), Y(destino[1]), Z(destino[2])))
    else:                                   # sin cubeta: atrás al centro de su caja, como la llave de Blender
        (x0, x1), (y0, y1), (z0, z1) = rangos(p)
        objetivo = Vector(((x0 + x1) / 2, y1 - radio, z0))
    raiz.location = objetivo - centro
    return raiz


def importar_glb(p):
    """Pieza de Meshy ya a escala exacta (base en 0, centrada): se asienta en el centro-abajo de su caja. Una manilla se
    orienta hacia su puerta y una llave se asienta por su base (asentar_llave)."""
    antes = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=p["glb"])
    nuevos = [o for o in bpy.data.objects if o not in antes]
    raiz = bu.vacio(p["id"])
    for o in nuevos:
        if o.parent not in nuevos:
            bu.emparentar(o, raiz)
    if es_montada(p):
        orientar_montada(raiz, nuevos, p)
    elif lv.es_llave(p):
        return asentar_llave(raiz, nuevos, p)
    elif p.get("rotar"):      # la misma pieza de Meshy puesta de otro modo (una manilla vertical usada en horizontal)
        raiz.rotation_euler.y = math.radians(p["rotar"])
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in nuevos if o.type == "MESH" for c in o.bound_box]
    lo = Vector((min(q.x for q in pts), min(q.y for q in pts), min(q.z for q in pts)))
    hi = Vector((max(q.x for q in pts), max(q.y for q in pts), max(q.z for q in pts)))
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    if es_montada(p):     # centrada en su caja y con los soportes apoyados en la puerta (la cara de atrás de la caja)
        destino = Vector(((x0 + x1) / 2, y1, (z0 + z1) / 2))
        origen = Vector(((lo.x + hi.x) / 2, hi.y, (lo.z + hi.z) / 2))
    else:
        destino = Vector(((x0 + x1) / 2, (y0 + y1) / 2, z0))
        origen = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    raiz.location = destino - origen
    return raiz


def t_organica(p):
    if p.get("glb") and Path(p["glb"]).exists():
        return importar_glb(p)
    # sin Meshy (modo IA + Blender, o una pieza que falló): una aproximación con geometría
    forma = p.get("forma") or "caja"
    if forma == "cuello_cisne":
        return t_llave(p)
    if forma in ("barra", "pomo", "perfil"):
        return t_tirador(p)
    if forma in ("cilindro", "conica"):
        return cilindro_en(p["id"], *rangos(p), mat(p), eje_largo(p), 0.65 if forma == "conica" else None)
    if forma == "cojin":
        return t_cojin(p)
    return bu.caja(p["id"], *rangos(p), mat(p), 0.004, uv(p))


TIPOS = {"panel": t_panel, "cubierta": t_cubierta, "carcasa": t_carcasa, "puerta": t_puerta, "cajon": t_cajon,
         "repisa": t_repisa, "rejilla": t_rejilla, "pata": t_pata, "cilindro": t_cilindro, "tirador": t_tirador,
         "vidrio": t_vidrio, "cubeta": t_cubeta, "llave": t_llave, "cojin": t_cojin, "organica": t_organica, "codigo": t_codigo}

# ---------------- ajustes antes de armar ----------------

def bisagra_por_manilla(piezas):
    """La bisagra va en el lado contrario a la manilla: una puerta con la manilla en su borde izquierdo abre con la bisagra
    a la derecha. Si el plan (o la ficha) dijo otra cosa, manda la manilla, que es lo que se ve en la foto. Devuelve los
    cambios hechos, para avisar."""
    cambios = []
    for d in [x for x in piezas if x.get("tipo") == "puerta" and x.get("bisagra") in ("izquierda", "derecha")]:
        manillas = [x for x in piezas if x.get("padre") == d["id"] and x.get("tipo") in ("tirador", "organica", "codigo")]
        if not manillas or d["ancho"] <= 0:
            continue
        cx = sum(m["x"] + m["ancho"] / 2 for m in manillas) / len(manillas)
        rel = (cx - d["x"]) / d["ancho"]
        lado = "derecha" if rel < 0.4 else "izquierda" if rel > 0.6 else None
        if lado and lado != d["bisagra"]:
            cambios.append(f"{d.get('nombre') or d['id']}: la bisagra pasó a la {lado} (la manilla está al otro lado)")
            d["bisagra"] = lado
    return cambios


for cambio in bisagra_por_manilla(PLAN["piezas"]):
    avisos.append(cambio)

# El borde de una cubeta va a ras de la superficie de la cubierta que la recibe: el plan a veces lo deja en la cara de abajo
# de la cubierta y el lavaplatos se ve hundido. Se conserva su profundidad.
for c in [p for p in PLAN["piezas"] if p["tipo"] == "cubeta"]:
    for t in [p for p in PLAN["piezas"] if p["tipo"] == "cubierta"]:
        if c["x"] < t["x"] + t["ancho"] and c["x"] + c["ancho"] > t["x"] and c["y"] < t["y"] + t["fondo"] and c["y"] + c["fondo"] > t["y"]:
            arriba = t["z"] + t["alto"]
            if abs(c["z"] + c["alto"] - arriba) > 0.05:
                c["z"] = round(arriba - c["alto"], 2)
            break

# La llave se apoya en la cubierta detrás de la cubeta y su salida mira al frente, sobre la taza: en los planes de antes
# (o en uno corregido a mano) su caja podía quedar entera sobre la taza y la llave quedaba parada en medio de ella.
for cambio in lv.acomodar_llaves(PLAN["piezas"]):
    avisos.append(cambio)

# ---------------- armar ----------------
objs, raices = {}, {}
for p in PLAN["piezas"]:
    f = TIPOS.get(p["tipo"])
    if not f:
        avisos.append(f"{p['id']}: tipo desconocido «{p['tipo']}», se omitió")
        continue
    try:
        objs[p["id"]] = f(p)
        objs[p["id"]].name = p["id"]
    except Exception as e:  # una pieza rota no tumba el mueble entero
        avisos.append(f"{p['id']}: {e}")

# la cubierta se cala donde va una cubeta (la cubeta se hunde en ella)
for c in [p for p in PLAN["piezas"] if p["tipo"] == "cubeta" and p["id"] in objs]:
    (cx0, cx1), (cy0, cy1), (cz0, cz1) = rangos(c)
    for t in [p for p in PLAN["piezas"] if p["tipo"] == "cubierta" and p["id"] in objs]:
        (tx0, tx1), (ty0, ty1), (tz0, tz1) = rangos(t)
        if cx0 < tx1 and cx1 > tx0 and cy0 < ty1 and cy1 > ty0 and cz1 > tz0 - 0.01:
            try:
                bu.restar(objs[t["id"]], bu.caja("calado", (cx0 + 0.004, cx1 - 0.004), (cy0 + 0.004, cy1 - 0.004),
                                                 (tz0 - 0.05, tz1 + 0.05), GRIS))
            except Exception as e:
                avisos.append(f"{t['id']}: no se pudo calar ({e})")

# y todo lo fijo que la cubeta atraviesa (una división, el techo de la carcasa, un travesaño): si no, se ve la pared
# cruzando el lavaplatos. Lo que se mueve no se toca (se movería con el hueco).
FIJOS = ("panel", "carcasa", "repisa", "rejilla", "codigo")
for c in [p for p in PLAN["piezas"] if p["tipo"] == "cubeta" and p["id"] in objs]:
    (cx0, cx1), (cy0, cy1), (cz0, cz1) = rangos(c)
    for t in [p for p in PLAN["piezas"] if p["tipo"] in FIJOS and not p.get("animar") and p["id"] in objs]:
        (tx0, tx1), (ty0, ty1), (tz0, tz1) = rangos(t)
        if cx0 < tx1 and cx1 > tx0 and cy0 < ty1 and cy1 > ty0 and cz0 - 0.01 < tz1 and cz1 + 0.06 > tz0:
            try:
                bu.restar(objs[t["id"]], bu.caja("hueco_cubeta", (cx0 - 0.002, cx1 + 0.002), (cy0 - 0.002, cy1 + 0.002),
                                                 (cz0 - 0.01, cz1 + 0.06), GRIS))
            except Exception as e:
                avisos.append(f"{t['id']}: no se pudo calar para la cubeta ({e})")

# ---------------- tela: la trama a su medida y las sombras horneadas (decisión 042) ----------------
# Antes de las articulaciones: con todo cerrado, que es como se ve el mueble.
if TELAS:
    tapiz.terminar(list(TELAS.values()), avisos)

# ---------------- articulaciones ----------------
ABRE = math.radians(100)
ABATE = math.radians(80)
piezas_visor = []
TEXTOS = {
    "puerta": ("Abrir", "Cerrar", "abierta", "cerrada"),
    "cajon": ("Sacar", "Guardar", "afuera", "adentro"),
    "repisa": ("Sacar", "Poner", "afuera", "puesta"),
    "rejilla": ("Sacar", "Poner", "afuera", "puesta"),
}
for p in PLAN["piezas"]:
    o = objs.get(p["id"])
    if not o or not p.get("animar"):
        continue
    (x0, x1), (y0, y1), (z0, z1) = rangos(p)
    tipo = p["tipo"]
    if tipo == "puerta":
        bis = p.get("bisagra") or "izquierda"
        if bis == "izquierda":
            piv, ruta, i, fin_val = (x0, y1, z0), "rotation_euler", 2, -ABRE
        elif bis == "derecha":
            piv, ruta, i, fin_val = (x1, y1, z0), "rotation_euler", 2, ABRE
        elif bis == "abajo":
            piv, ruta, i, fin_val = (x0, y1, z0), "rotation_euler", 0, ABATE
        elif bis == "arriba":
            piv, ruta, i, fin_val = (x0, y1, z1), "rotation_euler", 0, -ABATE
        else:
            continue
        clip, fin = f"abrir_{p['id']}", 30
    elif tipo in ("cajon", "repisa", "rejilla"):
        piv, ruta, i = (0, 0, 0), "location", 1
        fin_val = -(y1 - y0) * (0.75 if tipo == "cajon" else 0.6)
        clip, fin = f"sacar_{p['id']}", 24
    else:
        continue
    raiz = bu.vacio(f"articulacion_{p['id']}", piv)
    bu.emparentar(o, raiz)
    bu.accion(raiz, clip, ruta, i, [(0, 0), (fin, fin_val)])
    raices[p["id"]] = raiz
    si, no, on, off = TEXTOS[tipo if tipo in TEXTOS else "repisa"]
    piezas_visor.append({"id": p["id"], "clip": clip, "fin": fin, "si": si, "no": no, "titulo": p.get("nombre") or p["id"],
                         "on": on, "off": off, **({"requiere": p["requiere"]} if p.get("requiere") else {})})

# lo que va montado en otra pieza (un tirador en su puerta) se mueve con ella
for p in PLAN["piezas"]:
    o = objs.get(p["id"])
    padre = p.get("padre")
    if o and padre and padre != p["id"] and (padre in raices or padre in objs):
        destino = raices.get(padre) or objs[padre]
        hijo = raices.get(p["id"]) or o
        bu.emparentar(hijo, destino)

# un «requiere» que apunta a una pieza que no se mueve no sirve: se borra
ids_mov = {x["id"] for x in piezas_visor}
for x in piezas_visor:
    if x.get("requiere") and x["requiere"] not in ids_mov:
        x.pop("requiere")

escena.frame_start, escena.frame_end = 0, 30
glb = SALIDA / "modelo.glb"
bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", export_animations=True, export_animation_mode="ACTIONS",
                          export_apply=True, export_image_format="JPEG", export_jpeg_quality=86)

# medidas del modelo armado, cerrado
for r in raices.values():
    if r.animation_data:
        r.animation_data.action = None
    r.rotation_euler = (0, 0, 0)
    r.location = r.location
bpy.context.view_layer.update()
pts = [o.matrix_world @ Vector(c) for o in bpy.data.objects if o.type == "MESH" for c in o.bound_box]
medido = {}
if pts:
    lo = [min(q[i] for q in pts) for i in range(3)]
    hi = [max(q[i] for q in pts) for i in range(3)]
    medido = {"ancho": round((hi[0] - lo[0]) * 100, 1), "fondo": round((hi[1] - lo[1]) * 100, 1), "alto": round((hi[2] - lo[2]) * 100, 1)}
(SALIDA / "piezas.json").write_text(json.dumps(piezas_visor, ensure_ascii=False, indent=1), encoding="utf-8")
(SALIDA / "medidas.json").write_text(json.dumps({"plan": M, "medido_cm": medido, "avisos": avisos}, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"[aureo] {glb.name} {glb.stat().st_size / 1e6:.2f} MB · {len(objs)} piezas · {len(piezas_visor)} se mueven · avisos: {len(avisos)}")
for a in avisos:
    print("[aureo] aviso:", a)
