"""
Pruebas de lavaplatos.py (sin Blender): dónde va la llave de un lavaplatos.

    python aureo_gen/pruebas_lavaplatos.py

Los planes son los de los muebles de cocina hechos en el servidor (cm), con sus piezas de cubierta, cubeta y llave.
"""
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lavaplatos as lv  # noqa: E402

fallas = []


def ok(cond, texto):
    print(("  ok  " if cond else "  MAL ") + texto)
    if not cond:
        fallas.append(texto)


def pieza(id_, tipo, x, y, z, ancho, fondo, alto, **extra):
    return {"id": id_, "nombre": extra.pop("nombre", id_), "tipo": tipo, "x": x, "y": y, "z": z, "ancho": ancho,
            "fondo": fondo, "alto": alto, **extra}


# t-261124-05b042 (la captura de Iga): la caja de la llave entera sobre la taza (y 13 a 35; la cubeta va de 7,8 a 41,3)
TRES_PUERTAS = [
    pieza("cubierta", "cubierta", 0, 0, 83, 100, 50.6, 4),
    pieza("cubeta", "cubeta", 6, 7.8, 66.5, 34, 33.5, 16.5, cantidad=1),
    pieza("escurridor", "codigo", 43, 8, 83.15, 49, 33.5, 0.5, nombre="Escurridor"),
    pieza("llave", "organica", 22, 13, 87, 10, 22, 31, era="llave", forma="cuello_cisne", nombre="Llave cuello de cisne"),
]
# t-261123-d8e026: dos tazas, la llave al medio
DOS_TAZAS = [
    pieza("cubierta", "cubierta", 0, 0, 77, 118, 46.5, 4),
    pieza("cubetas", "cubeta", 28, 6.5, 61, 60, 32, 16, cantidad=2),
    pieza("llave", "llave", 54.5, 18.5, 81, 9, 18, 28, forma="cuello_cisne"),
]
# t-261123-65f0eb: la IA puso el largo de la llave a lo ancho (11 × 6)
DE_LADO = [
    pieza("cubierta", "cubierta", 0, 0, 74.2, 118, 46.5, 3.8),
    pieza("cubeta_doble", "cubeta", 29, 8, 70.4, 50, 32, 3.8),
    pieza("llave_cisne", "llave", 55.5, 19, 78, 11, 6, 33, forma="cuello_cisne"),
]


def base_detras(piezas, llave_id, radio=2.0):
    c, t = lv.cubeta_de(piezas, next(p for p in piezas if p["id"] == llave_id))
    llave = next(p for p in piezas if p["id"] == llave_id)
    x, y, z = lv.base_de_llave(piezas, llave, radio)
    taza = c["y"] + c["fondo"] - lv.MARCO
    return x, y, z, c, t, taza


print("es_llave")
ok(lv.es_llave({"tipo": "llave"}), "el tipo llave")
ok(lv.es_llave({"tipo": "organica", "era": "llave"}), "la de Meshy (era llave)")
ok(lv.es_llave({"tipo": "organica", "forma": "cuello_cisne"}), "la aproximación cuello de cisne")
ok(lv.es_llave({"tipo": "organica", "nombre": "Grifo monomando"}), "una orgánica que se llama grifo")
ok(not lv.es_llave({"tipo": "organica", "nombre": "Cerradura con llave"}), "una cerradura con llave no")
ok(not lv.es_llave({"tipo": "tirador", "nombre": "Manilla"}), "una manilla no")
ok(not lv.es_llave({"tipo": "organica", "nombre": "Llavero decorativo"}), "un llavero no")

print("la llave de la captura (tres puertas, una taza)")
piezas = copy.deepcopy(TRES_PUERTAS)
x, y, z, c, t, taza = base_detras(piezas, "llave")
ok(c["id"] == "cubeta" and t["id"] == "cubierta", "atiende a su cubeta y su cubierta")
ok(taza + 2.0 + lv.HOLGURA <= y <= t["y"] + t["fondo"] - 2.0 - lv.HOLGURA, f"la base detrás de la taza y sin tocar la pared (y={y})")
ok(abs(z - 87) < 0.01, f"apoyada en la cubierta (z={z})")
ok(abs(x - 27) < 0.01, f"x la que midió la IA, dentro del ancho de la cubeta (x={x})")
cambios = lv.acomodar_llaves(piezas)
llave = piezas[-1]
ok(len(cambios) == 1, "avisa el cambio")
ok(abs(llave["y"] + llave["fondo"] - (y + 2.0)) < 0.05, "la caja termina atrás justo detrás de la base")
ok(c["y"] + lv.MARCO < llave["y"] < taza, f"la salida cae sobre la taza (y={llave['y']})")
ok(llave["ancho"] == 10 and llave["alto"] == 31, "conserva su ancho y su alto")
otra = copy.deepcopy(piezas)
ok(lv.acomodar_llaves(otra) == [] and otra == piezas, "una segunda vuelta no cambia nada ni vuelve a avisar")

