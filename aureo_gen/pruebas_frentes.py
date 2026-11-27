"""Pruebas de aureo_gen.frentes (sin Blender ni IA): python -m aureo_gen.pruebas_frentes  (desde ar-shoes)."""
import copy
import sys

from aureo_gen import frentes
from aureo_gen.planificar import aplicar_medicion, convertir_frente, texto_medicion

fallas = []


def ok(cond, que):
    print(("  ok  " if cond else "  MAL ") + que)
    if not cond:
        fallas.append(que)


def pieza(i, tipo, x, y, z, ancho, fondo, alto, material="mad", **extra):
    p = {"id": i, "nombre": i, "tipo": tipo, "metodo": "blender", "x": x, "y": y, "z": z, "ancho": ancho, "fondo": fondo,
         "alto": alto, "material": material, "animar": tipo in ("puerta", "cajon"), "bisagra": "ninguna", "padre": "",
         "requiere": "", "espesor": 0, "forma": "", "igual_a": "", "descripcion": "", "prompt_imagen": "", "detalle": "medio",
         "cantidad": 0, "codigo": ""}
    p.update(extra)
    return p


def de(plan, i):
    return next((p for p in plan["piezas"] if p["id"] == i), None)


def traslapan(a, b):
    return min(a["x"] + a["ancho"], b["x"] + b["ancho"]) > max(a["x"], b["x"]) and min(a["z"] + a["alto"], b["z"] + b["alto"]) > max(a["z"], b["z"])


def buffet():
    """Como el Argés de Amoble: cubierta de 7 cm, patas de 8,5, dos puertas con ratán y pomos de 5 cm que se chocan."""
    return {"medidas": {"ancho": 76, "fondo": 36, "alto": 87},
            "materiales": [{"id": "mad", "nombre": "Roble claro", "tipo": "madera", "color": "#c8a47a", "textura": "madera"},
                           {"id": "mat_ratan", "nombre": "Ratán natural", "tipo": "madera", "color": "#e6d9bf", "textura": "ninguna"}],
            "piezas": [pieza("cubierta", "cubierta", 0, 0, 79.9, 76, 36, 7.1),
                       pieza("costado_izq", "panel", 0, 1.8, 8.5, 1.8, 34.2, 71.4),
                       pieza("costado_der", "panel", 74.2, 1.8, 8.5, 1.8, 34.2, 71.4),
                       pieza("faja", "panel", 1.8, 0, 79.5, 72.4, 1.8, 0.8),
                       pieza("puerta_izq", "puerta", 1.8, 0, 8.5, 36.05, 1.8, 70, bisagra="izquierda"),
                       pieza("puerta_der", "puerta", 38.15, 0, 8.5, 36.05, 1.8, 70, bisagra="derecha"),
                       pieza("ratan_izq", "panel", 8.1, 0.2, 16, 23.4, 0.6, 50, "mat_ratan", padre="puerta_izq"),
                       pieza("pomo_izq", "tirador", 33.55, -2.4, 40, 5, 2.4, 5, "mad", padre="puerta_izq", forma="pomo"),
                       pieza("pomo_der", "tirador", 37.45, -2.4, 40, 5, 2.4, 5, "mad", padre="puerta_der", forma="pomo"),
                       pieza("pata_fi", "pata", 0, 0, 0, 4.5, 4.5, 8.5, forma="cuadrada"),
                       pieza("pata_fd", "pata", 71.5, 0, 0, 4.5, 4.5, 8.5, forma="cuadrada"),
                       pieza("pata_ti", "pata", 0, 31.5, 0, 4.5, 4.5, 8.5, forma="cuadrada"),
                       pieza("pata_td", "pata", 71.5, 31.5, 0, 4.5, 4.5, 8.5, forma="cuadrada")]}


