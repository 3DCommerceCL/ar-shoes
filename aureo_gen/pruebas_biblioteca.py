"""
Pruebas de la biblioteca de piezas y de reutilizar lo que Meshy ya modeló (servicio.py, sin Blender ni red).

    python -m aureo_gen.pruebas_biblioteca          (desde la carpeta ar-shoes)

Arma trabajos de mentira en una carpeta temporal (AUREO_DATOS), con GLB mínimos de las medidas que se quieran.
"""
import json
import os
import shutil
import struct
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="aureo-biblio-"))
os.environ["AUREO_DATOS"] = str(TMP)
from aureo_gen import planificar as pl  # noqa: E402
from aureo_gen import servicio as sv  # noqa: E402

fallas = []


def ok(cond, texto):
    print(("  ok  " if cond else "  MAL ") + texto)
    if not cond:
        fallas.append(texto)


def glb_caja(ruta: Path, ancho, alto, fondo):
    """Un GLB válido con un triángulo que abarca la caja (m, glTF: x ancho, y alto, z fondo)."""
    pts = [(-ancho / 2, 0, -fondo / 2), (ancho / 2, alto, -fondo / 2), (-ancho / 2, alto, fondo / 2)]
    binario = b"".join(struct.pack("<fff", *p) for p in pts)
    gltf = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                           "min": [-ancho / 2, 0, -fondo / 2], "max": [ancho / 2, alto, fondo / 2]}],
            "bufferViews": [{"buffer": 0, "byteLength": len(binario)}], "buffers": [{"byteLength": len(binario)}]}
    sv.gltf_scale.escribir_glb(ruta, gltf, binario)


def pieza(id_, nombre, tipo, metodo="blender", **extra):
    base = {"id": id_, "nombre": nombre, "tipo": tipo, "metodo": metodo, "x": 0, "y": 0, "z": 0, "ancho": 10, "fondo": 10,
            "alto": 10, "material": "acero", "animar": False, "bisagra": "ninguna", "padre": "", "requiere": "", "espesor": 0,
            "forma": "", "igual_a": "", "descripcion": "", "prompt_imagen": "", "detalle": "medio", "cantidad": 0, "codigo": ""}
    return base | extra


