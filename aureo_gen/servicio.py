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
USDZ para la realidad aumentada del iPhone (a_usdz.py, Y arriba, en metros, comprobado contra el GLB):
  cada mueble terminado sale con resultado/modelo.usdz · POST /v2/trabajos/<id>/usdz (los de antes)
  POST /v2/biblioteca/<id>/usdz · POST /v2/usdz {glb, nombre, animar} (un GLB cualquiera, sin guardarlo)
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from generator import config

from . import fichas as fi
from . import piezas as pz
from . import planificar as pl

DATOS = Path(os.environ.get("AUREO_DATOS", "/data"))
TRABAJOS, BIBLIOTECA = DATOS / "trabajos", DATOS / "biblioteca"
BLENDER = os.environ.get("BLENDER", "/opt/blender/blender")
CONSTRUIR = Path(__file__).resolve().parent / "construir.py"
A_USDZ = Path(__file__).resolve().parent / "a_usdz.py"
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


def con_archivos(d):
    """Qué imágenes tiene el trabajo, para que la pantalla no pida lo que no existe."""
    c = carpeta(d["id"])
    foto = next(iter(c.glob("foto.*")), None)
    return d | {"archivos": {"foto": foto.name if foto else "", "frontal": (c / "frontal.png").exists(),
                             "superior": (c / "superior.png").exists(), "usdz": (c / "resultado" / "modelo.usdz").exists()}}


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
                nombre=d.get("nombre") or plan.get("nombre"), estimado=pl.costo_estimado(plan))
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
        if cruda.exists():                       # reconstruir no vuelve a pagar: se lleva a la medida de ahora
            avance(id_, f"{p['nombre']}: ya estaba modelada, se reutiliza a su medida.")
            return p["id"], pz.escalar_a(cruda, p, dir_piezas / f"{p['id']}.glb"), 0
        avance(id_, f"{p['nombre']}: la IA hace el primer plano de la pieza…")
        img = pz.primer_plano(p, dir_piezas, foto)
        avance(id_, f"{p['nombre']}: Meshy la está modelando (detalle {p['detalle']})…")
        tipo_mat = next((m["tipo"] for m in plan["materiales"] if m["id"] == p.get("material")), "")
        glb, info = pz.modelar(p, img, dir_piezas, metalico=tipo_mat in ("metal", "cromo"))
        avance(id_, f"{p['nombre']}: lista ({info.get('creditos', '?')} créditos), a su medida.")
        return p["id"], glb, config.costo_imagen() + 0.65

    if unicas:
        avance(id_, f"{len(unicas)} pieza(s) van a Meshy: se generan en paralelo.")
        with ThreadPoolExecutor(max_workers=3) as ex:
            for fut in [ex.submit(una, p) for p in unicas]:
                try:
                    pid, glb, c = fut.result()
                    hechas[pid] = glb
                    costo += c
                except Exception as e:
                    traceback.print_exc()
                    avance(id_, f"Una pieza de Meshy falló ({mensaje_humano(e)}): se arma con geometría.")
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
    cambiar(id_, estado="listo", error=None, costo_usd=round(costo, 4),
            resultado={"piezas": piezas, "medidas": medidas, "bytes": (salida / "modelo.glb").stat().st_size,
                       "meshy": sorted(hechas), "usdz": usdz.get("bytes", 0)})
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
            meta.update(id=nuevo_id("pieza"), tipo="pieza_meshy", nombre=nombre or p["nombre"], medidas=sub["medidas"],
                        plan=sub, descripcion=p.get("descripcion", ""))
            c = BIBLIOTECA / meta["id"]
            c.mkdir(parents=True)
            shutil.copy2(meshy_glb, c / "modelo.glb")
            cerca = trabajo / "piezas" / f"{(p.get('igual_a') or p['id'])}_cerca.png"
            if cerca.exists():
                shutil.copy2(cerca, c / "cerca.png")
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


ARCHIVO_TRABAJO = re.compile(r"^(foto\.(jpg|png|webp)|entrada\.png|frontal\.png|superior\.png|resultado/modelo\.(glb|usdz)|piezas/[a-z0-9_]+(_cerca\.png|\.glb))$")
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
                             | {"modo": d["entrada"]["modo"], "medidas": d["entrada"]["medidas"]})
            return self._json(200, lista)
        if not resto and metodo == "POST":
            return self._json(201, con_archivos(crear_trabajo(b)))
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
            nuevo = cambiar(id_, plan=plan, estado="plan_listo" if d["estado"] != "listo" else "listo", estimado=pl.costo_estimado(plan))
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
    puerto = int(os.environ.get("PORT", "8100"))
    print(f"aureo-gen en 0.0.0.0:{puerto} · blender {BLENDER} ({'sí' if Path(BLENDER).exists() else 'NO'})", flush=True)
    ThreadingHTTPServer(("0.0.0.0", puerto), Manejador).serve_forever()


if __name__ == "__main__":
    main()
