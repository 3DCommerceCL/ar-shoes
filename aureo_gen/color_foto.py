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
        es_inserto = mt.get("textura") == "ratan"
        # solo lo que está en la cara del frente y es ancho: un tablero de adentro o un poste de 2 cm toma el color de
        # lo que tiene delante o al lado (las repisas de bambú de la vitrina Klik salían grises, del marco)
        caras = [p for p in piezas if p.get("material") == mt["id"] and (p["y"] < 0.5 or p.get("inserto"))
                 and min(p["ancho"], p["alto"]) >= 3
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
