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

print("sobre soportes hacia adentro (mueble TV de FurniMesh: dos marcos de bronce, sin costados)")
m = convertir_frente({"patas": {"tipo": "soportes", "alto": 11 / 50, "postes": True, "soportes": [0.24, 0.76]},
                      "organizacion": "niveles", "columnas": [], "lateral": 0.0,
                      "niveles": [{"alto": 0.5, "contenido": "cajones", "divisiones": [0.25, 0.5, 0.75], "cantidad": 4},
                                  {"alto": 0.5, "contenido": "abierto", "divisiones": [], "cantidad": 0}]},
                     {"ancho": 200, "alto": 50})
ok(m["patas"]["tipo"] == "soportes" and m["patas"]["soportes_x"] == [48.0, 152.0], "los soportes quedan en cm")
ok(m["patas"]["postes"] is False, "con soportes no hay postes, aunque la medición diga que sí")
t = texto_medicion(m)
ok("NO pongas costados" in t and "48, 152" in t and "MARCO" not in t, "el plan recibe dónde van y que no lleva costados")
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza("poste_fl", "pata", 0, 0, 0, 4, 47, 48), pieza("poste_fr", "pata", 196, 0, 0, 4, 47, 48),
                   pieza("costado_cajones", "panel", 0, 0, 30.5, 2, 47, 17.5),
                   pieza("soporte_izq", "panel", 46, 0, 0, 4, 47, 48, material="bronce"),
                   pieza("repisa", "repisa", 0, 0, 11, 200, 47, 2), pieza("cubierta", "cubierta", 0, 0, 48, 200, 47, 2)]}
frentes.ajustar(plan, m)
ok(de(plan, "poste_fl") is None and de(plan, "poste_fr") is None, "salen los postes de los extremos")
ok(de(plan, "soporte_izq") is not None and de(plan, "costado_cajones") is not None and de(plan, "repisa") is not None,
   "quedan los soportes, el costado del cuerpo de cajones y la repisa")
m2 = convertir_frente({"patas": {"tipo": "soportes", "alto": 0.2, "postes": False, "soportes": []}, "organizacion": "niveles",
                       "columnas": [], "lateral": 0.0, "niveles": [{"alto": 1, "contenido": "abierto", "divisiones": [], "cantidad": 0}]},
                      {"ancho": 100, "alto": 50})
ok(m2["patas"]["tipo"] == "patas", "soportes sin posiciones vale como patas")

print("frentes con huecos en una franja de cajones")
m = {"organizacion": "niveles", "niveles": [{"nivel": 1, "z0": 29, "z1": 50, "contenido": "cajones", "divisiones_x": [], "cantidad": 3}]}
plan = {"medidas": {"ancho": 150, "fondo": 40, "alto": 50}, "materiales": [],
        "piezas": [pieza("cajon_1", "cajon", 0, 0, 29, 45, 38, 18), pieza("cajon_2", "cajon", 55, 0, 29, 40, 38, 18),
                   pieza("cajon_3", "cajon", 105, 0, 29, 45, 38, 18), pieza("tirador_2", "tirador", 69, -2.5, 37, 12, 2.5, 1.2, padre="cajon_2"),
                   pieza("pletina", "panel", 48, -1.5, 0, 3, 1.5, 50, material="bronce"),
                   pieza("cubierta", "cubierta", 0, 0, 47, 150, 40, 3)]}
frentes.huecos_en_frentes(plan["piezas"], m)
c = sorted([q for q in plan["piezas"] if q["tipo"] == "cajon"], key=lambda q: q["x"])
ok(abs(c[0]["x"]) < 0.01 and abs(c[-1]["x"] + c[-1]["ancho"] - 150) < 0.01, "los cajones van de borde a borde")
ok(all(abs(b["x"] - a["x"] - a["ancho"] - 0.3) < 0.02 for a, b in zip(c, c[1:])), "entre cajones queda solo la junta")
t = de(plan, "tirador_2")
ok(abs(t["x"] + 6 - (c[1]["x"] + c[1]["ancho"] / 2)) < 0.5, "el tirador sigue al centro de su cajón")
ok(frentes.huecos_en_frentes(plan["piezas"], m) == [], "una segunda vuelta no cambia nada")
plan["piezas"].append(pieza("nicho_panel", "panel", 46, 0, 29, 8, 1.8, 18))
plan["piezas"][0]["ancho"] = 40
ok(frentes.huecos_en_frentes(plan["piezas"], m) == [], "un hueco tapado por un panel del frente se respeta")

