"""
La llave del lavaplatos va donde va en un lavaplatos de verdad (Iga, 26-11-2026, con el mueble de cocina de tres puertas:
la llave quedaba parada en medio de la taza, a la altura de la cubierta). La base se apoya en la cubierta, detrás de la
cubeta, y la salida mira al frente, sobre la taza.

Lo usan el planificador (normalizar: la caja de la llave en el plan, la que dibuja la vista previa de Jarvis) y el
constructor (dónde va la base de la llave de Blender y de la de Meshy). Sin bpy: se prueba con `python -m
aureo_gen.pruebas_lavaplatos`. Todo en cm, en las coordenadas del plan: x hacia la derecha, y hacia atrás (el frente en
y = 0), z hacia arriba.
"""
import re

MARCO = 1.2        # cm: el borde de acero que rodea cada taza (construir.t_cubeta)
HOLGURA = 0.5      # cm: entre la base y la taza, y entre la base y el borde de atrás (la pared)
DETRAS = 3.0       # cm: lo que la base queda detrás de la taza si la cubierta da para más
SOBRE_TAZA = 3.0   # cm: la salida no cae más cerca que esto de los bordes de la taza

_GRIFO = re.compile(r"(?<![\w])(grifo|monomando|llave)(?![\w])", re.IGNORECASE)
_NO_GRIFO = re.compile(r"cerradura|chapa|candado", re.IGNORECASE)


def es_llave(p):
    """Una llave o grifo de lavaplatos: el tipo llave (también cuando Meshy la hizo y pasó a orgánica, «era»), la
    aproximación cuello de cisne o una pieza orgánica o con código que se llama así (no una cerradura con llave)."""
    if p.get("tipo") == "llave" or p.get("era") == "llave" or p.get("forma") == "cuello_cisne":
        return True
    nombre = str(p.get("nombre") or "")
    return p.get("tipo") in ("organica", "codigo") and bool(_GRIFO.search(nombre)) and not _NO_GRIFO.search(nombre)


def _solapa(a, b):
    return (a["x"] < b["x"] + b["ancho"] and a["x"] + a["ancho"] > b["x"]
            and a["y"] < b["y"] + b["fondo"] and a["y"] + a["fondo"] > b["y"])


def cubeta_de(piezas, llave):
    """La cubeta que atiende la llave (la que la tiene sobre su ancho o, si ninguna, la más cercana) y la cubierta que la
    recibe. -> (cubeta, cubierta), con None donde no hay."""
    cubetas = [q for q in piezas if q.get("tipo") == "cubeta"]
    if not cubetas:
        return None, None
    cx = llave["x"] + llave["ancho"] / 2

    def lejos(q):
        return (max(0.0, q["x"] - cx, cx - (q["x"] + q["ancho"])), abs(cx - (q["x"] + q["ancho"] / 2)))

    c = min(cubetas, key=lejos)
    t = next((q for q in piezas if q.get("tipo") == "cubierta" and _solapa(q, c)), None)
    return c, t


def base_de_llave(piezas, llave, radio):
    """(x, y, z) del centro de la base de la llave, en cm; None si el plan no tiene cubeta (entonces manda su caja).
    radio: el de la base, en cm.
    - x: la de su caja (la IA la midió en la foto; con dos tazas suele ir al medio), sin salirse del ancho de la cubeta.
    - y: detrás de la taza, sobre la cubierta: DETRAS cm más atrás que la taza si la cubierta da, y si no, lo más atrás
      que se pueda sin tocar la pared. Si ni así cabe, contra el borde de atrás (sin salirse del mueble), aunque pise la
      taza.
    - z: la cara de arriba de la cubierta; si la base pisa el borde de acero de la cubeta, la de ese borde."""
    c, t = cubeta_de(piezas, llave)
    if not c:
        return None
    radio = max(0.5, float(radio))
    x0, x1 = c["x"] + radio, c["x"] + c["ancho"] - radio
    cx = llave["x"] + llave["ancho"] / 2
    x = min(max(cx, x0), x1) if x0 <= x1 else c["x"] + c["ancho"] / 2
    borde = c["y"] + c["fondo"]                      # donde termina la cubeta (su borde de acero)
    taza = borde - MARCO                             # donde termina la taza, atrás
    atras = (t["y"] + t["fondo"]) if t else borde    # el borde de atrás de la cubierta
    desde, hasta = taza + radio + HOLGURA, atras - radio - HOLGURA
    y = min(max(taza + radio + DETRAS, desde), hasta) if desde <= hasta else max(taza, atras - radio)
    arriba_cubeta = c["z"] + c["alto"]
    z = (t["z"] + t["alto"]) if t else arriba_cubeta
    if y - radio < borde:                            # pisa el borde de acero de la cubeta (que va a ras de la cubierta)
        z = max(z, (t["z"] + t["alto"] if t else arriba_cubeta) + 0.25)
    return round(x, 2), round(y, 2), round(z, 2)


def alcance_de_llave(piezas, llave, y_base, alcance):
    """Cuánto avanza la salida hacia el frente desde la base (cm), sin que caiga fuera de la taza: ni detrás de su borde de
    atrás ni más allá de su borde del frente (con SOBRE_TAZA de margen). Sin cubeta, el que venía."""
    c, _ = cubeta_de(piezas, llave)
    if not c:
        return alcance
    frente, fondo = c["y"] + MARCO + SOBRE_TAZA, c["y"] + c["fondo"] - MARCO - SOBRE_TAZA
    if frente >= fondo:
        return alcance
    return min(max(alcance, y_base - fondo), y_base - frente)


def acomodar_llaves(piezas):
    """La caja de cada llave en el plan va de la salida (adelante, sobre la taza) a la base (atrás, sobre la cubierta y
    detrás de la cubeta), con su largo hacia el frente. Es lo que la vista previa dibuja y lo que el constructor espera.
    Cambia las piezas en su lugar y devuelve los cambios hechos, para avisar."""
    cambios = []
    for p in piezas:
        if not es_llave(p):
            continue
        largo, corto = max(p["ancho"], p["fondo"]), min(p["ancho"], p["fondo"])
        radio = max(1.5, min(3.0, corto * 0.2))
        base = base_de_llave(piezas, p, radio)
        if not base:
            continue
        x, y, z = base
        alcance = alcance_de_llave(piezas, p, y, max(6.0, largo - radio))
        nueva = {"x": round(x - corto / 2, 2), "y": round(y - alcance, 2), "z": round(z, 2),
                 "ancho": round(corto, 2), "fondo": round(alcance + radio, 2)}
        if any(abs(nueva[k] - p[k]) > 1.0 for k in nueva):
            cambios.append(f"{p.get('nombre') or p['id']}: la base quedó sobre la cubierta, detrás de la cubeta, y la "
                           f"salida hacia el frente, sobre la taza.")
        p.update(nueva)
    return cambios