print("manillas, paneles rebajados, cubierta y ratán")
plan = buffet()
avisos = frentes.ajustar(plan)
pi, pd = de(plan, "pomo_izq"), de(plan, "pomo_der")
ok(pi["ancho"] == pi["alto"] == 3.0, "un pomo de 5 cm queda de 3")
ok(not traslapan(pi, pd), "los dos pomos del centro ya no se chocan")
d = de(plan, "puerta_izq")
ok(d["x"] + 1.4 <= pi["x"] and pi["x"] + pi["ancho"] <= d["x"] + d["ancho"] - 1.4,"el pomo queda dentro de su puerta, con margen")
ok(abs(pi["y"] + pi["fondo"] - d["y"]) < 0.01, "el pomo se apoya en la cara de la puerta")
r = de(plan, "ratan_izq")
ok(r.get("inserto") and r["y"] >= d["y"] and r["y"] + r["fondo"] <= d["y"] + d["fondo"], "el ratán va rebajado dentro del grosor de la puerta")
ok(d["x"] + 1 <= r["x"] and r["x"] + r["ancho"] <= d["x"] + d["ancho"] - 1, "y deja marco a los lados")
c = de(plan, "cubierta")
ok(c["alto"] == 3.0 and abs(c["z"] + c["alto"] - 87) < 0.01, "la cubierta de 7 cm queda de 3, arriba")
ok(de(plan, "riel_cubierta") is not None and de(plan, "faja") is None, "el resto es un riel (la faja fina sobra)")
ok(abs(de(plan, "costado_izq")["z"] + de(plan, "costado_izq")["alto"] - c["z"]) < 0.01, "los costados suben hasta la cubierta")
ok(next(m for m in plan["materiales"] if m["id"] == "mat_ratan")["textura"] == "ratan", "el material «Ratán» se arma calado")
antes = copy.deepcopy(plan)
ok(frentes.ajustar(plan) == [] and plan == antes, "una segunda vuelta no cambia nada")

print("mueble de marco (patas que suben como postes)")
plan = buffet()
m = convertir_frente({"patas": {"tipo": "patas", "alto": 8.5 / 87, "postes": True}, "organizacion": "niveles", "columnas": [],
                      "lateral": 0.06, "niveles": [{"alto": 1, "contenido": "puertas", "divisiones": [0.5], "cantidad": 2}]},
                     plan["medidas"])
frentes.patas_medidas(plan, m)
aplicar_medicion(plan, m)
frentes.ajustar(plan, m)
c = de(plan, "cubierta")
ok(all(abs(de(plan, i)["alto"] - c["z"]) < 0.01 for i in ("pata_fi", "pata_fd", "pata_ti", "pata_td")), "las patas llegan a la cubierta")
ok(de(plan, "puerta_izq")["x"] >= 4.5 and de(plan, "puerta_der")["x"] + de(plan, "puerta_der")["ancho"] <= 71.5,
   "las puertas van entre los postes")
ok(not traslapan(de(plan, "pomo_izq"), de(plan, "pomo_der")), "los pomos siguen sin chocarse")
s = de(plan, "costado_der")
ok(abs(s["y"] - 4.5) < 0.01 and abs(s["y"] + s["fondo"] - 31.5) < 0.01, "el costado va entre el poste de adelante y el de atrás")
antes = copy.deepcopy(plan)
ok(frentes.ajustar(plan, m) == [] and plan == antes, "una segunda vuelta con la medición no cambia nada")

print("piezas superpuestas")
plan = buffet()
plan["piezas"].append(pieza("poste_tapado", "pata", 72, 31.5, 0, 4, 4, 8.5))
plan["piezas"].append(pieza("costado_alto", "panel", 0, 1.8, 8.5, 1.8, 30, 78.5))
frentes.ajustar(plan)
ok(de(plan, "poste_tapado") is None, "una pata dentro de otra no va")
ok(de(plan, "pata_td") is not None, "la que la contenía se queda")
ok(abs(de(plan, "costado_alto")["z"] + de(plan, "costado_alto")["alto"] - de(plan, "cubierta")["z"]) < 0.01,
   "un costado que se metía en la cubierta termina bajo ella")