print("aros de pletina (forma marco) que abrazan el mueble")
m = convertir_frente({"patas": {"tipo": "soportes", "alto": 0.2, "postes": False, "soportes": [0.25, 0.75], "ancho_soporte": 0.025},
                      "organizacion": "niveles", "columnas": [], "lateral": 0.0,
                      "niveles": [{"alto": 1, "contenido": "cajones", "divisiones": [], "cantidad": 4}]}, {"ancho": 200, "alto": 50})
ok(m["patas"]["soportes_ancho"] == 5.0 and "de 5 cm de ancho" in texto_medicion(m), "el ancho de la pletina llega al plan")
ok('forma "marco"' in texto_medicion(m), "el plan sabe que un aro que abraza el mueble es una pata «marco»")
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza("cubierta", "cubierta", 0, 0, 47, 200, 47, 2),
                   pieza("aro_izq", "pata", 47.5, -1.5, 0, 5, 50, 51, material="bronce", forma="marco"),
                   pieza("taco", "panel", 48, 10, 20, 3, 5, 5)]}
frentes.ajustar(plan, m)
a = de(plan, "aro_izq")
ok(a is not None and a["alto"] == 51, "el aro no se recorta bajo la cubierta")
ok(de(plan, "taco") is not None, "lo que queda dentro del aro no se borra: el aro es hueco")

plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza("caja", "carcasa", 0, 0, 25, 200, 47, 25), pieza("repisa", "repisa", 0, 0, 9, 200, 47, 4),
                   pieza("aro", "pata", 50, 0, 1, 5, 47, 49, material="bronce", forma="marco")]}
frentes.ajustar(plan)
a = de(plan, "aro")
ok(a["z"] == 0 and a["z"] + a["alto"] >= 51.5 and a["y"] <= -1.5 and a["y"] + a["fondo"] >= 48.5,
   "el aro arranca en el piso y pasa por encima, delante y detrás del cuerpo (no en el mismo plano)")
from aureo_gen import color_foto
import numpy as np, tempfile, pathlib
from PIL import Image
img = np.full((520, 2040, 3), 255, np.uint8)
img[20:250, 20:2020] = 40      # cuerpo de cajones: z 25 a 48 (alto 50 = 500 px desde la fila 20)
img[330:420, 20:2020] = 40     # repisa: z 10 a 19
img[0:20, 500:550] = 180       # el aro asoma arriba, angosto
img[420:520, 500:550] = 180    # y baja al piso
f = pathlib.Path(tempfile.mkdtemp()) / "frontal.png"
Image.fromarray(img).save(f)
pf = color_foto.perfil_vertical(f, 52)
ok(pf and [x["tipo"] for x in pf] == ["abierto", "lleno", "abierto", "lleno", "abierto"], "el perfil ve dos franjas llenas y tres abiertas")
ok(pf and abs(pf[3]["z0"] - 10) < 0.6 and abs(pf[1]["z0"] - 27) < 0.6, "y las ubica en cm desde el piso")
mm = {"organizacion": "niveles", "niveles": [{"nivel": 1, "z0": 25, "z1": 50, "contenido": "cajones", "cantidad": 4, "divisiones_x": []}],
      "patas": {"tipo": "soportes", "alto_cm": 23.0}}
