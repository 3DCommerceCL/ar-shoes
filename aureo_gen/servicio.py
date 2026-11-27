"""
aureo-gen: el generador de muebles de Aureo con Blender en el servidor (decisión 038 de Jarvis).

    python -m aureo_gen.servicio            (en el contenedor aureo-gen; Jarvis le habla por la red interna)

Lo usa Jarvis, firmando cada pedido con HMAC igual que el servicio demo-aureo (X-Aureo-Timestamp, X-Aureo-Signature =
sha256(clave, "<ts>\\n<cuerpo>")). Nadie más lo ve: no tiene dirección pública.

Trabajos (/data/trabajos/<id>):
  POST /v2/trabajos              foto + medidas + modo + indicaciones → planifica (la IA decide las piezas)
  POST /v2/trabajos/<id>/plan    el plan corregido por la persona
  POST /v2/trabajos/<id>/replanificar   otra vuelta con una indicación nueva
  POST /v2/trabajos/<id>/construir      primeros planos + Meshy para las piezas orgánicas, y Blender arma el mueble
  GET  /v2/trabajos[/<id>]       estado, plan, avance y resultado
  GET  /v2/trabajos/<id>/archivo?f=…
Biblioteca (/data/biblioteca/<id>): muebles, piezas paramétricas, piezas de Meshy y modelos importados, para reusarlos.
  GET /v2/biblioteca · POST /v2/biblioteca (desde un trabajo) · POST /v2/biblioteca/importar · GET …/<id>/archivo?f=…
  POST /v2/biblioteca/<id>/miniatura · DELETE /v2/biblioteca/<id>
  Cada pieza que Meshy modela queda sola en la biblioteca (Iga, 26-11-2026: «se guardan los grifos generados en la
  biblioteca»), una vez por modelo; en el plan, una pieza puede tomar un modelo de la biblioteca en vez de Meshy o Blender.
  Reconstruir reutiliza lo que Meshy ya modeló en el trabajo («modeladas»), salvo que la pieza diga «rehacer».
USDZ para la realidad aumentada del iPhone (a_usdz.py, Y arriba, en metros, comprobado contra el GLB):
  cada mueble terminado sale con resultado/modelo.usdz · POST /v2/trabajos/<id>/usdz (los de antes)
  POST /v2/biblioteca/<id>/usdz · POST /v2/usdz {glb, nombre, animar} (un GLB cualquiera, sin guardarlo)
Los muebles hechos «desde una foto» (todo con Meshy, en demo-aureo) también son muebles (Iga, 26-11-2026: «que los de IA +
Meshy también aparezcan en Mis muebles, con la imagen que usaron de referencia»):
  POST /v2/trabajos/desde-foto {slug, nombre, autor} → un trabajo terminado con la foto, la imagen limpia, el GLB y su USDZ
Miniaturas de la biblioteca: las saca el navegador al guardar a mano; lo que entra solo (piezas de Meshy, importados sin
foto) la saca el servidor con Blender (miniatura.py), y al partir se completan las que falten.
"""
import base64
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from generator import config, gltf_scale

from . import fichas as fi
from . import lavaplatos as lv
from . import piezas as pz
from . import planificar as pl
from . import telas

DATOS = Path(os.environ.get("AUREO_DATOS", "/data"))
TRABAJOS, BIBLIOTECA = DATOS / "trabajos", DATOS / "biblioteca"
BLENDER = os.environ.get("BLENDER", "/opt/blender/blender")
CONSTRUIR = Path(__file__).resolve().parent / "construir.py"
A_USDZ = Path(__file__).resolve().parent / "a_usdz.py"
MINIATURA = Path(__file__).resolve().parent / "miniatura.py"
ALIGERAR = Path(__file__).resolve().parent / "aligerar.py"
RETEXTURAR = Path(__file__).resolve().parent / "retexturar.py"
DEMO = os.environ.get("AUREO_DEMO_URL", "http://demo-aureo:8000")     # el servicio «desde una foto», por la red interna
# su carpeta de trabajos, montada en solo lectura: la foto original no la entrega por la red (solo la imagen limpia y el GLB)
DEMO_TRABAJOS = Path(os.environ.get("AUREO_DEMO_TRABAJOS", "/demo-trabajos"))
VENTANA = 300
ID = re.compile(r"^[a-z0-9-]{6,40}$")
CANDADO = threading.Lock()
OBRAS = threading.Semaphore(2)          # construcciones a la vez (Blender y Meshy en paralelo)
CONVERSIONES = threading.Semaphore(2)   # USDZ a la vez (cada uno es un Blender)
TIPOS_ASSET = ("mueble", "pieza_blender", "pieza_meshy", "importado")
ENTORNO_BLENDER = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": "/tmp", "LANG": "C.UTF-8", "TMPDIR": "/tmp"}


def blender(*args, timeout=900, script=CONSTRUIR):
    """Blender con un entorno limpio (sin OPENAI/MESHY/AUREO en el ambiente) y con tope de tiempo."""
    return subprocess.run([BLENDER, "-b", "--factory-startup", "--python", str(script), "--", *map(str, args)],
                          capture_output=True, text=True, timeout=timeout, env=ENTORNO_BLENDER)


def hacer_usdz(glb: Path, destino: Path, nombre="", animar=False):
    """GLB → USDZ (AR Quick Look de iPhone y iPad) con a_usdz.py, que además lo comprueba: medidas, eje vertical,
    metros y el paquete. Devuelve lo medido; si algo no calza, falla y no deja el archivo."""
    with CONVERSIONES:
        tmp = destino.with_name(destino.stem + ".tmp.usdz")
        args = [glb, tmp, "--nombre", (nombre or "Modelo")[:120]] + (["--animar"] if animar else [])
        try:
            r = blender(*args, timeout=600, script=A_USDZ)
        except subprocess.TimeoutExpired:
            tmp.unlink(missing_ok=True)
            raise RuntimeError("Blender tardó demasiado en hacer el USDZ.")
        linea = next((x for x in (r.stdout + r.stderr).splitlines() if x.startswith("[usdz] {")), "")
        informe = json.loads(linea[7:]) if linea else {}
        if r.returncode != 0 or not informe.get("ok") or not tmp.exists():
            tmp.unlink(missing_ok=True)
            detalle = "; ".join(informe.get("problemas") or []) or next(
                (x for x in reversed((r.stdout + r.stderr).splitlines()) if x.strip()), "sin detalle")
            raise RuntimeError(f"No se pudo hacer el USDZ: {detalle}"[:400])
        tmp.replace(destino)
        return informe


def hacer_miniatura(glb: Path, destino: Path):
    """La miniatura de la biblioteca hecha aquí con Blender (miniatura.py), para lo que entra sin pasar por el navegador:
    las piezas de Meshy que se guardan solas y los modelos importados sin foto. -> True si quedó."""
    with CONVERSIONES:
        tmp = destino.with_name("miniatura.tmp.jpg")
        try:
            r = blender(glb, tmp, timeout=300, script=MINIATURA)
        except subprocess.TimeoutExpired:
            tmp.unlink(missing_ok=True)
            return False
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 1000:
            tmp.unlink(missing_ok=True)
            print(f"miniatura de {glb}: no salió ({(r.stdout + r.stderr).strip().splitlines()[-1:]})", flush=True)
            return False
        tmp.replace(destino)
        return True


def miniatura_en_segundo_plano(c: Path):
    if (c / "modelo.glb").exists() and not (c / "miniatura.jpg").exists():
        threading.Thread(target=hacer_miniatura, args=(c / "modelo.glb", c / "miniatura.jpg"), daemon=True).start()


def miniaturas_que_faltan():
    """Al partir: los modelos de la biblioteca sin miniatura (las piezas que entraron solas antes de esto). -> cuántas."""
    n = 0
    for f in sorted(BIBLIOTECA.glob("*/asset.json")):
        c = f.parent
        if (c / "modelo.glb").exists() and not (c / "miniatura.jpg").exists() and hacer_miniatura(c / "modelo.glb", c / "miniatura.jpg"):
            n += 1
    return n


def ahora():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


# ---------------- estado de un trabajo ----------------
def carpeta(id_):
    return TRABAJOS / id_


def leer(id_):
    f = carpeta(id_) / "estado.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def escribir(d):
    d["actualizado"] = ahora()
    tmp = carpeta(d["id"]) / "estado.json.tmp"
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(carpeta(d["id"]) / "estado.json")