def trabajo(id_, piezas, modeladas, estado="listo", autor="Nico"):
    c = sv.carpeta(id_)
    (c / "piezas").mkdir(parents=True)
    plan = {"nombre": "Mueble de cocina", "medidas": {"ancho": 100, "fondo": 50.6, "alto": 87}, "modo": "hibrido",
            "materiales": [{"id": "acero", "nombre": "Acero", "tipo": "metal", "color": "#cccccc", "textura": "ninguna"}],
            "piezas": piezas}
    sv.escribir({"id": id_, "nombre": "Mueble de cocina", "autor": autor, "creado": sv.ahora(), "estado": estado,
                 "progreso": [], "costo_usd": 0, "plan": plan, "entrada": {"modo": "hibrido", "medidas": plan["medidas"]}})
    for pid, (an, al, fo) in modeladas.items():
        glb_caja(c / "piezas" / f"{pid}_meshy.glb", an * 3, al * 3, fo * 3)     # Meshy entrega en otra escala
        glb_caja(c / "piezas" / f"{pid}.glb", an / 100, al / 100, fo / 100)
        (c / "piezas" / f"{pid}_cerca.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    return plan


def biblioteca():
    return {a["id"]: a for a in (json.loads(f.read_text(encoding="utf-8")) for f in sv.BIBLIOTECA.glob("*/asset.json"))}


try:
    sv.TRABAJOS.mkdir(parents=True)
    sv.BIBLIOTECA.mkdir(parents=True)
    COCINA = [pieza("cubierta", "Cubierta", "cubierta", x=0, y=0, z=83, ancho=100, fondo=50.6, alto=4),
              pieza("cubeta", "Cubeta", "cubeta", x=6, y=7.8, z=66.5, ancho=34, fondo=33.5, alto=16.5, cantidad=1),
              pieza("llave", "Grifo alto", "llave", "meshy", x=22, y=13, z=87, ancho=10, fondo=22, alto=31, forma="cuello_cisne",
                    descripcion="Grifo cuello de cisne cromado"),
              pieza("manilla", "Manilla de barra", "tirador", "meshy", x=8, y=-2.8, z=68, ancho=16, fondo=3, alto=1.8)]
    plan = trabajo("t-261126-aaaaaa", COCINA, {"llave": (7.6, 31, 18.2), "manilla": (16, 1.8, 3)})

    print("lo que ya está modelado")
    ok(sv.modeladas("t-261126-aaaaaa") == ["llave", "manilla"], "el trabajo sabe qué piezas ya modeló Meshy")
    ok(sv.con_archivos(sv.leer("t-261126-aaaaaa"))["modeladas"] == ["llave", "manilla"], "la pantalla lo recibe")
    ok(pl.costo_estimado(plan, sv.modeladas("t-261126-aaaaaa"))["piezas_meshy"] == 0, "reconstruir no cuesta Meshy")
    ok(pl.costo_estimado(plan)["piezas_meshy"] == 2, "sin modelos, las dos se pagan")
    otra = json.loads(json.dumps(plan))
    otra["piezas"][2]["rehacer"] = True
    ok(pl.costo_estimado(otra, sv.modeladas("t-261126-aaaaaa"))["piezas_meshy"] == 1, "rehacer una se cobra")

    print("normalizar")
    n = pl.normalizar(json.loads(json.dumps(otra)), otra["medidas"], "hibrido")
    llave = next(x for x in n["piezas"] if x["id"] == "llave")
    ok(llave.get("rehacer") is True, "conserva «rehacer» en una pieza de Meshy")
    blender = json.loads(json.dumps(otra))
    blender["piezas"][2]["metodo"] = "blender"
    n = pl.normalizar(blender, blender["medidas"], "hibrido")
    ok("rehacer" not in next(x for x in n["piezas"] if x["id"] == "llave"), "en Blender no hay nada que rehacer")
    deb = json.loads(json.dumps(otra))
    deb["piezas"][2]["asset"] = "pieza-261126-abcdef"
    n = pl.normalizar(deb, deb["medidas"], "hibrido")
    ok("rehacer" not in next(x for x in n["piezas"] if x["id"] == "llave"), "una de la biblioteca tampoco")

    print("las piezas que Meshy ya hizo entran a la biblioteca")
    ok(sv.importar_piezas_hechas() == 2, "entran las dos")
    b = biblioteca()
    llave_a = next(a for a in b.values() if a["origen"]["pieza"] == "llave")
    manilla_a = next(a for a in b.values() if a["origen"]["pieza"] == "manilla")
    ok(llave_a["tipo"] == "pieza_meshy" and llave_a["nombre"] == "Grifo alto" and llave_a["autor"] == "Nico", "con su nombre y quién lo hizo")
    ok(llave_a["categoria"] == "Llave o grifo" and manilla_a["categoria"] == "Manilla o tirador", "con su clase")
    ok(llave_a["medidas"] == {"ancho": 7.6, "fondo": 18.2, "alto": 31.0}, f"con lo que mide la malla ({llave_a['medidas']})")
    ok(llave_a["origen"] == {"trabajo": "t-261126-aaaaaa", "pieza": "llave", "auto": True}, "con su origen")
    c = sv.BIBLIOTECA / llave_a["id"]
    ok((c / "modelo.glb").exists() and (c / "cerca.png").exists(), "con su modelo y su primer plano")
    ok(llave_a.get("descripcion") == "Grifo cuello de cisne cromado", "con su descripción")
    ok(set(sv.leer("t-261126-aaaaaa")["en_biblioteca"]) == {"llave", "manilla"}, "el trabajo anota lo que guardó")
    ok(sv.importar_piezas_hechas() == 0 and len(biblioteca()) == 2, "una segunda vuelta no duplica")

    print("lo borrado no vuelve solo")
    shutil.rmtree(sv.BIBLIOTECA / llave_a["id"])
    ok(sv.importar_piezas_hechas() == 0 and len(biblioteca()) == 1, "se respeta que alguien la borró")
    ok(sv.pieza_a_biblioteca("t-261126-aaaaaa", COCINA[2], plan, auto=True) is None, "guardar solo tampoco la repone")

    print("guardar a mano")
    a = sv.asset_desde_trabajo({"trabajo": "t-261126-aaaaaa", "pieza": "llave", "autor": "Iga"})
    ok(a["tipo"] == "pieza_meshy" and a["id"] != llave_a["id"] and a["origen"]["auto"] is False, "a mano sí la vuelve a poner")
    a2 = sv.asset_desde_trabajo({"trabajo": "t-261126-aaaaaa", "pieza": "llave", "autor": "Iga", "nombre": "Grifo de la cocina negra"})
    ok(a2["id"] == a["id"] and len(biblioteca()) == 2, "guardarla otra vez devuelve la misma")
    ok(biblioteca()[a["id"]]["nombre"] == "Grifo de la cocina negra", "con el nombre nuevo")
    m = sv.asset_desde_trabajo({"trabajo": "t-261126-aaaaaa", "pieza": "manilla", "autor": "Iga"})
    ok(m["id"] == manilla_a["id"], "la manilla que se guardó sola no se duplica al guardarla a mano")

    print("un modelo nuevo de la misma pieza (rehecha) sí entra")
    glb_caja(sv.carpeta("t-261126-aaaaaa") / "piezas" / "llave_meshy.glb", 30, 90, 50)
    ok(sv.importar_piezas_hechas() == 1 and len(biblioteca()) == 3, "entra la versión nueva")

    print("lo guardado a mano antes de esto (sin la pieza anotada)")
    plan2 = trabajo("t-261123-bbbbbb", [pieza("llave_cisne", "Llave cuello de cisne", "llave", "meshy", ancho=11, fondo=6, alto=33)],
                    {"llave_cisne": (7.4, 33, 18.9)})
    legado = {"id": "pieza-261123-681360", "tipo": "pieza_meshy", "nombre": "Llave cuello de cisne", "categoria": "", "autor": "Vendedor Prueba",
              "creado": sv.ahora(), "medidas": {"ancho": 11, "fondo": 6, "alto": 33}, "origen": {"trabajo": "t-261123-bbbbbb"}}
    sv.guardar_asset(legado)
    antes = len(biblioteca())
    ok(sv.importar_piezas_hechas() == 0 and len(biblioteca()) == antes, "no se duplica")
    ok(sv.leer("t-261123-bbbbbb")["en_biblioteca"]["llave_cisne"]["id"] == "pieza-261123-681360", "el trabajo la reconoce")

    print("un trabajo que se está construyendo no se toca")
    trabajo("t-261126-cccccc", [pieza("pomo", "Pomo", "tirador", "meshy")], {"pomo": (3, 3, 3)}, estado="construyendo")
    ok(sv.importar_piezas_hechas() == 0, "se deja para la próxima vez")

    print("la clase de cada pieza")
    ok(sv.categoria_pieza({"tipo": "organica", "era": "llave", "nombre": "Grifo"}) == "Llave o grifo", "la llave de Meshy")
    ok(sv.categoria_pieza({"tipo": "organica", "nombre": "Pata torneada"}) == "Pata", "una pata")
    ok(sv.categoria_pieza({"tipo": "organica", "nombre": "Espátula"}) == "Pieza", "«espátula» no es una pata")
    ok(sv.categoria_pieza({"tipo": "organica", "nombre": "Pomo de bronce"}) == "Manilla o tirador", "un pomo")
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print()
if fallas:
    print(f"{len(fallas)} fallas")
    sys.exit(1)
print("todo bien")