from aureo_gen.planificar import encajar_en_perfil
av = encajar_en_perfil(mm, pf)
ok(mm["patas"]["alto_cm"] == pf[3]["z0"] and abs(mm["niveles"][0]["z0"] - pf[1]["z0"]) < 0.01, "las patas y los bordes se corren al perfil")
macizo = pathlib.Path(tempfile.mkdtemp()) / "m.png"
Image.fromarray(np.where(np.arange(520)[:, None, None] < 500, 40, 255).astype(np.uint8).repeat(2040, 1).repeat(3, 2)).save(macizo)
ok(color_foto.perfil_vertical(macizo, 50) is None, "un mueble macizo no tiene perfil (no hay nada que corregir)")

print("niveles medidos a ojo que no calzan con el perfil de píxeles")
pf = [{"tipo": "abierto", "z0": 47.9, "z1": 50.0}, {"tipo": "lleno", "z0": 24.9, "z1": 47.9},
      {"tipo": "abierto", "z0": 18.9, "z1": 24.9}, {"tipo": "lleno", "z0": 9.3, "z1": 18.9}, {"tipo": "abierto", "z0": 0.0, "z1": 9.3}]
mm = {"organizacion": "niveles", "patas": {"tipo": "soportes", "alto_cm": 23.0},
      "niveles": [{"nivel": 1, "z0": 35.1, "z1": 50, "contenido": "cajones", "cantidad": 4, "divisiones_x": [50, 100, 150]},
                  {"nivel": 2, "z0": 28.6, "z1": 35.1, "contenido": "abierto", "cantidad": 0, "divisiones_x": []},
                  {"nivel": 3, "z0": 23, "z1": 28.6, "contenido": "fijo", "cantidad": 0, "divisiones_x": []},
                  {"nivel": 4, "z0": 0, "z1": 23, "contenido": "patas", "cantidad": 0, "divisiones_x": []}]}
from aureo_gen.planificar import encajar_en_perfil
encajar_en_perfil(mm, pf)
ok([(n["contenido"], n["z0"], n["z1"]) for n in mm["niveles"]] ==
   [("cajones", 24.9, 47.9), ("abierto", 18.9, 24.9), ("fijo", 9.3, 18.9), ("patas", 0.0, 9.3)], "se rearman desde las franjas")
ok(mm["niveles"][0]["cantidad"] == 4 and mm["niveles"][0]["divisiones_x"] == [50, 100, 150],
   "y el contenido de arriba es el que vio la IA")
ok(mm["patas"]["alto_cm"] == 9.3 and mm.get("sobresale_cm") == 2.1, "patas y lo que sobresale, de los píxeles")
bien = {"organizacion": "niveles", "patas": {"tipo": "soportes", "alto_cm": 9.0},
        "niveles": [{"nivel": 1, "z0": 26, "z1": 48, "contenido": "cajones", "cantidad": 4, "divisiones_x": []},
                    {"nivel": 2, "z0": 18, "z1": 26, "contenido": "abierto", "cantidad": 0, "divisiones_x": []},
                    {"nivel": 3, "z0": 9, "z1": 18, "contenido": "fijo", "cantidad": 0, "divisiones_x": []}]}
encajar_en_perfil(bien, pf)
ok([(n["z0"], n["z1"]) for n in bien["niveles"]] == [(24.9, 47.9), (18.9, 24.9), (9.3, 18.9)],
   "si calzan, solo se corren los bordes")

print("tableros donde la imagen muestra el fondo")
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "perfil": [{"tipo": "abierto", "z0": 47.9, "z1": 50.0}, {"tipo": "lleno", "z0": 24.9, "z1": 47.9},
                   {"tipo": "abierto", "z0": 18.9, "z1": 24.9}, {"tipo": "lleno", "z0": 9.3, "z1": 18.9},
                   {"tipo": "abierto", "z0": 0.0, "z1": 9.3}],
        "piezas": [pieza("repisa_inf", "repisa", 0, 0, 0, 200, 47, 4.2), pieza("repisa_sup", "repisa", 0, 0, 14.7, 200, 47, 4.2),
                   pieza("cubierta", "cubierta", 0, 0, 46.1, 200, 47, 1.8), pieza("taco", "panel", 0, 0, 2, 20, 47, 3)]}
