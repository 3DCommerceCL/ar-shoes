"""
La biblioteca de tramas de tela (decisión 042): texturas/telas/<id>/ con trama.jpg, normal.jpg, aspereza.jpg y tela.json.
La arma preparar_telas.py (en la carpeta de aureo-gen del repo de Jarvis) desde texturas escaneadas de Poly Haven (CC0).

Sin Blender: lo usa planificar.py (qué tejidos puede elegir la IA) y tapiz.py (dentro de Blender) para cargarlas.
"""
import json
from pathlib import Path

CARPETA = Path(__file__).resolve().parent / "texturas" / "telas"
POR_DEFECTO = "lino"


def catalogo():
    """{id: datos de tela.json + 'carpeta'}, en orden alfabético."""
    telas = {}
    if CARPETA.is_dir():
        for d in sorted(CARPETA.iterdir()):
            f = d / "tela.json"
            if f.is_file():
                datos = json.loads(f.read_text(encoding="utf-8"))
                telas[d.name] = {**datos, "carpeta": d}
    return telas


def ids():
    return list(catalogo())


def elegir(tejido):
    """El tejido pedido si existe; si no, el de por defecto (y si tampoco está, el primero que haya, o None)."""
    c = catalogo()
    if tejido in c:
        return c[tejido]
    return c.get(POR_DEFECTO) or next(iter(c.values()), None)