def modeladas(id_):
    """Las piezas que Meshy ya modeló en este trabajo: reconstruir las reutiliza sin volver a pagar."""
    return sorted(f.name[:-len("_meshy.glb")] for f in (carpeta(id_) / "piezas").glob("*_meshy.glb"))


def con_archivos(d):
    """Qué imágenes tiene el trabajo, para que la pantalla no pida lo que no existe, y qué piezas ya están modeladas."""
    c = carpeta(d["id"])
    foto = next(iter(c.glob("foto.*")), None)
    return d | {"archivos": {"foto": foto.name if foto else "", "frontal": (c / "frontal.png").exists(),
                             "superior": (c / "superior.png").exists(),
                             "lateral": (c / "lateral.png").exists(), "tres_cuartos": (c / "tres_cuartos.png").exists(),
                             "usdz": (c / "resultado" / "modelo.usdz").exists()},
                "modeladas": modeladas(d["id"])}


def cambiar(id_, **cambios):
    with CANDADO:
        d = leer(id_)
        d.update(cambios)
        escribir(d)
        return d


def avance(id_, texto):
    print(f"[{id_}] {texto}", flush=True)
    with CANDADO:
        d = leer(id_)
        d.setdefault("progreso", []).append({"t": ahora(), "texto": texto})
        d["progreso"] = d["progreso"][-80:]
        escribir(d)


def mensaje_humano(e):
    t = str(e)
    if "insufficient" in t.lower() or "credits" in t.lower():
        return "Meshy no tiene créditos suficientes."
    if "Timeout" in type(e).__name__ or "timed out" in t:
        return "Un servicio externo no respondió a tiempo. Prueba de nuevo."
    return t[:400]


# ---------------- la ficha (paso 1) ----------------
def hilo_evaluar(id_):
    try:
        d = leer(id_)
        e = d["entrada"]
        foto = next(iter(carpeta(id_).glob("foto.*")), None)
        ficha, info = pl.evaluar_ficha(e["medidas"], e.get("prompt") or "", foto, carpeta(id_), e.get("tiene_grifo"),
                                       e.get("alto_extra") or 0, log=lambda t: avance(id_, t))
        cambiar(id_, estado="ficha_lista", ficha=ficha, error=None, costo_usd=round((d.get("costo_usd") or 0) + info["costo_imagen_usd"], 4),
                informe_ficha=info)
        avance(id_, f"Ficha lista ({fi.FICHAS[ficha['tipo']]['nombre']}): revísala y confirma.")
    except Exception as ex:
        traceback.print_exc()
        cambiar(id_, estado="fallo", error=mensaje_humano(ex))


def hilo_rehacer_imagen(id_, extra, reevaluar):
    try:
        d = leer(id_)
        e = d["entrada"]
        foto = next(iter(carpeta(id_).glob("foto.*")), None)
        ficha, costo = pl.rehacer_imagen(foto, carpeta(id_), e["medidas"], extra, e.get("tiene_grifo"), e.get("alto_extra") or 0,
                                         log=lambda t: avance(id_, t), reevaluar=reevaluar, prompt=e.get("prompt") or "")
        cambios = {"estado": "ficha_lista", "error": None, "costo_usd": round((d.get("costo_usd") or 0) + costo, 4)}
        if ficha:
            cambios["ficha"] = ficha
        cambiar(id_, **cambios)
        avance(id_, "Imagen rehecha: revísala; si está bien, confirma la ficha.")
    except Exception as ex:
        traceback.print_exc()
        cambiar(id_, estado="ficha_lista", error=mensaje_humano(ex))