frentes.ajustar(plan)
ok(de(plan, "repisa_inf")["z"] == 9.3, "la repisa que estaba en el piso sube a la franja llena")
ok(de(plan, "repisa_sup")["z"] == 14.7 and de(plan, "cubierta")["z"] == 46.1, "lo que ya estaba en una franja llena no se mueve")
ok(de(plan, "taco")["z"] == 2, "lo angosto no cuenta como tablero")

print("cajón corrido hacia arriba en su hueco (mueble TV: 0,9 cm abajo y 0 arriba)")
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza("piso", "panel", 1.8, 0, 24.0, 196.4, 47, 1.8), pieza("cubierta", "cubierta", 1.8, 0, 46.1, 196.4, 47, 1.8),
                   pieza("cajon_1", "cajon", 1.8, 0, 26.7, 47.6, 43.4, 19.4),
                   pieza("tirador_1", "tirador", 11.9, -1.5, 35.6, 23.8, 1.5, 1.2, padre="cajon_1", forma="barra"),
                   pieza("puerta_sobre", "puerta", 60, 0, 23.6, 40, 1.8, 22.5)]}
frentes.ajustar(plan)
c = de(plan, "cajon_1")
ok(abs(c["z"] - 26.1) < 0.01 and abs(c["z"] + c["alto"] - 45.8) < 0.01, "el cajón queda con 0,3 cm de junta arriba y abajo")
t = de(plan, "tirador_1")
ok(abs((t["z"] + t["alto"] / 2) - (c["z"] + c["alto"] / 2)) < 0.3, "el tirador sigue al centro del cajón")
ok(de(plan, "puerta_sobre")["z"] == 23.6, "una puerta sobrepuesta (tapa el canto del piso) no se toca")
antes = copy.deepcopy(plan)
ok(frentes.ajustar(plan) == [] and plan == antes, "una segunda vuelta no cambia nada")

print("cuerpo macizo con cajones metidos en él")
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza("cuerpo", "panel", 0, 0, 25.7, 200, 47, 22.2)]
                  + [pieza(f"cajon_{i}", "cajon", 50 * i, 0, 25.7, 50, 45, 22.2) for i in range(4)]
                  + [pieza("tirador_0", "tirador", 15, -2, 35.9, 20, 2, 1.2, padre="cajon_0", forma="barra"),
                     pieza("repisa", "repisa", 0, 0, 9.3, 200, 47, 9.8)]}
frentes.ajustar(plan)
c = de(plan, "cuerpo")
ok(c["tipo"] == "carcasa" and c["espesor"] == 1.8, "el bloque pasa a caja hueca")
caj = sorted([q for q in plan["piezas"] if q["tipo"] == "cajon"], key=lambda q: q["x"])
ok(abs(caj[0]["x"] - 2.1) < 0.03 and abs(caj[-1]["x"] + caj[-1]["ancho"] - 197.9) < 0.03, "los cajones quedan dentro de los costados")
ok(all(abs(q["z"] - 27.8) < 0.01 and abs(q["z"] + q["alto"] - 45.8) < 0.01 for q in caj), "con la misma junta arriba y abajo")
ok(all(abs(b["x"] - a["x"] - a["ancho"] - 0.3) < 0.02 for a, b in zip(caj, caj[1:])), "y entre ellos")
ok(de(plan, "repisa")["tipo"] == "repisa", "la repisa gruesa sin frentes no se toca")
antes = copy.deepcopy(plan)
ok(frentes.ajustar(plan) == [] and plan == antes, "una segunda vuelta no cambia nada")

