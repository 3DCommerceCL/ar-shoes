"""
Piezas de Meshy y piezas de la biblioteca (decisión 038 de Jarvis).

Una pieza orgánica (una manilla con terminación especial, una llave, una pata tallada) se hace como se hizo a mano con la
llave del mueble de cocina, ahora para cualquier pieza:
  1. La IA hace un primer plano de ESA pieza sola (desde la foto del mueble si hay, con la fidelidad y el encuadre de Aureo),
     de frente y sobre blanco; se recorta el fondo y la silueta se lleva a la proporción real de la pieza.
  2. Meshy la modela, con más o menos polígonos según el nivel de detalle.
  3. Se escala de forma uniforme a su medida (sin deformarla) y el constructor la asienta en su caja.

Las piezas y los muebles de la biblioteca se reusan a otra medida: lo paramétrico (Blender) se rehace a la medida nueva y
lo de Meshy o importado se escala sin deformar.
"""
import base64
import copy
import shutil
from pathlib import Path

from generator import config, gltf_scale, image_prep, meshy, net, prompts, proporcion, recorte

POLIGONOS = {"bajo": 6000, "medio": 15000, "alto": 40000}
# lo que conserva su tamaño al reescalar (no se estira una manilla porque el mueble sea más ancho)
FIJOS = {"tirador", "llave"}


def _generar_imagen(prompt, salida: Path):
    """Sin foto de referencia: images/generations."""
    clave = config.exigir(config.OPENAI_API_KEY, "OPENAI_API_KEY")
    cuerpo = {"model": config.OPENAI_IMAGE_MODEL, "prompt": prompt, "n": 1, "size": "1024x1024",
              "quality": config.OPENAI_IMAGE_QUALITY, "output_format": "png"}
    resp = net.post_json(f"{config.OPENAI_BASE}/images/generations", cuerpo, {"Authorization": f"Bearer {clave}"}, timeout=600)
    dato = resp["data"][0]
    if dato.get("b64_json"):
        salida.write_bytes(base64.b64decode(dato["b64_json"]))
    else:
        net.descargar(dato["url"], salida)
    return salida


def eje_mayor(p):
    d = {"ancho": p["ancho"], "alto": p["alto"], "largo": p["fondo"]}
    return max(d, key=d.get)


def primer_plano(p, carpeta: Path, foto: Path = None):
    """La imagen de la pieza sola para Meshy. -> ruta (PNG con fondo recortado)."""
    carpeta.mkdir(parents=True, exist_ok=True)
    cruda = carpeta / f"{p['id']}_cerca_crudo.png"
    medidas = (f"Its real size is about {p['ancho']:g} cm wide, {p['alto']:g} cm tall and {p['fondo']:g} cm deep: keep "
               f"exactly that proportion.")
    base = (f"{p['prompt_imagen'].strip()}. {medidas} Show ONLY this single part, complete, seen from the front, "
            f"as a product close-up. {prompts.ENCUADRE} Pure white background.")
    if foto:
        prompt = (f"From the furniture in the reference photo, isolate this part only: {p['descripcion'] or p['nombre']}. "
                  f"{base} {prompts.FIDELIDAD} Do not include the rest of the furniture.")
        image_prep._editar([foto], prompt, cruda, "1024x1024", None, "opaque")
    else:
        _generar_imagen(base, cruda)
    rel = proporcion.objetivo("frontal", p["alto"], p["ancho"], p["fondo"])
    ajustada = carpeta / f"{p['id']}_cerca_prop.png"
    ajuste = proporcion.corregir(cruda, rel, ajustada) if rel else None
    fuente = ajustada if ajuste and ajuste.get("aplicado") else cruda
    final = carpeta / f"{p['id']}_cerca.png"
    try:
        recorte.recortar(fuente, final)
    except Exception:
        shutil.copy2(fuente, final)
    return final


def modelar(p, imagen: Path, carpeta: Path, al_crear=None, metalico=False):
    """Meshy + escala uniforme a la medida de la pieza. -> ruta del GLB a escala. metalico: materiales PBR (cromo, acero),
    sin eso Meshy entrega la llave blanca mate."""
    crudo = carpeta / f"{p['id']}_meshy.glb"
    info = meshy.generar([imagen], crudo, carpeta / f"{p['id']}_meshy.json", al_crear=al_crear, pbr=metalico,
                         texture_prompt=(p.get("descripcion") or "")[:500] or None,
                         polycount=POLIGONOS.get(p.get("detalle"), POLIGONOS["medio"]))
    return escalar_a(crudo, p, carpeta / f"{p['id']}.glb"), info


def escalar_a(glb: Path, p, salida: Path):
    """Uniforme, tomando como referencia el eje más largo de la caja: la pieza calza en su caja sin deformarse."""
    gltf_scale.escalar(glb, salida, p["alto"], p["ancho"], p["fondo"], unidad="cm", modo=eje_mayor(p), ejes_auto=True, anclar=True)
    return salida


