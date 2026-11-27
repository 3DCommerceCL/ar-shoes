"""
El color de cada material sacado de la imagen limpia, no del hex que escribe la IA (Iga, 26-11-2026: el buffet Moscú de
Espacio Hogar es azul marino y la IA puso un azul grisáceo claro, #5f7080).

La imagen limpia tiene la proporción real del mueble, de frente y sobre fondo blanco: cada pieza del frente (puertas,
cajones, paneles al frente, insertos) cae en un rectángulo conocido de la imagen. Se toma la mediana de los píxeles del
centro de esos rectángulos (sin lo que va encima: manillas, insertos) y ese es el color del material. Un material que no
se ve de frente (el interior) queda como lo puso la IA.
"""
from pathlib import Path

import numpy as np
from PIL import Image


def _caja_mueble(rgb):
    """El rectángulo del mueble en la imagen: lo que no es fondo blanco."""
    no_blanco = (rgb.min(axis=2) < 235) | (rgb.max(axis=2) - rgb.min(axis=2) > 18)
    filas, cols = np.where(no_blanco)
    if len(filas) < 100:
        return None
    return cols.min(), filas.min(), cols.max() + 1, filas.max() + 1


def _hex(c):
    return "#" + "".join(f"{int(round(v)):02x}" for v in c)


def muestrear(plan, frontal: Path, alto_imagen=None):
    """Cambia el color de los materiales que se ven de frente por el de la imagen. Devuelve los cambios hechos."""
    try:
        rgb = np.asarray(Image.open(frontal).convert("RGB")).astype(np.float32)
    except Exception:
        return []
    caja = _caja_mueble(rgb)
    if not caja:
        return []
    bx0, by0, bx1, by1 = caja
    A, H = plan["medidas"]["ancho"], alto_imagen or plan["medidas"]["alto"]
    sx, sz = (bx1 - bx0) / A, (by1 - by0) / H

    def rect(p, margen=0.2):
        """Los píxeles del centro de la cara de la pieza (x, z en cm → columna, fila de la imagen)."""
        mx, mz = p["ancho"] * margen, p["alto"] * margen
        c0, c1 = int(bx0 + (p["x"] + mx) * sx), int(bx0 + (p["x"] + p["ancho"] - mx) * sx)
        f0, f1 = int(by1 - (p["z"] + p["alto"] - mz) * sz), int(by1 - (p["z"] + mz) * sz)
        return max(0, f0), max(0, c0), min(rgb.shape[0], f1), min(rgb.shape[1], c1)

    piezas = plan["piezas"]
    por_id = {p["id"]: p for p in piezas}

    def chica(p):         # lo que tapa una parte de su frente (una manilla, un inserto), no una moldura que lo cubre entero
        par = por_id.get(p.get("padre"))
        return not par or p["ancho"] * p["alto"] < 0.6 * par["ancho"] * par["alto"]

    encima = [p for p in piezas if (p.get("padre") and chica(p)) or p["tipo"] in ("tirador", "llave")]
    avisos = []
    for mt in plan.get("materiales") or []:
        mascara_encima = np.zeros(rgb.shape[:2], bool)      # lo de otro material que va encima (el mismo es del mismo color)
        for p in encima:
            if p.get("material") != mt["id"]:
                f0, c0, f1, c1 = rect(p, 0.0)
                mascara_encima[max(0, f0 - 2):f1 + 2, max(0, c0 - 2):c1 + 2] = True
        if mt.get("tipo") in ("vidrio", "espejo", "cromo"):
            continue
        # un metal angosto (un soporte de bronce de 4 cm, un perfil) brilla y la IA lo ubica a un par de cm de donde
        # está: la franja que se mide cae en la madera de al lado y el bronce salía negro (mueble TV FurniMesh, 27-11)
        es_inserto = mt.get("textura") == "ratan"
        # solo lo que está en la cara del frente y es ancho: un tablero de adentro o un poste de 2 cm toma el color de
        # lo que tiene delante o al lado (las repisas de bambú de la vitrina Klik salían grises, del marco)
        caras = [p for p in piezas if p.get("material") == mt["id"] and (p["y"] < 0.5 or p.get("inserto"))
                 and min(p["ancho"], p["alto"]) >= (8 if mt.get("tipo") == "metal" else 3)
                 and p["tipo"] in ("puerta", "cajon", "panel", "cubierta", "pata") and (bool(p.get("inserto")) == es_inserto)]
        # primero las caras sin un panel de otro material encima (la puerta de ratán del Argés es casi toda ratán: su
        # marco solo, mal calzado con la imagen, aclaraba la madera)
        con_inserto = {p.get("padre") for p in piezas if p.get("inserto") and p.get("material") != mt["id"]}
        puras = [p for p in caras if p["id"] not in con_inserto]
        pix = []
        for p in (puras if sum(p["ancho"] * p["alto"] for p in puras) >= 150 else caras):
            f0, c0, f1, c1 = rect(p, 0.2 if p["tipo"] != "pata" else 0.3)
            if f1 - f0 < 3 or c1 - c0 < 3:
                continue
            trozo = rgb[f0:f1, c0:c1]
            libre = ~mascara_encima[f0:f1, c0:c1] if not es_inserto else np.ones(trozo.shape[:2], bool)
            pix.append(trozo[libre])
        if not pix:
            continue
        pix = np.concatenate(pix)
        pix = pix[(pix.min(axis=1) < 245)]          # sin lo que quedó blanco (fondo, reflejos)
        if len(pix) < 200:
            continue
        if es_inserto:      # el ratán: el color de la hebra (lo claro), no la mezcla con los huecos
            lum = pix.mean(axis=1)
            pix = pix[lum >= np.percentile(lum, 70)]
        color = _hex(np.median(pix, axis=0))
        if color.lower() != str(mt.get("color", "")).lower():
            avisos.append(f"«{mt.get('nombre')}»: color de la foto {color} (la IA había puesto {mt.get('color')}).")
            mt["color"] = color
    return avisos