print("la cara de arriba de un tablero, vista desde un poco más alto, no es grosor")
img = np.full((500, 2000, 3), 255, np.uint8)
img[20:250, :] = 60             # cuerpo: z 25 a 48
img[310:410, :] = 48            # repisa: z 9 a 19 ...
img[310:337, :] = 75            # ... con su cara de arriba más clara (27 px)
img[310, :] = 40                # y la línea oscura del canto
f = pathlib.Path(tempfile.mkdtemp()) / "frontal.png"
Image.fromarray(img).save(f)
pf = color_foto.perfil_vertical(f, 50)
rep = [b for b in pf if b["tipo"] == "lleno"][-1]
ok(abs(rep.get("cara_arriba", 0) - 27 * 50 / 390) < 0.3, "se mide la faja clara de arriba de la repisa")  # 390 px = 50 cm
ok("CARA DE ARRIBA" in color_foto.texto_perfil(pf), "y el plan sabe que no es grosor")
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [], "perfil": pf,
        "piezas": [pieza("repisa", "repisa", 0, 0, rep["z0"], 200, 47, rep["z1"] - rep["z0"])]}
frentes.ajustar(plan)
r = de(plan, "repisa")
ok(abs(r["alto"] - (rep["z1"] - rep["z0"] - rep["cara_arriba"])) < 0.01 and r["z"] == rep["z0"], "la repisa queda con el grosor de su frente")
antes = copy.deepcopy(plan)
ok(frentes.ajustar(plan) == [] and plan == antes, "una segunda vuelta no cambia nada")

print("el frente de una repisa medido en la esquina, antes de la diagonal de la profundidad")
img = np.full((520, 2040, 3), 255, np.uint8)
img[20:250, 20:2020] = 60                    # cuerpo de frente, sin perspectiva (400 px = 50 cm: 8 px = 1 cm)
img[380:420, 20:2020] = 48                   # frente de la repisa: 40 px = 5 cm
for c in range(20, 2020):                    # la cara de arriba, en diagonal desde cada esquina hasta 6 cm
    sube = min(60, min(c - 20, 2019 - c) * 3)
    img[380 - sube:380, c] = 70
f = pathlib.Path(tempfile.mkdtemp()) / "frontal.png"
Image.fromarray(img).save(f)
pf = color_foto.perfil_vertical(f, 50)
rep = [b for b in pf if b["tipo"] == "lleno"][-1]
grosor = rep["z1"] - rep["z0"] - rep.get("cara_arriba", 0)
ok(abs(grosor - 5.0) < 0.3, f"el frente mide 5 cm en la esquina (midió {grosor:.1f})")
cuerpo = [b for b in pf if b["tipo"] == "lleno"][0]
ok(not cuerpo.get("cara_arriba"), "un cuerpo sin diagonal no tiene cara de arriba")

print("paredes repetidas de una carcasa y el tramo de atrás de un aro dibujado aparte")
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza("caja", "carcasa", 0, 0, 25.7, 200, 47, 22.2, espesor=1.8),
                   pieza("costado", "panel", 0, 1.8, 25.7, 1.8, 43.4, 22.2), pieza("fondo", "panel", 0, 45.2, 25.7, 200, 1.8, 19.3),
                   pieza("piso", "panel", 1.8, 1.8, 24.8, 196.4, 43.4, 1.8), pieza("division", "panel", 99, 1.8, 27.5, 1.8, 43, 18.6),
                   pieza("aro", "pata", 51.5, -1.5, 0, 5, 50, 50, material="bronce", forma="marco"),
                   pieza("apoyo", "panel", 58, 22, 11, 2.5, 3, 14.6, material="bronce"),
                   pieza("barra_lejos", "panel", 100, 22, 11, 2.5, 3, 14.6, material="bronce")]}
frentes.ajustar(plan)
ok(all(de(plan, i) is None for i in ("costado", "fondo", "piso")), "las paredes repetidas de la carcasa no van")
ok(de(plan, "division") is not None, "una división de adentro sí va")
ok(de(plan, "apoyo") is None and de(plan, "barra_lejos") is not None, "el apoyo pegado al aro no va; uno lejos, sí")