# ---------------- reescalar planes ----------------
def reescalar(plan, nuevas):
    """El mismo mueble a otra medida: posiciones y tamaños por eje; los tableros conservan su grosor y los tiradores y
    llaves su tamaño (se mueve su centro)."""
    viejo = plan["medidas"]
    s = {"x": nuevas["ancho"] / viejo["ancho"], "y": nuevas["fondo"] / viejo["fondo"], "z": nuevas["alto"] / viejo["alto"]}
    lado = {"x": "ancho", "y": "fondo", "z": "alto"}
    nuevo = copy.deepcopy(plan)
    nuevo["medidas"] = {k: round(float(nuevas[k]), 1) for k in ("ancho", "fondo", "alto")}
    for p in nuevo["piezas"]:
        for e, d in lado.items():
            tam = p[d]
            fijo = p["tipo"] in FIJOS or tam <= 3.0
            if fijo:
                centro = (p[e] + tam / 2) * s[e]
                p[e] = round(centro - tam / 2, 2)
            else:
                p[e] = round(p[e] * s[e], 2)
                p[d] = round(tam * s[e], 2)
    return nuevo


def subplan(plan, pieza_id):
    """Una pieza (con lo que va montado en ella) como plan propio, con origen en su caja: para la biblioteca."""
    piezas = {p["id"]: p for p in plan["piezas"]}
    raiz = piezas[pieza_id]
    grupo = [raiz] + [p for p in plan["piezas"] if p.get("padre") == pieza_id]
    x0 = min(p["x"] for p in grupo)
    y0 = min(p["y"] for p in grupo)
    z0 = min(p["z"] for p in grupo)
    x1 = max(p["x"] + p["ancho"] for p in grupo)
    y1 = max(p["y"] + p["fondo"] for p in grupo)
    z1 = max(p["z"] + p["alto"] for p in grupo)
    nuevas = []
    for p in grupo:
        q = copy.deepcopy(p)
        q["x"], q["y"], q["z"] = round(p["x"] - x0, 2), round(p["y"] - y0, 2), round(p["z"] - z0, 2)
        q["requiere"] = ""
        if q["padre"] and q["padre"] not in {g["id"] for g in grupo}:
            q["padre"] = ""
        nuevas.append(q)
    usados = {p.get("material") for p in nuevas}
    return {"nombre": raiz["nombre"], "medidas": {"ancho": round(x1 - x0, 2), "fondo": round(y1 - y0, 2), "alto": round(z1 - z0, 2)},
            "materiales": [m for m in plan.get("materiales", []) if m["id"] in usados], "piezas": nuevas,
            "modo": plan.get("modo", "hibrido")}


def expandir_asset(p, asset, carpeta_asset: Path, carpeta_trabajo: Path, materiales):
    """Una pieza del plan que viene de la biblioteca → lo que entiende el constructor.
    - Paramétrica (un subplan): se rehace a la medida de la caja y sus piezas entran al plan, ubicadas en la caja.
    - Con malla (Meshy, importada o un mueble entero): el GLB se escala sin deformar a la caja y va como pieza orgánica."""
    if asset.get("plan") and asset["tipo"] == "pieza_blender":
        sub = reescalar(asset["plan"], {"ancho": p["ancho"], "fondo": p["fondo"], "alto": p["alto"]})
        prefijo = p["id"] + "__"
        nuevas = []
        for q in sub["piezas"]:
            q = copy.deepcopy(q)
            q["id"] = prefijo + q["id"]
            q["padre"] = (prefijo + q["padre"]) if q.get("padre") else (p.get("padre") or "")
            q["requiere"] = p.get("requiere") or ""
            q["x"], q["y"], q["z"] = round(q["x"] + p["x"], 2), round(q["y"] + p["y"], 2), round(q["z"] + p["z"], 2)
            q["animar"] = bool(q.get("animar")) and bool(p.get("animar", True))
            nuevas.append(q)
        for m in sub.get("materiales", []):
            if m["id"] not in {x["id"] for x in materiales}:
                materiales.append(m)
        return nuevas
    glb = carpeta_asset / "modelo.glb"
    destino = carpeta_trabajo / "piezas" / f"{p['id']}_asset.glb"
    destino.parent.mkdir(parents=True, exist_ok=True)
    escalar_a(glb, p, destino)
    q = copy.deepcopy(p)
    if q["tipo"] != "organica":
        q["era"] = q["tipo"]      # una llave de la biblioteca sigue siendo llave (el constructor la asienta por su base)
    q["tipo"], q["metodo"], q["glb"] = "organica", "meshy", str(destino)
    return [q]
