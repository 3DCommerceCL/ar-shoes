"""Pruebas sin Blender del cambio de textura (Iga, 27-11): los ajustes, la máscara del tapiz, la lista de texturas y
qué trabajos se pueden retexturar.   python -m aureo_gen.pruebas_texturas"""
import io
import json
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

tmp = Path(tempfile.mkdtemp())
import os
os.environ["AUREO_DATOS"] = str(tmp)
from aureo_gen import servicio as s  # noqa: E402

fallas = []


def ok(c, que):
    print(("  ok  " if c else "  MAL ") + que)
    if not c:
        fallas.append(que)


def glb_con_color(img):
    """Un GLB mínimo con un material y su imagen de color (sin malla: basta para leer la textura)."""
    b = io.BytesIO()
    img.save(b, "PNG")
    png = b.getvalue() + b"\0" * ((4 - len(b.getvalue()) % 4) % 4)
    j = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(png)}],
         "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": len(b.getvalue())}],
         "images": [{"bufferView": 0, "mimeType": "image/png"}], "textures": [{"source": 0}],
         "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}]}
    t = json.dumps(j).encode()
    t += b" " * ((4 - len(t) % 4) % 4)
    cuerpo = struct.pack("<II", len(t), 0x4E4F534A) + t + struct.pack("<II", len(png), 0x004E4942) + png
    return b"glTF" + struct.pack("<II", 2, 12 + len(cuerpo)) + cuerpo


print("ajustes")
a = s.ajustes_textura({"brillo": 9, "matiz": -500, "escala": "x", "relieve": None})
ok(a["brillo"] == 1.6 and a["matiz"] == -180 and a["escala"] == 1.0 and a["relieve"] == 0.35, "se recortan a su rango y lo raro vale lo de siempre")

print("la lista de texturas")
t = s.texturas()
ok(len(t) >= 1 and all({"id", "nombre", "muestra_cm"} <= set(x) for x in t), f"{len(t)} texturas con nombre y medida")

print("la máscara del tapiz: lo casi negro (las patas) queda fuera")
img = Image.new("RGB", (256, 256), (62, 64, 70))
img.paste((18, 18, 18), (20, 20, 80, 120))      # una isla negra: las patas
img.paste((10, 10, 10), (200, 200, 201, 201))   # un puntito suelto: no cuenta
glb = tmp / "m.glb"
glb.write_bytes(glb_con_color(img))
ok(s.color_de_glb(glb).size == (256, 256), "lee la imagen de color del GLB")
parte = s.mascara_tapiz(glb, tmp / "m.png", 40)
m = np.asarray(Image.open(tmp / "m.png"))
ok(m[60, 50] < 50 and m[200, 150] > 200 and m[200, 200] > 200, "las patas fuera, el tapiz y el puntito dentro")
ok(0.85 < parte < 0.95, f"parte con textura {parte}")
ok(s.mascara_tapiz(glb, tmp / "m0.png", 0) == 1.0, "umbral 0: todo el mueble")

print("qué se puede retexturar")
d = {"id": "t-261127-aaaaaa", "nombre": "N" * 79, "estado": "listo", "origen": {}, "plan": {}, "entrada": {}}
s.carpeta(d["id"]).mkdir(parents=True, exist_ok=True)
s.escribir(d)
try:
    s.retexturar(d["id"], {"tela": "lino"})
    ok(False, "un mueble de Blender no se retextura")
except ValueError:
    ok(True, "un mueble de Blender no se retextura")
d["origen"] = {"demo_aureo": "x"}
s.escribir(d)
(s.carpeta(d["id"]) / "resultado").mkdir(parents=True, exist_ok=True)
(s.carpeta(d["id"]) / "resultado" / "modelo.glb").write_bytes(glb.read_bytes())
for b, que in (({"tela": "no-existe"}, "una textura que no existe"), ({}, "sin textura ni colores")):
    try:
        s.retexturar(d["id"], b)
        ok(False, f"rechaza {que}")
    except ValueError:
        ok(True, f"rechaza {que}")
s.hilo_retexturar = lambda *a: None        # sin Blender: solo se mira el trabajo nuevo
n = s.retexturar(d["id"], {"tela": "lino"})
ok(len(n["nombre"]) <= 80 and n["nombre"].endswith(" · con lino"), f"el nombre cabe y dice la tela ({len(n['nombre'])})")
ok(n["origen"]["retexturado_de"] == d["id"] and s.es_desde_foto(n), "queda como versión del original y fuera de la biblioteca de piezas")
ok(s.leer(d["id"])["estado"] == "listo", "el original no se toca")

print("\ntodo bien" if not fallas else f"\n{len(fallas)} fallas")
sys.exit(1 if fallas else 0)