print("un cajón largo con dos manillas (mueble TV: 3 cajones, el del centro con 2)")
m = convertir_frente({"patas": {"tipo": "soportes", "alto": 0.19, "postes": False, "soportes": [0.27, 0.76], "ancho_soporte": 0.025},
                      "organizacion": "niveles", "columnas": [], "lateral": 0.0,
                      "niveles": [{"alto": 0.6, "contenido": "cajones", "divisiones": [0.27, 0.76], "cantidad": 3, "manillas": [1, 2, 1]},
                                  {"alto": 0.4, "contenido": "abierto", "divisiones": [], "cantidad": 0, "manillas": []}]},
                     {"ancho": 200, "alto": 50})
ok(m["niveles"][0]["manillas"] == [1, 2, 1], "la medición guarda las manillas de cada frente")
t = texto_medicion(m)
ok("manillas por frente de izquierda a derecha: 1, 2, 1" in t and "juntas entre frentes en x = 54, 152" in t, "y el plan las recibe con las juntas")
mal = convertir_frente({"patas": {"tipo": "ninguno", "alto": 0, "postes": False, "soportes": [], "ancho_soporte": 0},
                        "organizacion": "niveles", "columnas": [], "lateral": 0.0,
                        "niveles": [{"alto": 1, "contenido": "cajones", "divisiones": [], "cantidad": 3, "manillas": [1, 2]}]},
                       {"ancho": 100, "alto": 50})
ok(mal["niveles"][0]["manillas"] == [], "manillas que no calzan con la cantidad de frentes no se usan")
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza(f"cajon_{i}", "cajon", 1.8 + 49.1 * i, 0, 30, 48.8, 45, 18) for i in range(4)]
                  + [pieza(f"tirador_{i}", "tirador", 1.8 + 49.1 * i + 18, -1.5, 38, 13, 1.5, 1.2, padre=f"cajon_{i}", forma="barra")
                     for i in range(4)]}
m["niveles"][0]["z0"], m["niveles"][0]["z1"] = 29, 49
frentes.juntas_medidas(plan["piezas"], m)
caj = sorted([q for q in plan["piezas"] if q["tipo"] == "cajon"], key=lambda q: q["x"])
ok(len(caj) == 3, f"los 4 cajones del plan quedan en 3 (quedaron {len(caj)})")
centro = caj[1]
ok(sum(1 for q in plan["piezas"] if q.get("padre") == centro["id"]) == 2, "el del centro conserva sus 2 manillas")
ok(abs(centro["x"] - 54.15) < 0.02 and abs(centro["x"] + centro["ancho"] - 151.85) < 0.02, "y va de la junta medida de la izquierda a la de la derecha")
ok(frentes.juntas_medidas(plan["piezas"], m) == [], "una segunda vuelta no cambia nada")

print("un frente de 4 cm no es un cajón")
mm = {"organizacion": "niveles", "niveles": [{"nivel": 1, "z0": 25.7, "z1": 47.9, "contenido": "cajones", "cantidad": 4,
                                              "divisiones_x": [51.4, 144.6, 148.6], "manillas": []}]}
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza("cajon_1", "cajon", 0, 0, 25.7, 51.4, 47, 22.2), pieza("cajon_2", "cajon", 51.4, 0, 25.7, 93.2, 47, 22.2),
                   pieza("cajon_3", "cajon", 144.6, 0, 25.7, 4.0, 47, 22.2), pieza("cajon_4", "cajon", 148.6, 0, 25.7, 51.4, 47, 22.2),
                   pieza("tirador_3", "tirador", 145.6, -3, 34.8, 2, 3, 1.2, padre="cajon_3", forma="barra"),
                   pieza("tirador_2a", "tirador", 69.7, -3, 34.8, 12, 3, 1.2, padre="cajon_2", forma="barra"),
                   pieza("tirador_2b", "tirador", 119.1, -3, 34.8, 12, 3, 1.2, padre="cajon_2", forma="barra")]}