def perfil_vertical(frontal: Path, alto):
    """Las franjas horizontales del mueble medidas por píxeles en la imagen limpia (fondo blanco, proporción real): dónde
    está lleno y dónde se ve el fondo a través, entre tableros (Iga, 27-11: la IA puso las repisas del mueble TV de
    FurniMesh a 23 cm y en la foto están a 9). Un tramo de menos de 0,6 cm se suma al de arriba.
    -> [{"tipo": "lleno" | "parcial" | "abierto", "z0", "z1"}] de arriba hacia abajo (cm desde el piso), o None si no hay
    ninguna franja abierta (un mueble macizo: los píxeles no dicen nada que la medición no sepa)."""
    rgb = np.asarray(Image.open(frontal).convert("RGB")).astype(np.int16)
    caja = _caja_mueble(rgb)
    if not caja or not alto:
        return None
    c0, f0, c1, f1 = caja
    no_blanco = (rgb.min(axis=2) < 235) | (rgb.max(axis=2) - rgb.min(axis=2) > 18)
    frac = no_blanco[f0:f1, c0:c1].mean(axis=1)
    alto_px = f1 - f0
    clase = np.where(frac > 0.6, 0, np.where(frac < 0.15, 2, 1))
    tramos, ini = [], 0
    for i in range(1, len(clase) + 1):
        if i == len(clase) or clase[i] != clase[ini]:
            tramos.append([int(clase[ini]), ini, i])
            ini = i
    minimo = max(1, round(0.6 * alto_px / alto))
    juntos = []
    for t in tramos:
        if juntos and (t[2] - t[1] < minimo or juntos[-1][0] == t[0]):
            juntos[-1][2] = t[2]
        else:
            juntos.append(t)
    nombre = {0: "lleno", 1: "parcial", 2: "abierto"}
    z = lambda px: round(float(alto * (alto_px - px) / alto_px), 1)
    # la cara de arriba de cada franja llena: la foto se toma un poco desde arriba y la cubierta de un tablero se ve
    # como una faja más clara sobre su frente. Esa faja no es grosor (la repisa del mueble TV medía 9,8 cm por píxeles y
    # su frente son ~7; Iga, 27-11: «la madera de abajo quedó muy gruesa»)
    lum = rgb[f0:f1, c0:c1].mean(axis=2)
    mascara = no_blanco[f0:f1, c0:c1]
    def luz(i):
        v = lum[i][mascara[i]]
        return float(np.median(v)) if len(v) else 0.0
    def frente_en_esquina(a, b):
        """El grosor del frente medido en los extremos de la franja: ahí el canto vertical es solo el frente, y la
        diagonal que sube hacia adentro es la profundidad vista desde arriba (Iga, 27-11, con la repisa del mueble TV:
        en la esquina mide ~4 cm; la faja clara de arriba daba 7 porque una repisa baja se ve más desde arriba que el
        cuerpo). Se toma el alto ocupado en las primeras columnas de cada lado, se extrapola al borde y vale el menor
        de los dos lados. -> cm, o None si no se puede medir."""
        sub = mascara[a:b]
        cols = np.where(sub.any(axis=0))[0]
        if len(cols) < 20:
            return None
        lados = []
        for paso, inicio in ((1, cols[0]), (-1, cols[-1])):
            ks, hs = [], []
            for k in range(1, 9):
                col = inicio + paso * k
                if 0 <= col < sub.shape[1]:
                    ks.append(k)
                    hs.append(sub[:, col].sum())
            if len(ks) >= 4:
                pend, orig = np.polyfit(ks, hs, 1)
                lados.append(orig)            # en el borde mismo (k = 0)
        if not lados:
            return None
        return float(alto * min(lados) / alto_px)

    salida = []
    for k, a, b in juntos:
        banda = {"tipo": nombre[k], "z0": z(b), "z1": z(a)}
        frente = frente_en_esquina(a, b) if k == 0 and b - a >= 6 else None
        if frente and 1.0 <= frente <= banda["z1"] - banda["z0"] - 1.0:
            banda["cara_arriba"] = round(banda["z1"] - banda["z0"] - frente, 1)
        elif k == 0 and b - a >= 6:
            # sin esquina medible: la faja clara de arriba (la cara de arriba se ve más clara que el frente)
            filas = [luz(i) for i in range(a, b)]
            base = float(np.median(filas[len(filas) // 2:]))
            # arriba puede quedar el borde suavizado contra el fondo blanco (muy claro) y después la línea oscura del
            # canto: los dos se saltan, y no cuentan como cara
            n = 0
            while n < 3 and filas[n] > base + 40:
                n += 1
            borde = n
            if filas[n] <= base + 10:
                n += 1
                borde = n
            while n < len(filas) // 2 and filas[n] > base + 10:
                n += 1
            if n - borde >= 3:          # la cara se mide desde el borde de la franja (los bordes son parte de ella)
                banda["cara_arriba"] = round(float(alto * n / alto_px), 1)
        salida.append(banda)
    return salida if any(s["tipo"] == "abierto" for s in salida) else None


def texto_perfil(perfil):
    if not perfil:
        return ""
    que = {"lleno": "lleno (cuerpo, tableros o frentes)", "abierto": "ABIERTO: se ve el fondo a través, ahí no hay tableros "
           "ni frentes", "parcial": "en parte (patas, soportes, aros o algo angosto)"}
    return ("PERFIL MEDIDO POR PÍXELES en la imagen limpia (exacto, MANDA sobre lo que estimes a ojo), de arriba hacia abajo:\n"
            + "\n".join(f"- z {p['z0']:g} a {p['z1']:g} cm: {que[p['tipo']]}"
                        + (f"; sus {p['cara_arriba']:g} cm de arriba son la CARA DE ARRIBA vista desde un poco más alto, "
                           f"no grosor (el frente llega a z {p['z1'] - p['cara_arriba']:g})" if p.get("cara_arriba") else "")
                        + "." for p in perfil)
            + "\nLos límites de cada nivel, los tableros y el alto de las patas van en estos z.")