print("frente por columnas (puerta | nicho | puerta) y patas medidas")
plan = {"medidas": {"ancho": 152, "fondo": 45, "alto": 55},
        "materiales": [{"id": "mad", "nombre": "Roble", "tipo": "madera", "color": "#c3b091", "textura": "madera"}],
        "piezas": [pieza("cubierta", "cubierta", 0, 0, 53.2, 152, 45, 1.8),
                   pieza("costado_izq", "panel", 0, 1.8, 5.5, 1.8, 43.2, 49.5),
                   pieza("costado_der", "panel", 150.2, 1.8, 5.5, 1.8, 43.2, 49.5),
                   pieza("piso", "panel", 1.8, 1.8, 5.5, 148.4, 41.4, 1.8),
                   pieza("tablero_medio", "panel", 1.8, 1.8, 28.8, 148.4, 41.4, 1.8),
                   pieza("div_1", "panel", 47.1, 1.8, 5.5, 1.8, 41.4, 24.2),
                   pieza("div_2", "panel", 104.9, 1.8, 5.5, 1.8, 41.4, 24.2),
                   pieza("puerta_izq", "puerta", 0, 0, 29.7, 47.1, 1.8, 25.3, bisagra="izquierda"),
                   pieza("puerta_der", "puerta", 104.9, 0, 29.7, 47.1, 1.8, 25.3, bisagra="derecha"),
                   pieza("pomo", "tirador", 44, -2, 40, 1.5, 2, 12, padre="puerta_izq", forma="barra"),
                   pieza("pata_1", "pata", 1.5, 0.5, 0, 1.2, 1.2, 5, "mad", forma="cuadrada"),
                   pieza("pata_2", "pata", 149.3, 0.5, 0, 1.2, 1.2, 5, "mad", forma="cuadrada"),
                   pieza("base_metal", "panel", 0, 0, 5.0, 152, 0.5, 0.5)]}
m = convertir_frente({"patas": {"tipo": "patas", "alto": 0.31, "postes": False}, "organizacion": "columnas", "niveles": [],
                      "lateral": 0.012, "columnas": [
                          {"ancho": 0.32, "pisos": [{"alto": 1, "contenido": "puertas", "cantidad": 1}]},
                          {"ancho": 0.36, "pisos": [{"alto": 0.5, "contenido": "abierto", "cantidad": 0},
                                                    {"alto": 0.5, "contenido": "abierto", "cantidad": 0}]},
                          {"ancho": 0.32, "pisos": [{"alto": 1, "contenido": "puertas", "cantidad": 1}]}]},
                     plan["medidas"])
ok(m["organizacion"] == "columnas" and len(m["columnas"]) == 3 and m["columnas"][-1]["x1"] == 152, "la medición por columnas cubre el ancho")
ok("COLUMNAS" in texto_medicion(m), "el planificador recibe las columnas")
frentes.patas_medidas(plan, m)
ok(aplicar_medicion(plan, m) == [], "la medición por pisos no se aplica a un frente por columnas")
frentes.ajustar(plan, m)
zb = m["patas"]["alto_cm"]
ok(all(abs(de(plan, i)["alto"] - zb) < 0.01 for i in ("pata_1", "pata_2")), f"las patas miden {zb:g} cm")
ok(abs(de(plan, "base_metal")["z"] - (zb - 0.5)) < 0.6, "la base metálica sube con el cuerpo")
ok(de(plan, "tablero_medio") is None, "el tablero que cruzaba las columnas no va")
techo = de(plan, "cubierta")["z"]
for i in ("puerta_izq", "puerta_der"):
    p = de(plan, i)
    ok(abs(p["z"] - zb) < 0.01 and abs(p["z"] + p["alto"] - techo) < 0.01, f"{i} cubre su columna de alto completo")
divs = [p for p in plan["piezas"] if p["tipo"] == "panel" and p["ancho"] <= 3 and 10 < p["x"] < 140]
ok(len(divs) == 2 and all(abs(p["z"] + p["alto"] - techo) < 0.01 for p in divs), "dos divisiones de alto completo")
repisas = [p for p in plan["piezas"] if p["tipo"] == "repisa"]
ok(len(repisas) == 1 and 48 < repisas[0]["x"] < 52, "una repisa en la columna abierta")
barra = de(plan, "pomo")
d = de(plan, "puerta_izq")
ok(d["z"] <= barra["z"] and barra["z"] + barra["alto"] <= d["z"] + d["alto"], "la manilla sigue dentro de su puerta")
antes = copy.deepcopy(plan)
ok(frentes.ajustar(plan, m) == [] and plan == antes, "una segunda vuelta no cambia nada")