frentes.juntas_medidas(plan["piezas"], mm)
caj = sorted([q for q in plan["piezas"] if q["tipo"] == "cajon"], key=lambda q: q["x"])
ok(len(caj) == 3 and de(plan, "cajon_3") is None and de(plan, "tirador_3") is None, "el de 4 cm y su manilla no van")
ok(abs(caj[1]["x"] + caj[1]["ancho"] - caj[2]["x"]) < 0.05 and abs(caj[2]["x"] + caj[2]["ancho"] - 200) < 0.05, "su vecino cubre su lugar, sin hueco")
ok(sum(1 for q in plan["piezas"] if q.get("padre") == caj[1]["id"]) == 2, "y el cajón del centro sigue con sus 2 manillas")

print("cajones sueltos, sin un cuerpo que los encierre")
mm = {"organizacion": "niveles", "niveles": [{"nivel": 1, "z0": 25.7, "z1": 47.9, "contenido": "cajones", "cantidad": 3,
                                              "divisiones_x": [53.6, 147.8], "manillas": [1, 2, 1]}]}
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza("c1", "cajon", 0, 0, 25.7, 53.6, 47, 22.2), pieza("c2", "cajon", 53.6, 0, 25.7, 94.2, 47, 22.2),
                   pieza("c3", "cajon", 147.8, 0, 25.7, 52.2, 47, 22.2),
                   pieza("t2a", "tirador", 73.6, -2, 35.9, 13, 2, 1.2, padre="c2", forma="barra"),
                   pieza("t2b", "tirador", 109.8, -2, 35.9, 13, 2, 1.2, padre="c2", forma="barra")]}
frentes.ajustar(plan, mm)
cajas = [q for q in plan["piezas"] if q["tipo"] == "carcasa"]
ok(len(cajas) == 1 and cajas[0]["z"] == 25.7 and cajas[0]["alto"] == 22.2, "se les pone su caja, del alto de la franja")
caj = sorted([q for q in plan["piezas"] if q["tipo"] == "cajon"], key=lambda q: q["x"])
ok(all(q["z"] > 25.7 and q["z"] + q["alto"] < 47.9 and q["fondo"] <= 47 - 1.8 - 0.5 + 0.01 for q in caj), "los cajones van dentro de la caja")
ok(abs(caj[0]["x"] + caj[0]["ancho"] - 53.45) < 0.02 and abs(caj[2]["x"] - 147.95) < 0.02, "con las juntas donde se midieron")
antes = copy.deepcopy(plan)
ok(frentes.ajustar(plan, mm) == [] and plan == antes, "una segunda vuelta no cambia nada")

c = de(plan, "c2")
ts = sorted([q for q in plan["piezas"] if q.get("padre") == "c2"], key=lambda q: q["x"])
ok(all(abs((q["x"] + q["ancho"] / 2) - (c["x"] + c["ancho"] * (i + 0.5) / 2)) < 0.05 for i, q in enumerate(ts)),
   "las 2 manillas del cajón largo quedan a un cuarto y a tres cuartos de su ancho")

print("cajones por delante de una caja abierta al frente, y juntas que van detrás de los aros")
mm = {"organizacion": "niveles", "niveles": [{"nivel": 1, "z0": 25.7, "z1": 47.9, "contenido": "cajones", "cantidad": 3,
                                              "divisiones_x": [50, 150], "manillas": [1, 2, 1]}]}
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza("caja", "carcasa", 0, 0, 25.7, 200, 47, 20.4, espesor=1.8),
                   pieza("c1", "cajon", 0, 0, 25.7, 50, 45, 19.4), pieza("c2", "cajon", 50, 0, 25.7, 100, 45, 19.4),
                   pieza("c3", "cajon", 150, 0, 25.7, 50, 45, 19.4),
                   pieza("aro_i", "pata", 51, -1.5, 0, 6, 50, 50, material="bronce", forma="marco"),
                   pieza("aro_d", "pata", 149, -1.5, 0, 6, 50, 50, material="bronce", forma="marco")]}
frentes.ajustar(plan, mm)
caj = sorted([q for q in plan["piezas"] if q["tipo"] == "cajon"], key=lambda q: q["x"])
ok(all(q["x"] >= 1.8 and q["x"] + q["ancho"] <= 198.2 and q["z"] >= 27.5 and q["z"] + q["alto"] <= 44.3 for q in caj),
   "los cajones van dentro de la caja, no por delante de sus cantos")