print("dos tazas")
piezas = copy.deepcopy(DOS_TAZAS)
lv.acomodar_llaves(piezas)
llave = piezas[-1]
ok(abs(llave["x"] + llave["ancho"] / 2 - 59) < 0.01, "la llave sigue al medio de las dos tazas")
ok(llave["y"] + llave["fondo"] > 6.5 + 32, "la base detrás de la cubeta")
ok(abs(llave["z"] - 81) < 0.01, "sobre la cubierta")

print("la llave puesta de lado")
piezas = copy.deepcopy(DE_LADO)
lv.acomodar_llaves(piezas)
llave = piezas[-1]
ok(llave["ancho"] == 6 and llave["fondo"] > 6, f"el largo pasa hacia el frente ({llave['ancho']} × {llave['fondo']})")
ok(llave["y"] + llave["fondo"] > 8 + 32, "la base detrás de la cubeta")
ok(8 + lv.MARCO < llave["y"] < 8 + 32 - lv.MARCO, "la salida sobre la taza")

print("cubierta angosta detrás de la cubeta")
angosta = [pieza("cubierta", "cubierta", 0, 0, 86, 80, 45, 4), pieza("cubeta", "cubeta", 10, 4, 70, 50, 40, 20),
           pieza("llave", "llave", 30, 10, 90, 8, 18, 28)]
x, y, z, c, t, taza = base_detras(angosta, "llave")
ok(taza < y and y + 2.0 <= 45, f"la base entre la taza y la pared, sin salirse del mueble (y={y})")
ok(y - 2.0 < c["y"] + c["fondo"] and abs(z - 90.25) < 0.01, f"pisa el borde de acero y se apoya en él (z={z})")

print("una cubierta ancha: la base no se va al fondo")
ancha = [pieza("cubierta", "cubierta", 0, 0, 86, 120, 65, 4), pieza("cubeta", "cubeta", 10, 5, 70, 50, 40, 20),
         pieza("llave", "llave", 30, 10, 90, 8, 18, 28)]
x, y, z, c, t, taza = base_detras(ancha, "llave")
ok(abs(y - (taza + 2.0 + lv.DETRAS)) < 0.01, f"a {lv.DETRAS:g} cm de la taza (y={y})")

print("una llave fuera del ancho de la cubeta")
fuera = copy.deepcopy(TRES_PUERTAS)
fuera[-1]["x"] = 70
x, *_ = base_detras(fuera, "llave")
ok(6 + 2.0 <= x <= 40 - 2.0, f"vuelve al ancho de la cubeta (x={x})")

print("sin cubeta")
sola = [pieza("llave", "llave", 0, 0, 0, 8, 18, 28)]
ok(lv.base_de_llave(sola, sola[0], 2) is None and lv.acomodar_llaves(sola) == [] and sola[0]["y"] == 0,
   "no se toca: manda su caja")

print("el ejemplo a mano (mueble de cocina)")
ej = json.loads((Path(__file__).resolve().parent / "ejemplos" / "mueble_cocina.json").read_text(encoding="utf-8"))
piezas = copy.deepcopy(ej["piezas"])
lv.acomodar_llaves(piezas)
cub = next(p for p in piezas if p["tipo"] == "cubeta")
llave = next(p for p in piezas if lv.es_llave(p))
ok(llave["y"] + llave["fondo"] > cub["y"] + cub["fondo"], "la base detrás de la cubeta")
ok(cub["y"] < llave["y"] < cub["y"] + cub["fondo"], "la salida sobre la taza")

print()
if fallas:
    print(f"{len(fallas)} fallas")
    sys.exit(1)
print("todo bien")