print("columna con sus pisos (rack: puerta | nicho, cajón, cajón | puerta)")
plan = {"medidas": {"ancho": 120, "fondo": 30, "alto": 60},
        "materiales": [{"id": "mad", "nombre": "Gris", "tipo": "melamina", "color": "#8c837c", "textura": "ninguna"}],
        "piezas": [pieza("cubierta", "cubierta", 0, 0, 58.2, 120, 30, 1.8),
                   pieza("piso", "panel", 1.8, 1.8, 10, 116.4, 26.4, 1.8),
                   pieza("puerta_izq", "puerta", 0, 0, 10, 44, 1.8, 48.2, bisagra="izquierda"),
                   pieza("puerta_der", "puerta", 76, 0, 10, 44, 1.8, 48.2, bisagra="derecha"),
                   pieza("cajon_grande", "cajon", 44.5, 0, 10, 31, 26, 30),
                   pieza("pomo_1", "tirador", 58.5, -2, 30, 3, 2, 3, padre="cajon_grande", forma="pomo")]}
m = convertir_frente({"patas": {"tipo": "zocalo", "alto": 10 / 60, "postes": False}, "organizacion": "columnas", "niveles": [],
                      "lateral": 0.015, "columnas": [
                          {"ancho": 0.31, "pisos": [{"alto": 1, "contenido": "puertas", "cantidad": 1}]},
                          {"ancho": 0.38, "pisos": [{"alto": 0.4, "contenido": "abierto", "cantidad": 0},
                                                    {"alto": 0.3, "contenido": "cajones", "cantidad": 1},
                                                    {"alto": 0.3, "contenido": "cajones", "cantidad": 1}]},
                          {"ancho": 0.31, "pisos": [{"alto": 1, "contenido": "puertas", "cantidad": 1}]}]},
                     plan["medidas"])
frentes.ajustar(plan, m)
cajones = sorted([p for p in plan["piezas"] if p["tipo"] == "cajon"], key=lambda q: q["z"])
ok(len(cajones) == 2 and cajones[0]["z"] + cajones[0]["alto"] <= cajones[1]["z"], "dos cajones, uno sobre otro")
ok(cajones[1]["z"] + cajones[1]["alto"] < 46, "y el nicho arriba de ellos, abierto")
tab = [p for p in plan["piezas"] if p["tipo"] in ("repisa", "panel") and p["alto"] <= 3 and 37 < p["x"] < 50 and p["ancho"] < 50]
ok(len(tab) == 2, "un tablero bajo el nicho y otro entre los cajones")
pomo = de(plan, "pomo_1")
c0 = de(plan, "cajon_grande")
ok(c0 and c0["z"] <= pomo["z"] and pomo["z"] + pomo["alto"] <= c0["z"] + c0["alto"], "el pomo se fue con su cajón")
antes = copy.deepcopy(plan)
ok(frentes.ajustar(plan, m) == [] and plan == antes, "una segunda vuelta no cambia nada")

print("carcasa hueca y materiales transparentes")
plan = {"medidas": {"ancho": 160, "fondo": 40, "alto": 70},
        "materiales": [{"id": "mad", "nombre": "Encina azul", "tipo": "madera", "color": "#505e69", "textura": "madera"},
                       {"id": "acr", "nombre": "Acrílico transparente", "tipo": "plastico", "color": "#dde3e8", "textura": "ninguna"}],
        "piezas": [pieza("carcasa", "carcasa", 0, 1.8, 7, 160, 38.2, 61.2, espesor=1.8),
                   pieza("division_1", "panel", 39.1, 1.8, 8.8, 1.8, 36.4, 59.4),
                   pieza("repisa_fija", "repisa", 2, 1.8, 36, 37, 34, 1.8)]}
frentes.ajustar(plan)
ok(de(plan, "division_1") is not None and de(plan, "repisa_fija") is not None, "lo que va dentro de una carcasa se queda")
ok(next(m for m in plan["materiales"] if m["id"] == "acr")["tipo"] == "vidrio", "el acrílico transparente se arma como vidrio")

print("medición vieja (el zócalo como último nivel)")
m = convertir_frente({"lateral": 0.02, "niveles": [{"alto": 0.9, "contenido": "puertas", "divisiones": [], "cantidad": 2},
                                                     {"alto": 0.1, "contenido": "zocalo", "divisiones": [], "cantidad": 0}]},
                     {"ancho": 80, "alto": 100})
ok(m["patas"]["tipo"] == "zocalo" and m["patas"]["alto_cm"] == 10 and m["niveles"][-1]["z1"] == 10, "el zócalo pasa a patas.zocalo")

print("\ntodo bien" if not fallas else f"\n{len(fallas)} fallas")
sys.exit(1 if fallas else 0)