def planes_biblioteca():
    """Lo aprendido: los planes de los muebles guardados en la biblioteca, del más nuevo al más viejo."""
    planes = []
    for f in sorted(BIBLIOTECA.glob("*/asset.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        a = json.loads(f.read_text(encoding="utf-8"))
        if a.get("tipo") == "mueble" and a.get("plan"):
            planes.append(a["plan"])
    return planes[:20]


# ---------------- planificar ----------------
def hilo_planificar(id_, prompt_extra=""):
    try:
        d = leer(id_)
        e = d["entrada"]
        foto = next(iter(carpeta(id_).glob("foto.*")), None)
        prompt = "\n".join(x for x in (e.get("prompt") or "", prompt_extra) if x)
        if e.get("base_asset"):
            plan = base_desde_asset(e["base_asset"], e["medidas"])
            plan["modo"], plan["animaciones"], plan["detalle"] = e["modo"], e["animaciones"], e["detalle"]
            info = {"modelo": "biblioteca", "costo_imagen_usd": 0}
        else:
            plan, info = pl.planificar(e["medidas"], e["modo"], e["animaciones"], e["detalle"], prompt, foto, carpeta(id_),
                                       e.get("tiene_grifo"), e.get("alto_extra") or 0, e.get("categoria") or "",
                                       log=lambda t: avance(id_, t), ficha=d.get("ficha"), de_biblioteca=planes_biblioteca())
        costo = (d.get("costo_usd") or 0) + (info.get("costo_imagen_usd") or 0)
        cambiar(id_, estado="plan_listo", plan=plan, informe=info, costo_usd=round(costo, 4), error=None,
                nombre=d.get("nombre") or plan.get("nombre"), estimado=pl.costo_estimado(plan, modeladas(id_)))
        avance(id_, f"Plan listo: {len(plan['piezas'])} piezas.")
    except Exception as ex:
        traceback.print_exc()
        cambiar(id_, estado="fallo", error=mensaje_humano(ex))


def base_desde_asset(asset_id, medidas):
    a = leer_asset(asset_id)
    if not a or not a.get("plan"):
        raise ValueError("Ese mueble de la biblioteca no trae su plan: no se puede rehacer a otra medida.")
    plan = pz.reescalar(a["plan"], medidas)
    return pl.normalizar(plan, plan["medidas"], a["plan"].get("modo"))


# ---------------- construir ----------------
def hilo_construir(id_):
    with OBRAS:
        try:
            construir(id_)
        except Exception as ex:
            traceback.print_exc()
            cambiar(id_, estado="fallo", error=mensaje_humano(ex))


def construir(id_):
    d = leer(id_)
    plan = json.loads(json.dumps(d["plan"]))
    trabajo = carpeta(id_)
    dir_piezas = trabajo / "piezas"
    dir_piezas.mkdir(exist_ok=True)
    foto = trabajo / "entrada.png" if (trabajo / "entrada.png").exists() else None

    # 1. piezas de la biblioteca
    lista = []
    for p in plan["piezas"]:
        if p.get("asset"):
            a = leer_asset(p["asset"])
            if not a:
                avance(id_, f"{p['nombre']}: no está en la biblioteca; se arma con geometría.")
                p.pop("asset")
                lista.append(p)
                continue
            avance(id_, f"{p['nombre']}: desde la biblioteca ({a['nombre']}).")
            lista += pz.expandir_asset(p, a, BIBLIOTECA / p["asset"], trabajo, plan["materiales"])
        else:
            lista.append(p)
    plan["piezas"] = lista

    # 2. piezas de Meshy (las únicas; las «igual_a» reusan el modelo), en paralelo
    unicas = [p for p in lista if p["metodo"] == "meshy" and not p.get("igual_a") and not p.get("glb")]
    hechas = {}
    costo = d.get("costo_usd") or 0

    def una(p):
        cruda = dir_piezas / f"{p['id']}_meshy.glb"
        if cruda.exists() and not p.get("rehacer"):   # reconstruir no vuelve a pagar: se lleva a la medida de ahora
            avance(id_, f"{p['nombre']}: ya estaba modelada, se reutiliza a su medida (sin costo).")
            return p["id"], pz.escalar_a(cruda, p, dir_piezas / f"{p['id']}.glb"), 0
        try:
            avance(id_, f"{p['nombre']}: la IA hace el primer plano de la pieza…")
            img = pz.primer_plano(p, dir_piezas, foto)
            avance(id_, f"{p['nombre']}: Meshy la está modelando (detalle {p['detalle']})…")
            tipo_mat = next((m["tipo"] for m in plan["materiales"] if m["id"] == p.get("material")), "")
            glb, info = pz.modelar(p, img, dir_piezas, metalico=tipo_mat in ("metal", "cromo"))
        except Exception as e:
            if not cruda.exists():
                raise
            # se pidió rehacerla y Meshy falló: queda la que ya estaba (pagada), no una de geometría
            avance(id_, f"{p['nombre']}: no se pudo rehacer ({mensaje_humano(e)}); se usa la que ya estaba.")
            return p["id"], pz.escalar_a(cruda, p, dir_piezas / f"{p['id']}.glb"), 0
        avance(id_, f"{p['nombre']}: lista ({info.get('creditos', '?')} créditos), a su medida.")
        return p["id"], glb, config.costo_imagen() + 0.65

    nuevas = []
    if unicas:
        avance(id_, f"{len(unicas)} pieza(s) van a Meshy: se generan en paralelo.")
        with ThreadPoolExecutor(max_workers=3) as ex:
            for fut in [ex.submit(una, p) for p in unicas]:
                try:
                    pid, glb, c = fut.result()
                    hechas[pid] = glb
                    costo += c
                    if c:
                        nuevas.append(pid)
                except Exception as e:
                    traceback.print_exc()
                    avance(id_, f"Una pieza de Meshy falló ({mensaje_humano(e)}): se arma con geometría.")
    # lo que Meshy hizo recién queda en la biblioteca, para otros muebles, y no se vuelve a hacer en la próxima vuelta
    for pid in nuevas:
        p = next(x for x in lista if x["id"] == pid)
        try:
            if pieza_a_biblioteca(id_, p, plan, d.get("autor") or "", auto=True):
                avance(id_, f"{p['nombre']}: quedó en la biblioteca, para usarla en otros muebles.")
        except Exception as e:
            traceback.print_exc()
            avance(id_, f"Aviso: {p['nombre']} no se pudo guardar en la biblioteca ({mensaje_humano(e)}).")
    if nuevas:
        with CANDADO:
            guardado = leer(id_)
            for q in (guardado.get("plan") or {}).get("piezas", []):
                if q["id"] in nuevas:
                    q.pop("rehacer", None)
            escribir(guardado)
    for p in lista:
        if p["metodo"] == "meshy" and not p.get("glb"):
            fuente = hechas.get(p.get("igual_a") or p["id"])
            if fuente:
                if p.get("igual_a"):
                    # la copia va a su medida; si está puesta de otro modo que la original (vertical u horizontal), se
                    # escala con la medida girada y el constructor la gira 90°: no se estira.
                    madre = next(x for x in lista if x["id"] == p["igual_a"])
                    girada = (pz.eje_mayor(madre) == "alto") != (pz.eje_mayor(p) == "alto") and p["tipo"] != "tirador"
                    q = dict(p, ancho=p["alto"], alto=p["ancho"]) if girada else p
                    destino = dir_piezas / f"{p['id']}.glb"
                    pz.escalar_a(fuente, q, destino)
                    fuente = destino
                    if girada:
                        p["rotar"] = 90
                p["glb"] = str(fuente)
                if p["tipo"] not in ("organica",):
                    p["era"] = p["tipo"]
                    p["tipo"] = "organica"

    # 3. Blender arma el mueble
    avance(id_, "Blender está armando el mueble con sus bisagras y correderas…")
    (trabajo / "plan_construido.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
    salida = trabajo / "resultado"
    if salida.exists():
        shutil.rmtree(salida)
    r = blender(trabajo / "plan_construido.json", salida)
    lineas = [x for x in (r.stdout + r.stderr).splitlines() if "[aureo]" in x or "Error" in x or "Traceback" in x]
    if r.returncode != 0 or not (salida / "modelo.glb").exists():
        raise RuntimeError("Blender no pudo armar el mueble: " + " · ".join(lineas[-5:])[:400])
    piezas = json.loads((salida / "piezas.json").read_text(encoding="utf-8"))
    medidas = json.loads((salida / "medidas.json").read_text(encoding="utf-8"))
    for a in medidas.get("avisos", []):
        avance(id_, f"Aviso de Blender: {a}")
    # 4. el USDZ para la realidad aumentada del iPhone (si falla, el mueble queda igual: se reintenta desde la pantalla)
    avance(id_, "Preparando el USDZ para verlo en realidad aumentada en iPhone…")
    usdz = {}
    try:
        usdz = hacer_usdz(salida / "modelo.glb", salida / "modelo.usdz", d.get("nombre") or "Mueble")
    except Exception as e:
        avance(id_, f"Aviso: {mensaje_humano(e)}")
    plan_guardado = leer(id_).get("plan") or plan
    cambiar(id_, estado="listo", error=None, costo_usd=round(costo, 4), estimado=pl.costo_estimado(plan_guardado, modeladas(id_)),
            resultado={"piezas": piezas, "medidas": medidas, "bytes": (salida / "modelo.glb").stat().st_size,
                       "meshy": sorted(hechas), "nuevas": nuevas, "usdz": usdz.get("bytes", 0)})
    avance(id_, "Listo.")


# ---------------- biblioteca ----------------
def leer_asset(id_):
    if not id_ or not ID.match(str(id_)):
        return None
    f = BIBLIOTECA / id_ / "asset.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def guardar_asset(meta):
    c = BIBLIOTECA / meta["id"]
    c.mkdir(parents=True, exist_ok=True)
    (c / "asset.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


def nuevo_id(prefijo):
    return f"{prefijo}-{time.strftime('%y%m%d')}-{secrets.token_hex(3)}"


def poner_miniatura(c: Path, dato):
    m = re.match(r"^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/=]+)$", str(dato or ""))
    if m:
        b = base64.b64decode(m.group(2))
        if len(b) < 2_000_000:
            (c / "miniatura.jpg").write_bytes(b)


def huella(f: Path):
    h = hashlib.md5()
    with open(f, "rb") as x:
        for bloque in iter(lambda: x.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def medidas_glb(glb: Path):
    """Lo que mide de verdad la malla (cm), no la caja de la pieza, que es más holgada (la llave cabe en 10 × 22 × 31 y
    mide 7,6 × 18,2 × 31)."""
    x, y, z = gltf_scale.dimensiones(gltf_scale.leer_glb(glb)[0])
    return {"ancho": round(x * 100, 1), "fondo": round(z * 100, 1), "alto": round(y * 100, 1)}


def categoria_pieza(p):
    """Para encontrarla en la biblioteca al elegir: qué clase de pieza es."""
    nombre = (p.get("nombre") or "").lower()
    tipo = p.get("era") or p.get("tipo")
    if lv.es_llave(p):
        return "Llave o grifo"
    if tipo == "tirador" or any(w in nombre for w in ("manilla", "tirador", "pomo", "perilla", "jalador")):
        return "Manilla o tirador"
    if tipo == "pata" or re.search(r"(?<![a-záéíóúñ])patas?(?![a-záéíóúñ])", nombre):
        return "Pata"
    if tipo == "cojin" or "cojín" in nombre or "cojin" in nombre:
        return "Cojín"
    return "Pieza"


def pieza_a_biblioteca(id_, p, plan=None, autor="", auto=False, nombre="", categoria="", miniatura=None):
    """Una pieza de Meshy de un trabajo → la biblioteca (pieza_meshy), para usarla en otros muebles sin volver a pagarla.
    Cada modelo entra una vez: el trabajo anota qué pieza guardó y con qué archivo de Meshy (su huella), así lo guardado
    solo y lo guardado a mano no se duplican. Lo que se guardó solo y alguien borró no vuelve a entrar solo; guardarlo a
    mano sí lo vuelve a poner. -> el asset, o None cuando era automático y ya estaba (o se borró)."""
    pid = p.get("igual_a") or p["id"]
    if auto and es_desde_foto(leer(id_) or {}):
        return None
    dir_piezas = carpeta(id_) / "piezas"
    glb, crudo = dir_piezas / f"{pid}.glb", dir_piezas / f"{pid}_meshy.glb"
    if not glb.exists():
        raise ValueError("Esa pieza no tiene modelo de Meshy en este mueble.")
    marca = huella(crudo if crudo.exists() else glb)
    previo = (leer(id_).get("en_biblioteca") or {}).get(pid) or {}
    if previo.get("huella") == marca:
        a = leer_asset(previo.get("id"))
        if auto or a:
            return None if auto else a
    q = next((x for x in (plan or {}).get("piezas", []) if x["id"] == pid), p)
    meta = {"id": nuevo_id("pieza"), "tipo": "pieza_meshy", "nombre": str(nombre or q.get("nombre") or pid)[:80],
            "categoria": str(categoria or categoria_pieza(q))[:40], "autor": str(autor)[:80], "creado": ahora(),
            "medidas": medidas_glb(glb), "descripcion": str(q.get("descripcion") or "")[:600],
            "origen": {"trabajo": id_, "pieza": pid, "auto": bool(auto)}}
    if plan and any(x["id"] == pid for x in plan.get("piezas", [])):
        meta["plan"] = pz.subplan(plan, pid)
    c = BIBLIOTECA / meta["id"]
    c.mkdir(parents=True)
    shutil.copy2(glb, c / "modelo.glb")
    if (dir_piezas / f"{pid}_cerca.png").exists():
        shutil.copy2(dir_piezas / f"{pid}_cerca.png", c / "cerca.png")
    poner_miniatura(c, miniatura)
    guardar_asset(meta)
    miniatura_en_segundo_plano(c)
    with CANDADO:
        d = leer(id_)
        d.setdefault("en_biblioteca", {})[pid] = {"id": meta["id"], "huella": marca}
        escribir(d)
    return meta


def es_desde_foto(d):
    """Un trabajo que vino de «desde una foto» (demo-aureo), o una versión con otra textura de uno de ellos: su única pieza
    de Meshy es el mueble entero."""
    o = d.get("origen") or {}
    return bool(o.get("demo_aureo") or o.get("retexturado_de"))


def quitar_muebles_de_la_biblioteca():
    """Hasta el 27-11 la importación de piezas metía como «Mueble completo (Meshy)» el mueble entero de los trabajos de
    «desde una foto». Se quitan las que entraron solas (auto) desde uno de esos trabajos; lo guardado a mano se respeta.
    -> cuántas se quitaron."""
    n = 0
    for f in BIBLIOTECA.glob("*/asset.json"):
        a = json.loads(f.read_text(encoding="utf-8"))
        o = a.get("origen") or {}
        if a.get("tipo") != "pieza_meshy" or not o.get("auto") or not o.get("trabajo"):
            continue
        d = leer(o["trabajo"])
        if not d or not es_desde_foto(d):
            continue
        shutil.rmtree(f.parent)
        with CANDADO:
            d = leer(o["trabajo"])
            (d.get("en_biblioteca") or {}).pop(o.get("pieza") or "", None)
            escribir(d)
        n += 1
    return n


def importar_piezas_hechas():
    """Las piezas que Meshy hizo antes de que se guardaran solas (26-11-2026) entran a la biblioteca una vez, con el
    nombre que tienen en su mueble. Una que ya se había guardado a mano (sin la pieza anotada) se reconoce por trabajo y
    nombre, y no se duplica. -> cuántas entraron."""
    existentes = [json.loads(f.read_text(encoding="utf-8")) for f in BIBLIOTECA.glob("*/asset.json")]
    n = 0
    for crudo in sorted(TRABAJOS.glob("*/piezas/*_meshy.glb")):
        id_, pid = crudo.parent.parent.name, crudo.name[:-len("_meshy.glb")]
        d = leer(id_)
        if not d or d.get("estado") in ("evaluando", "planificando", "construyendo") or not (crudo.parent / f"{pid}.glb").exists():
            continue
        if es_desde_foto(d):     # el mueble entero de «desde una foto» ya está en Mis muebles: no es una pieza
            continue
        marca = huella(crudo)
        if ((d.get("en_biblioteca") or {}).get(pid) or {}).get("huella") == marca:
            continue
        plan = d.get("plan") or {}
        p = next((x for x in plan.get("piezas", []) if x["id"] == pid), None)
        if not p and (carpeta(id_) / "plan_construido.json").exists():
            construido = json.loads((carpeta(id_) / "plan_construido.json").read_text(encoding="utf-8"))
            p = next((x for x in construido.get("piezas", []) if x["id"] == pid), None)
        p = p or {"id": pid, "nombre": pid.replace("_", " ").capitalize(), "tipo": "organica"}
        legado = next((a for a in existentes if a.get("tipo") == "pieza_meshy" and (a.get("origen") or {}).get("trabajo") == id_
                       and not (a.get("origen") or {}).get("pieza") and a.get("nombre") == p.get("nombre")), None)
        if legado:
            with CANDADO:
                d = leer(id_)
                d.setdefault("en_biblioteca", {})[pid] = {"id": legado["id"], "huella": marca}
                escribir(d)
            continue
        if pieza_a_biblioteca(id_, p, plan, d.get("autor") or "", auto=True):
            n += 1
    return n


def asset_desde_trabajo(b):
    t = leer(b.get("trabajo", ""))
    if not t or t.get("estado") != "listo":
        raise ValueError("Ese trabajo no está terminado.")
    trabajo = carpeta(t["id"])
    nombre = str(b.get("nombre") or "").strip()[:80]
    meta = {"autor": str(b.get("autor") or "")[:80], "creado": ahora(), "categoria": str(b.get("categoria") or "")[:40],
            "origen": {"trabajo": t["id"]}}
    if not b.get("pieza"):
        meta.update(id=nuevo_id("mueble"), tipo="mueble", nombre=nombre or t.get("nombre") or "Mueble",
                    medidas=t["plan"]["medidas"], plan=t["plan"], piezas=t["resultado"]["piezas"])
        c = BIBLIOTECA / meta["id"]
        c.mkdir(parents=True)
        shutil.copy2(trabajo / "resultado" / "modelo.glb", c / "modelo.glb")
        if (trabajo / "resultado" / "modelo.usdz").exists():
            shutil.copy2(trabajo / "resultado" / "modelo.usdz", c / "modelo.usdz")
    else:
        p = next((x for x in t["plan"]["piezas"] if x["id"] == b["pieza"]), None)
        if not p:
            raise ValueError("Esa pieza no está en el plan.")
        sub = pz.subplan(t["plan"], p["id"])
        meshy_glb = trabajo / "piezas" / f"{(p.get('igual_a') or p['id'])}.glb"
        if p["metodo"] == "meshy" and meshy_glb.exists():
            # la de Meshy, una vez por modelo: si ya se guardó sola, se devuelve esa (con el nombre que se le dé ahora)
            a = pieza_a_biblioteca(t["id"], p, t["plan"], meta["autor"], nombre=nombre, categoria=meta["categoria"],
                                   miniatura=b.get("miniatura"))
            if nombre and a.get("nombre") != nombre:
                a["nombre"] = nombre
                guardar_asset(a)
            return a
        else:
            meta.update(id=nuevo_id("pieza"), tipo="pieza_blender", nombre=nombre or p["nombre"], medidas=sub["medidas"], plan=sub)
            c = BIBLIOTECA / meta["id"]
            c.mkdir(parents=True)
            (c / "plan.json").write_text(json.dumps(sub, ensure_ascii=False), encoding="utf-8")
            r = blender(c / "plan.json", c / "tmp", timeout=300)
            if r.returncode != 0 or not (c / "tmp" / "modelo.glb").exists():
                shutil.rmtree(c, ignore_errors=True)
                raise RuntimeError("Blender no pudo armar la pieza sola.")
            shutil.move(str(c / "tmp" / "modelo.glb"), c / "modelo.glb")
            shutil.rmtree(c / "tmp", ignore_errors=True)
    poner_miniatura(BIBLIOTECA / meta["id"], b.get("miniatura"))
    guardar_asset(meta)
    return meta


def asset_importado(b):
    datos = glb_de_cuerpo(b)
    med = b.get("medidas") or {}
    meta = {"id": nuevo_id("modelo"), "tipo": "importado", "nombre": str(b.get("nombre") or "Modelo importado")[:80],
            "categoria": str(b.get("categoria") or "")[:40], "autor": str(b.get("autor") or "")[:80], "creado": ahora(),
            "medidas": {k: float(med.get(k) or 0) for k in ("ancho", "fondo", "alto")}, "origen": {"importado": True}}
    c = BIBLIOTECA / meta["id"]
    c.mkdir(parents=True)
    (c / "modelo.glb").write_bytes(datos)
    poner_miniatura(c, b.get("miniatura"))
    guardar_asset(meta)
    miniatura_en_segundo_plano(c)
    return meta


def resumen_asset(a):
    c = BIBLIOTECA / a["id"]
    return {k: a.get(k) for k in ("id", "tipo", "nombre", "categoria", "autor", "creado", "medidas", "descripcion", "origen", "piezas")} | {
        "modo": (a.get("plan") or {}).get("modo", ""), "ficha": ((a.get("plan") or {}).get("ficha") or {}).get("tipo", ""),
        "miniatura": (c / "miniatura.jpg").exists(), "cerca": (c / "cerca.png").exists(), "parametrico": bool(a.get("plan")),
        "bytes": (c / "modelo.glb").stat().st_size if (c / "modelo.glb").exists() else 0,
        "usdz": (c / "modelo.usdz").stat().st_size if (c / "modelo.usdz").exists() else 0}


def glb_de_cuerpo(b, tope=60_000_000):
    datos = base64.b64decode(re.sub(r"^data:[^,]*,", "", str(b.get("glb") or "")) or b"")
    if datos[:4] != b"glTF":
        raise ValueError("El archivo no es un GLB.")
    if len(datos) > tope:
        raise ValueError(f"El GLB pesa más de {tope // 1_000_000} MB.")
    return datos


def convertir_suelto(b):
    """Un GLB cualquiera → USDZ, sin guardarlo en ninguna parte (carpeta temporal que se borra al terminar)."""
    datos = glb_de_cuerpo(b)
    nombre = str(b.get("nombre") or "Modelo").strip()[:80] or "Modelo"
    with tempfile.TemporaryDirectory(dir="/tmp") as t:
        glb, usdz = Path(t) / "entrada.glb", Path(t) / "salida.usdz"
        glb.write_bytes(datos)
        informe = hacer_usdz(glb, usdz, nombre, animar=bool(b.get("animar")))
        return informe | {"usdz": base64.b64encode(usdz.read_bytes()).decode()}


# ---------------- desde una foto (demo-aureo) ----------------
def demo(ruta, binario=False):
    """Un pedido firmado a demo-aureo (la misma clave y la misma firma que usa Jarvis con él)."""
    ts = str(int(time.time()))
    firma = hmac.new(clave(), f"{ts}\n".encode(), hashlib.sha256).hexdigest()
    pedido = urllib.request.Request(DEMO + ruta, headers={"X-Aureo-Timestamp": ts, "X-Aureo-Signature": f"sha256={firma}"})
    with urllib.request.urlopen(pedido, timeout=120) as r:
        datos = r.read()
    return datos if binario else json.loads(datos)


def desde_foto(b):
    """Un mueble hecho «desde una foto» (Meshy hace el mueble entero, en demo-aureo) como trabajo terminado de aquí: la foto,
    la imagen limpia que se aprobó, el GLB y su USDZ, con un plan de una sola pieza de Meshy. Así sale en «Mis muebles»
    como los otros, con sus referencias, y reconstruirlo reutiliza el modelo sin volver a pagarlo. Una vez por trabajo de
    demo-aureo: si ya se importó, devuelve el que hay."""
    slug = str(b.get("slug") or "")
    if not re.match(r"^[A-Za-z0-9._-]{6,160}$", slug):
        raise ValueError("Falta el trabajo de origen.")
    with CANDADO:
        for f in TRABAJOS.glob("*/estado.json"):
            d = json.loads(f.read_text(encoding="utf-8"))
            if (d.get("origen") or {}).get("demo_aureo") == slug:
                return d
    snap = demo(f"/v1/jobs/{slug}")
    if snap.get("estado") != "done":
        raise ValueError("Ese mueble todavía no está terminado.")
    glb = demo(f"/files/{slug}/model.glb", binario=True)
    if glb[:4] != b"glTF":
        raise ValueError("El modelo de ese mueble no es un GLB.")
    real = snap.get("medidas_reales") or {}
    medidas = {"ancho": float(real.get("ancho") or 0), "fondo": float(real.get("largo") or 0), "alto": float(real.get("alto") or 0)}
    m = (snap.get("entregables") or {}).get("medidas_medidas") or {}
    medido = {k: round(float(m.get(o) or 0) * 100, 1) for k, o in (("ancho", "ancho"), ("fondo", "largo"), ("alto", "alto"))}
    nombre = str(b.get("nombre") or slug)[:80]
    categoria = str(snap.get("categoria") or "otro")[:40]
    pieza = {"id": "mueble", "nombre": "Mueble completo (Meshy)", "tipo": "organica", "metodo": "meshy", "x": 0, "y": 0, "z": 0,
             "ancho": medidas["ancho"], "fondo": medidas["fondo"], "alto": medidas["alto"], "material": "", "animar": False,
             "bisagra": "ninguna", "padre": "", "requiere": "", "espesor": 0, "forma": "caja", "igual_a": "",
             "descripcion": "El mueble entero, modelado por Meshy desde la foto.", "prompt_imagen": "", "detalle": "alto",
             "cantidad": 0, "codigo": ""}
    plan = {"nombre": nombre, "categoria": categoria, "colocacion": snap.get("colocacion") or "piso",
            "resumen": "Hecho entero con Meshy desde una foto: la forma, las telas y los cojines salen del modelo.",
            "medidas": medidas, "materiales": [], "piezas": [pieza], "supuestos": [], "modo": "meshy", "animaciones": False,
            "detalle": "alto", "ficha": None, "medicion": None}
    id_ = nuevo_id("t")
    c = carpeta(id_)
    (c / "resultado").mkdir(parents=True)
    (c / "piezas").mkdir()
    # el modelo de Meshy tal cual, como pieza ya modelada: reconstruir lo reutiliza sin volver a pagar
    (c / "piezas" / "mueble_meshy.glb").write_bytes(glb)
    try:                               # la imagen limpia aprobada es el primer plano con que Meshy hizo el mueble
        (c / "piezas" / "mueble_cerca.png").write_bytes(demo(f"/files/{slug}/front.png", binario=True))
    except Exception:
        pass                           # sin la imagen igual queda el mueble
    for origen, destino in (("original.jpg", "foto.jpg"), ("input.png", "foto.png")):
        f = DEMO_TRABAJOS / slug / origen
        if f.is_file():
            shutil.copy2(f, c / destino)
            break
    d = {"id": id_, "nombre": nombre, "autor": str(b.get("autor") or "")[:80], "creado": ahora(), "estado": "construyendo",
         "progreso": [{"t": ahora(), "texto": "Trayendo el mueble de Meshy y dejando una versión liviana para el visor…"}],
         "costo_usd": round(float(snap.get("costo_usd") or 0) + 0.65, 4), "plan": plan, "error": None,
         "ficha": None, "estimado": None,
         "entrada": {"medidas": medidas, "modo": "meshy", "animaciones": False, "detalle": "alto", "prompt": "",
                     "tiene_grifo": False, "alto_extra": 0, "categoria": categoria, "base_asset": ""},
         "resultado": {"piezas": [], "meshy": ["mueble"], "medidas": {"pedido_cm": medidas, "medido_cm": medido}},
         "origen": {"demo_aureo": slug, "creditos": snap.get("creditos_gastados") or 0}}
    escribir(d)
    threading.Thread(target=terminar_desde_foto, args=(id_,), daemon=True).start()
    return d


# ---------------- texturas (Iga, 27-11: cambiar la textura de un mueble de Meshy por una de la biblioteca) ----------------
AJUSTES_TEXTURA = {"escala": (0.25, 4.0, 1.0), "relieve": (0.0, 1.0, 0.35), "tono": (0.0, 1.0, 0.35), "brillo": (0.5, 1.6, 1.0),
                   "contraste": (0.5, 1.6, 1.0), "saturacion": (0.0, 2.0, 1.0), "matiz": (-180.0, 180.0, 0.0),
                   "umbral": (0.0, 120.0, 40.0)}
ARCHIVO_TEXTURA = ("trama.jpg", "normal.jpg", "aspereza.jpg")


def texturas():
    """Las texturas de la biblioteca (por ahora, las tramas de tela de telas.py) para elegir en Jarvis."""
    return [{"id": i, "nombre": t.get("nombre") or i, "parecido": t.get("parecido") or "", "fuente": t.get("fuente") or "",
             "muestra_cm": [round(t["mm"][0] / 10, 1), round(t["mm"][1] / 10, 1)] if t.get("mm") else None, "tipo": "tela"}
            for i, t in telas.catalogo().items()]


def ajustes_textura(b):
    """Los ajustes pedidos, dentro de sus rangos (lo que no viene, con su valor de siempre)."""
    a = {}
    for k, (lo, hi, defecto) in AJUSTES_TEXTURA.items():
        try:
            v = float(b.get(k, defecto))
        except (TypeError, ValueError):
            v = defecto
        a[k] = round(min(max(v, lo), hi), 3)
    return a


def color_de_glb(glb: Path):
    """La imagen de color (baseColorTexture) de un GLB, como imagen de Pillow."""
    from PIL import Image
    datos = glb.read_bytes()
    largo = struct.unpack("<I", datos[12:16])[0]
    j = json.loads(datos[20:20 + largo])
    inicio = 20 + largo + 8
    mat = (j.get("materials") or [{}])[0]
    tex = ((mat.get("pbrMetallicRoughness") or {}).get("baseColorTexture") or {}).get("index")
    if tex is None:
        raise ValueError("El modelo no tiene textura de color.")
    vista = j["bufferViews"][j["images"][j["textures"][tex]["source"]]["bufferView"]]
    a = inicio + vista.get("byteOffset", 0)
    return Image.open(io.BytesIO(datos[a:a + vista["byteLength"]])).convert("RGB")


def mascara_tapiz(glb: Path, destino: Path, umbral=40.0):
    """Dónde va la textura nueva (blanco) y dónde no (negro): todo, menos lo casi negro de la piel del modelo (las patas
    de metal negro del Arko), sin puntitos sueltos y un poco más ancho. umbral 0 = todo el mueble. -> parte con textura."""
    import numpy as np
    from PIL import Image, ImageFilter
    color = color_de_glb(glb)
    lum = np.asarray(color, dtype=np.float32).mean(2)
    oscuro = Image.fromarray(((lum < umbral) * 255).astype(np.uint8))
    oscuro = oscuro.filter(ImageFilter.MinFilter(7)).filter(ImageFilter.MaxFilter(11))
    tapiz = Image.fromarray(255 - np.asarray(oscuro)).filter(ImageFilter.GaussianBlur(2))
    tapiz.save(destino)
    return round(float((np.asarray(tapiz) > 128).mean()), 3)


def retexturar(id_, b):
    """Una versión nueva de un mueble de Meshy con otra textura y otros colores: un trabajo aparte (el original no se toca),
    con la misma foto y el mismo plan. Se hornea con Blender (retexturar.py) fuera del pedido. -> el trabajo nuevo."""
    d = leer(id_)
    if not es_desde_foto(d) or d.get("estado") != "listo":
        raise ValueError("Solo se cambia la textura de un mueble de Meshy terminado.")
    origen = carpeta(id_) / "resultado" / "modelo.glb"
    if not origen.exists():
        raise ValueError("Ese mueble no tiene modelo.")
    tela = str(b.get("tela") or "")
    cat = telas.catalogo()
    if tela and tela not in cat:
        raise ValueError("Esa textura no está en la biblioteca.")
    a = ajustes_textura(b)
    if not tela and (a["brillo"], a["contraste"], a["saturacion"], a["matiz"]) == (1.0, 1.0, 1.0, 0.0):
        raise ValueError("Elige una textura o cambia algún color.")
    nombre_base = re.sub(r"\s*·\s*(con|textura) .*$", "", d.get("nombre") or "Mueble")
    detalle = cat[tela]["nombre"].lower() if tela else "colores ajustados"
    sufijo = f" · con {detalle}"
    nuevo = {"id": nuevo_id("t"), "nombre": nombre_base[:80 - len(sufijo)].rstrip() + sufijo, "autor": str(b.get("autor") or "")[:80],
             "creado": ahora(), "estado": "construyendo", "error": None, "ficha": d.get("ficha"), "estimado": None,
             "progreso": [{"t": ahora(), "texto": "Poniendo la textura y horneando la piel del mueble…"}],
             "costo_usd": 0, "plan": d.get("plan"), "entrada": d.get("entrada"),
             "resultado": {k: v for k, v in (d.get("resultado") or {}).items() if k in ("piezas", "meshy", "medidas")},
             "origen": {"retexturado_de": id_, "tela": tela, "ajustes": a,
                        "demo_aureo_de": (d.get("origen") or {}).get("demo_aureo") or (d.get("origen") or {}).get("demo_aureo_de")}}
    c = carpeta(nuevo["id"])
    (c / "resultado").mkdir(parents=True)
    (c / "piezas").mkdir()
    for f in list(carpeta(id_).glob("foto.*")) + [carpeta(id_) / "frontal.png"]:
        if f.is_file():
            shutil.copy2(f, c / f.name)
    for f in (carpeta(id_) / "piezas").glob("mueble*"):
        shutil.copy2(f, c / "piezas" / f.name)          # lo de Meshy, para no volver a pagarlo
    escribir(nuevo)
    threading.Thread(target=hilo_retexturar, args=(nuevo["id"], origen, tela, a), daemon=True).start()
    return nuevo


def hilo_retexturar(id_, origen: Path, tela, a):
    c = carpeta(id_)
    try:
        masc = c / "mascara.png"
        parte = mascara_tapiz(origen, masc, a["umbral"])
        args = [origen, c / "resultado" / "modelo.glb", masc] + (["--tela", telas.catalogo()[tela]["carpeta"]] if tela else [])
        for k in ("escala", "relieve", "tono", "brillo", "contraste", "saturacion", "matiz"):
            args += [f"--{k}", a[k]]
        with CONVERSIONES:
            r = blender(*args, timeout=900, script=RETEXTURAR)
        linea = next((x for x in (r.stdout + r.stderr).splitlines() if x.startswith("[retexturar] {")), "")
        if r.returncode != 0 or not linea:
            raise RuntimeError(next((x for x in reversed((r.stdout + r.stderr).splitlines()) if x.strip()), "sin detalle")[:300])
        informe = json.loads(linea[len("[retexturar] "):]) | {"parte_con_textura": parte}
        shutil.copy2(c / "resultado" / "modelo.glb", c / "piezas" / "mueble.glb")
        d = leer(id_)
        cambiar(id_, estado="listo", progreso=[], resultado=(d.get("resultado") or {}) | {"retexturado": informe})
        usdz_de_trabajo(id_)
    except Exception as e:
        traceback.print_exc()
        cambiar(id_, estado="fallo", error=f"No se pudo cambiar la textura: {mensaje_humano(e)}"[:300])


def aligerar(entrada: Path, salida: Path, tris=100_000):
    """El modelo liviano para el visor, la realidad aumentada y el USDZ (aligerar.py). -> lo que hizo."""
    with CONVERSIONES:
        r = blender(entrada, salida, "--tris", tris, timeout=600, script=ALIGERAR)
    linea = next((x for x in (r.stdout + r.stderr).splitlines() if x.startswith("[aligerar] {")), "")
    if r.returncode != 0 or not linea or not salida.exists():
        raise RuntimeError("no se pudo aligerar: " + next((x for x in reversed((r.stdout + r.stderr).splitlines()) if x.strip()), "sin detalle")[:300])
    return json.loads(linea[11:])


def terminar_desde_foto(id_):
    """Lo lento de traer un mueble de Meshy, fuera del pedido: la versión liviana (si no se puede, va el modelo tal
    cual) y después su USDZ."""
    c = carpeta(id_)
    crudo, modelo = c / "piezas" / "mueble_meshy.glb", c / "resultado" / "modelo.glb"
    liviano = None
    try:
        liviano = aligerar(crudo, modelo)
    except Exception as e:
        print(f"[{id_}] {e}", flush=True)
        shutil.copy2(crudo, modelo)
    shutil.copy2(modelo, c / "piezas" / "mueble.glb")
    d = leer(id_)
    cambiar(id_, estado="listo", progreso=[], resultado=(d.get("resultado") or {}) | ({"liviano": liviano} if liviano else {}))
    usdz_de_trabajo(id_)


def usdz_de_trabajo(id_):
    salida = carpeta(id_) / "resultado"
    if (salida / "modelo.usdz").exists():
        return
    try:
        informe = hacer_usdz(salida / "modelo.glb", salida / "modelo.usdz", (leer(id_) or {}).get("nombre") or "Mueble")
        cambiar(id_, resultado=(leer(id_).get("resultado") or {}) | {"usdz": informe["bytes"]})
    except Exception as e:
        print(f"[{id_}] USDZ: {e}", flush=True)


# ---------------- HTTP ----------------
def clave():
    k = config.var("AUREO_SHARED_KEY")
    if not k:
        raise RuntimeError("falta AUREO_SHARED_KEY")
    return k.encode()


def verificar(cuerpo, ts, firma):
    try:
        t = int(ts or "")
    except ValueError:
        return "sin marca de tiempo"
    if abs(time.time() - t) > VENTANA:
        return "firma vencida"
    esperado = "sha256=" + hmac.new(clave(), str(t).encode() + b"\n" + cuerpo, hashlib.sha256).hexdigest()
    return "" if hmac.compare_digest(esperado, str(firma or "")) else "firma inválida"


ARCHIVO_TRABAJO = re.compile(r"^(foto\.(jpg|png|webp)|entrada\.png|frontal\.png|superior\.png|lateral\.png|tres_cuartos\.png|resultado/modelo\.(glb|usdz)|piezas/[a-z0-9_]+(_cerca\.png|\.glb))$")
ARCHIVO_ASSET = {"modelo.glb": "model/gltf-binary", "modelo.usdz": "model/vnd.usdz+zip", "miniatura.jpg": "image/jpeg", "cerca.png": "image/png"}
TIPOS = {".glb": "model/gltf-binary", ".usdz": "model/vnd.usdz+zip", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}


class Manejador(BaseHTTPRequestHandler):
    server_version = "AureoGen/2.0"

    def log_message(self, f, *a):
        sys.stderr.write("%s %s\n" % (self.address_string(), f % a))

    def _json(self, codigo, datos):
        b = json.dumps(datos, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _archivo(self, ruta: Path, tipo):
        b = ruta.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _entrada(self):
        largo = int(self.headers.get("Content-Length") or 0)
        if largo > 90_000_000:
            raise ValueError("Demasiado grande.")
        cuerpo = self.rfile.read(largo) if largo else b""
        motivo = verificar(cuerpo, self.headers.get("X-Aureo-Timestamp"), self.headers.get("X-Aureo-Signature"))
        if motivo:
            sys.stderr.write(f"[auth] {motivo}\n")
            self._json(401, {"error": "No autorizado."})
            return None
        try:
            return json.loads(cuerpo) if cuerpo else {}
        except json.JSONDecodeError:
            self._json(400, {"error": "El cuerpo no es JSON."})
            return None

    def _rutear(self, metodo):
        u = urlparse(self.path)
        partes = [x for x in u.path.split("/") if x]
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path in ("/health", "/"):
            return self._json(200, {"ok": True, "servicio": "aureo-gen", "blender": Path(BLENDER).exists(),
                                    "trabajos": str(TRABAJOS), "biblioteca": str(BIBLIOTECA)})
        b = self._entrada()
        if b is None:
            return
        if partes == ["v2", "fichas"] and metodo == "GET":
            return self._json(200, fi.publicas())
        if partes[:2] == ["v2", "trabajos"]:
            return self._trabajos(metodo, partes[2:], q, b)
        if partes[:2] == ["v2", "biblioteca"]:
            return self._biblioteca(metodo, partes[2:], q, b)
        if partes == ["v2", "texturas"] and metodo == "GET":
            return self._json(200, texturas())
        if len(partes) == 4 and partes[:2] == ["v2", "texturas"] and partes[3] == "archivo" and metodo == "GET":
            t = telas.catalogo().get(partes[2])
            f = q.get("f", "")
            if not t or f not in ARCHIVO_TEXTURA or not (t["carpeta"] / f).is_file():
                return self._json(404, {"error": "Esa textura no existe."})
            return self._archivo(t["carpeta"] / f, "image/jpeg")
        if partes == ["v2", "usdz"] and metodo == "POST":
            return self._json(200, convertir_suelto(b))
        return self._json(404, {"error": "Ruta desconocida."})

    def do_GET(self):
        self._seguro("GET")

    def do_POST(self):
        self._seguro("POST")

    def do_DELETE(self):
        self._seguro("DELETE")

    def _seguro(self, metodo):
        try:
            self._rutear(metodo)
        except ValueError as e:
            self._json(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            self._json(500, {"error": f"Error del generador: {e}"[:300]})

    # ----- trabajos -----
    def _trabajos(self, metodo, resto, q, b):
        if not resto and metodo == "GET":
            lista = []
            for f in sorted(TRABAJOS.glob("*/estado.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:150]:
                d = json.loads(f.read_text(encoding="utf-8"))
                lista.append({k: d.get(k) for k in ("id", "nombre", "estado", "autor", "creado", "actualizado", "costo_usd")}
                             | {"modo": d["entrada"]["modo"], "medidas": d["entrada"]["medidas"],
                                # el tipo de mueble, para filtrar la lista en Jarvis (Iga, 27-11)
                                "categoria": (d.get("plan") or {}).get("categoria") or d["entrada"].get("categoria") or ""})
            return self._json(200, lista)
        if not resto and metodo == "POST":
            return self._json(201, con_archivos(crear_trabajo(b)))
        if resto == ["desde-foto"] and metodo == "POST":
            return self._json(201, con_archivos(desde_foto(b)))
        id_ = resto[0]
        if not ID.match(id_) or not leer(id_):
            return self._json(404, {"error": "Ese trabajo no existe."})
        d = leer(id_)
        if len(resto) == 1 and metodo == "GET":
            return self._json(200, con_archivos(d))
        accion = resto[1] if len(resto) > 1 else ""
        if accion == "archivo" and metodo == "GET":
            f = q.get("f", "")
            if not ARCHIVO_TRABAJO.match(f) or ".." in f:
                return self._json(404, {"error": "Ese archivo no existe."})
            ruta = carpeta(id_) / f
            if not ruta.exists():
                return self._json(404, {"error": "Ese archivo no existe."})
            return self._archivo(ruta, TIPOS[ruta.suffix])
        if metodo != "POST":
            return self._json(404, {"error": "Ruta desconocida."})
        ocupado = d["estado"] in ("evaluando", "planificando", "construyendo")
        if accion == "usdz":
            # los muebles hechos antes de que existiera el USDZ (o si falló al terminar): se hace ahora, de una vez
            salida = carpeta(id_) / "resultado"
            if ocupado or d["estado"] != "listo" or not (salida / "modelo.glb").exists():
                return self._json(409, {"error": "El mueble tiene que estar terminado."})
            informe = hacer_usdz(salida / "modelo.glb", salida / "modelo.usdz", d.get("nombre") or "Mueble")
            with CANDADO:
                d = leer(id_)
                d.setdefault("resultado", {})["usdz"] = informe["bytes"]
                escribir(d)
            return self._json(200, con_archivos(d))
        if accion == "retexturar":
            if ocupado:
                return self._json(409, {"error": "El trabajo está ocupado: espera a que termine."})
            try:
                return self._json(201, con_archivos(retexturar(id_, b)))
            except ValueError as e:
                return self._json(400, {"error": str(e)})
        if accion == "imagen":
            if ocupado or d["estado"] != "ficha_lista":
                return self._json(409, {"error": "La imagen se rehace mientras se revisa la ficha."})
            if not next(iter(carpeta(id_).glob("foto.*")), None):
                return self._json(400, {"error": "Este mueble no tiene foto: no hay imagen que rehacer."})
            extra = str(b.get("extra") or "").strip()[:800]
            if not extra:
                return self._json(400, {"error": "Escribe qué corregir de la imagen."})
            e = d["entrada"]
            e["correcciones"] = (e.get("correcciones") or []) + [extra]
            e["prompt"] = "\n".join(x for x in (e.get("prompt") or "", f"Corrección de la imagen: {extra}") if x)[:3000]
            cambios = {"entrada": e, "estado": "evaluando", "error": None}
            if b.get("ficha"):
                cambios["ficha"] = fi.normalizar(b["ficha"])
            cambiar(id_, **cambios)
            threading.Thread(target=hilo_rehacer_imagen, args=(id_, extra, bool(b.get("reevaluar"))), daemon=True).start()
            return self._json(200, con_archivos(leer(id_)))
        if accion == "ficha":
            if ocupado:
                return self._json(409, {"error": "El trabajo está ocupado: espera a que termine."})
            ficha = fi.normalizar(b.get("ficha") or {})
            cambiar(id_, ficha=ficha, estado="planificando", error=None)
            threading.Thread(target=hilo_planificar, args=(id_,), daemon=True).start()
            return self._json(200, con_archivos(leer(id_)))
        if accion == "plan":
            if ocupado:
                return self._json(409, {"error": "El trabajo está ocupado: espera a que termine."})
            plan = pl.normalizar(b.get("plan") or {}, (b.get("plan") or {}).get("medidas"), d["entrada"]["modo"])
            for k in ("modo", "animaciones", "detalle"):
                plan[k] = d["plan"].get(k) if d.get("plan") else d["entrada"].get(k)
            nuevo = cambiar(id_, plan=plan, estado="plan_listo" if d["estado"] != "listo" else "listo",
                            estimado=pl.costo_estimado(plan, modeladas(id_)))
            return self._json(200, con_archivos(nuevo))
        if accion == "replanificar":
            if ocupado:
                return self._json(409, {"error": "El trabajo está ocupado: espera a que termine."})
            cambiar(id_, estado="planificando", error=None)
            threading.Thread(target=hilo_planificar, args=(id_, str(b.get("indicacion") or "")[:1500]), daemon=True).start()
            return self._json(200, con_archivos(leer(id_)))
        if accion == "construir":
            if ocupado or not d.get("plan"):
                return self._json(409, {"error": "Ese trabajo no está listo para construir."})
            cambiar(id_, estado="construyendo", error=None, progreso=[])
            threading.Thread(target=hilo_construir, args=(id_,), daemon=True).start()
            return self._json(200, con_archivos(leer(id_)))
        return self._json(404, {"error": "Acción desconocida."})

    # ----- biblioteca -----
    def _biblioteca(self, metodo, resto, q, b):
        if not resto and metodo == "GET":
            lista = [resumen_asset(json.loads(f.read_text(encoding="utf-8")))
                     for f in sorted(BIBLIOTECA.glob("*/asset.json"), key=lambda x: x.stat().st_mtime, reverse=True)]
            return self._json(200, lista)
        if not resto and metodo == "POST":
            return self._json(201, resumen_asset(asset_desde_trabajo(b)))
        if resto == ["importar"] and metodo == "POST":
            return self._json(201, resumen_asset(asset_importado(b)))
        a = leer_asset(resto[0])
        if not a:
            return self._json(404, {"error": "No está en la biblioteca."})
        c = BIBLIOTECA / a["id"]
        if len(resto) == 1 and metodo == "GET":
            return self._json(200, a | {"resumen": resumen_asset(a)})
        if len(resto) == 1 and metodo == "DELETE":
            shutil.rmtree(c)
            return self._json(200, {"ok": True})
        if resto[1:] == ["archivo"] and metodo == "GET":
            f = q.get("f", "")
            if f not in ARCHIVO_ASSET or not (c / f).exists():
                return self._json(404, {"error": "Ese archivo no existe."})
            return self._archivo(c / f, ARCHIVO_ASSET[f])
        if resto[1:] == ["miniatura"] and metodo == "POST":
            poner_miniatura(c, b.get("miniatura"))
            return self._json(200, resumen_asset(a))
        if resto[1:] == ["usdz"] and metodo == "POST":
            if not (c / "modelo.glb").exists():
                return self._json(409, {"error": "Este modelo no tiene GLB."})
            hacer_usdz(c / "modelo.glb", c / "modelo.usdz", a.get("nombre") or "Modelo")
            return self._json(200, resumen_asset(a))
        return self._json(404, {"error": "Ruta desconocida."})


def numero(v, campo, maximo=2000):
    try:
        n = float(str(v).replace(",", "."))
    except ValueError:
        raise ValueError(f"{campo}: escribe un número en centímetros.")
    if not 0 < n <= maximo:
        raise ValueError(f"{campo}: escribe la medida real en centímetros.")
    return round(n, 1)


def crear_trabajo(b):
    med = b.get("medidas") or {}
    medidas = {"ancho": numero(med.get("ancho"), "El ancho"), "fondo": numero(med.get("fondo"), "El fondo"),
               "alto": numero(med.get("alto"), "El alto")}
    modo = b.get("modo") if b.get("modo") in ("blender", "hibrido") else "hibrido"
    detalle = b.get("detalle") if b.get("detalle") in pz.POLIGONOS else "medio"
    foto = str(b.get("foto") or "")
    base_asset = str(b.get("base_asset") or "")
    if not foto and not str(b.get("prompt") or "").strip() and not base_asset:
        raise ValueError("Hace falta una foto o una descripción del mueble.")
    if base_asset and not leer_asset(base_asset):
        raise ValueError("Ese mueble no está en la biblioteca.")
    id_ = nuevo_id("t")
    c = carpeta(id_)
    c.mkdir(parents=True)
    if foto:
        m = re.match(r"^data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/=]+)$", foto)
        if not m:
            shutil.rmtree(c)
            raise ValueError("La foto tiene que ser JPG, PNG o WebP.")
        (c / f"foto.{'jpg' if m.group(1) == 'jpeg' else m.group(1)}").write_bytes(base64.b64decode(m.group(2)))
    d = {"id": id_, "nombre": str(b.get("nombre") or "").strip()[:80], "autor": str(b.get("autor") or "")[:80],
         "creado": ahora(), "estado": "planificando" if base_asset or b.get("sin_ficha") else "evaluando", "progreso": [],
         "costo_usd": 0, "plan": None, "error": None, "ficha": None,
         "entrada": {"medidas": medidas, "modo": modo, "animaciones": bool(b.get("animaciones", True)), "detalle": detalle,
                     "prompt": str(b.get("prompt") or "")[:2000], "tiene_grifo": bool(b.get("tiene_grifo")),
                     "alto_extra": float(b.get("alto_extra") or 0), "categoria": str(b.get("categoria") or "")[:40],
                     "base_asset": base_asset}}
    escribir(d)
    threading.Thread(target=hilo_planificar if d["estado"] == "planificando" else hilo_evaluar, args=(id_,), daemon=True).start()
    return d


def reconciliar():
    """Lo que quedó a medias por un reinicio se marca como fallido (con el plan intacto, se puede volver a construir)."""
    for f in TRABAJOS.glob("*/estado.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("estado") == "construyendo" and (d.get("origen") or {}).get("retexturado_de"):
            d["estado"], d["error"] = "fallo", "El servicio se reinició mientras se cambiaba la textura. Vuelve a pedirlo."
            escribir(d)
            continue
        if d.get("estado") == "construyendo" and (d.get("origen") or {}).get("demo_aureo"):
            # un mueble de Meshy que se estaba aligerando: se termina de nuevo (ya está pagado y descargado)
            threading.Thread(target=terminar_desde_foto, args=(d["id"],), daemon=True).start()
            continue
        if d.get("estado") in ("evaluando", "planificando", "construyendo"):
            d["estado"] = "plan_listo" if d["estado"] == "construyendo" and d.get("plan") else ("ficha_lista" if d.get("ficha") else "fallo")
            d["error"] = "El servicio se reinició a mitad de camino. Vuelve a intentarlo (lo ya pagado a Meshy se reutiliza)."
            escribir(d)


def main():
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    TRABAJOS.mkdir(parents=True, exist_ok=True)
    BIBLIOTECA.mkdir(parents=True, exist_ok=True)
    reconciliar()
    try:
        n = quitar_muebles_de_la_biblioteca()
        if n:
            print(f"biblioteca: {n} mueble(s) completo(s) de «desde una foto» salieron de las piezas", flush=True)
        n = importar_piezas_hechas()
        if n:
            print(f"biblioteca: {n} pieza(s) de Meshy ya hechas entraron a la biblioteca", flush=True)
    except Exception:            # la biblioteca no impide que el servicio parta
        traceback.print_exc()

    def completar_miniaturas():
        try:
            n = miniaturas_que_faltan()
            if n:
                print(f"biblioteca: {n} miniatura(s) hechas con Blender", flush=True)
        except Exception:
            traceback.print_exc()
    threading.Thread(target=completar_miniaturas, daemon=True).start()
    puerto = int(os.environ.get("PORT", "8100"))
    print(f"aureo-gen en 0.0.0.0:{puerto} · blender {BLENDER} ({'sí' if Path(BLENDER).exists() else 'NO'})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", puerto), Manejador).serve_forever()


if __name__ == "__main__":
    main()