ok(abs(caj[0]["x"] + caj[0]["ancho"] - 50.7) < 0.05 and abs(caj[1]["x"] - 57.3) < 0.05 and abs(caj[2]["x"] - 155.3) < 0.05, "los cajones terminan antes de cada aro: al abrirse no lo atraviesan")
divs = [q for q in plan["piezas"] if q["id"].startswith("division_tras_")]
ok(len(divs) == 2 and all(d["tipo"] == "panel" and d["ancho"] == 6 and d["z"] == 27.5 for d in divs), "detrás de cada aro va una división fija de madera")
antes = copy.deepcopy(plan)
ok(frentes.ajustar(plan, mm) == [] and plan == antes, "una segunda vuelta no cambia nada")
sobre = {"medidas": {"ancho": 80, "fondo": 40, "alto": 80}, "materiales": [],
         "piezas": [pieza("caja", "carcasa", 0, 1.8, 10, 80, 38.2, 70, espesor=1.8),
                    pieza("puerta", "puerta", 0, 0, 10, 80, 1.8, 70)]}
frentes.ajustar(sobre)
ok(de(sobre, "puerta")["x"] == 0 and de(sobre, "puerta")["ancho"] == 80, "una puerta sobrepuesta (la caja empieza detrás) no se toca")

print("las piezas que agregan las reglas son piezas completas")
from aureo_gen.planificar import costo_estimado
mm = {"organizacion": "niveles", "niveles": [{"nivel": 1, "z0": 25.7, "z1": 47.9, "contenido": "cajones", "cantidad": 3,
                                              "divisiones_x": [54, 152], "manillas": [1, 2, 1]}]}
plan = {"medidas": {"ancho": 200, "fondo": 47, "alto": 50}, "materiales": [],
        "piezas": [pieza("c1", "cajon", 0, 0, 25.7, 54, 47, 22.2), pieza("c2", "cajon", 54, 0, 25.7, 98, 47, 22.2),
                   pieza("c3", "cajon", 152, 0, 25.7, 48, 47, 22.2),
                   pieza("aro_i", "pata", 51, -1.5, 0, 6, 50, 50, material="bronce", forma="marco"),
                   pieza("aro_d", "pata", 149, -1.5, 0, 6, 50, 50, material="bronce", forma="marco")]}
for q in plan["piezas"]:
    q["metodo"] = "blender"
frentes.ajustar(plan, mm)
nuevas = [q for q in plan["piezas"] if q["id"].startswith(("division_tras_", "cuerpo_nivel_"))]
ok(len(nuevas) == 3 and all("metodo" in q and "animar" in q for q in nuevas), "la caja y las divisiones nuevas traen todos sus campos")
try:
    costo_estimado(plan, [])
    ok(True, "y el costo estimado se calcula con ellas")
except Exception as e:
    ok(False, f"y el costo estimado se calcula con ellas ({e!r})")

print("lo que va sobre la cubierta, para la vista desde arriba (el lavaplatos no se borra)")
from aureo_gen.planificar import _sobre_la_cubierta
t = _sobre_la_cubierta({"respuestas": [{"id": "cubetas", "valor": "1"}, {"id": "escurridor", "valor": "sí"}, {"id": "llave", "valor": "sí"}]})
ok("1 stainless steel sink basin" in t and "drainer" in t and "faucet" in t, "cubeta, escurridor y llave")
ok(_sobre_la_cubierta({"respuestas": [{"id": "cubetas", "valor": "0"}, {"id": "llave", "valor": "no"}]}) == "", "un mueble sin lavaplatos no pide nada")
ok("faucet (tap)." in _sobre_la_cubierta(None, {"tiene_grifo": True}), "solo la llave, sin hablar de una cubeta")

print("\ntodo bien" if not fallas else f"\n{len(fallas)} fallas")
sys.exit(1 if fallas else 0)
