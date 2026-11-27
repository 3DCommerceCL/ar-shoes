"""
Planificador de Aureo (decisión 038 de Jarvis): desde una foto (o solo una descripción) y las medidas, decide el mueble
pieza por pieza: qué es cada pieza, dónde va, con qué se hace (Blender o Meshy), cuáles se mueven, qué requiere qué y con
qué nivel de detalle se le pide cada pieza a Meshy. El plan lo revisa y lo corrige la persona antes de gastar.

Reutiliza la preconfiguración del generador de muebles de Aureo, no la reescribe:
  - generator_muebles.vision / categorias: qué objeto de la foto es el producto, su categoría y si va al piso o a la pared,
    con la nota de cada categoría (puertas cerradas, estantes vacíos, patas completas…).
  - generator.prompts + image_prep + proporcion: la vista frontal limpia con la excepción del herraje (el grifo y las
    manillas se quedan) y la silueta corregida a la proporción real. El plan se mide sobre esa imagen, como se hizo a mano
    con el mueble de cocina.
"""
import json
from pathlib import Path

from generator import analizar, config, image_prep, net, prompts, proporcion
from generator_muebles import categorias, vision

from . import color_foto, fichas, frentes, lavaplatos, seguro, telas

EJEMPLOS = Path(__file__).resolve().parent / "ejemplos"

TIPOS = ["carcasa", "panel", "cubierta", "puerta", "cajon", "repisa", "rejilla", "pata", "cilindro", "tirador", "vidrio",
         "cubeta", "llave", "cojin", "organica", "codigo"]
FORMAS = ["", "refrigerador", "verdulero", "barra", "barra_puntas", "pomo", "perfil", "cilindro", "conica", "cuadrada", "vidrio", "cuello_cisne", "cojin", "caja", "marco"]
TIPOS_MAT = ["madera", "melamina", "laca", "metal", "cromo", "vidrio", "piedra", "plastico", "tela", "cuero", "espejo"]
TEXTURAS = ["ninguna", "madera", "granito", "marmol", "ratan"]
# las tramas de tela de la biblioteca (decisión 042); "" en lo que no es tela
TEJIDOS = [""] + telas.ids()
MESHY_POLY = {"bajo": 6000, "medio": 15000, "alto": 40000}

ESQUEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["nombre", "categoria", "colocacion", "resumen", "medidas", "materiales", "piezas", "supuestos"],
    "properties": {
        "nombre": {"type": "string"},
        "categoria": {"type": "string"},
        "colocacion": {"type": "string", "enum": ["piso", "pared", "superficie"]},
        "resumen": {"type": "string"},
        "medidas": {"type": "object", "additionalProperties": False, "required": ["ancho", "fondo", "alto"],
                    "properties": {"ancho": {"type": "number"}, "fondo": {"type": "number"}, "alto": {"type": "number"}}},
        "materiales": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["id", "nombre", "tipo", "color", "textura", "tejido"],
            "properties": {"id": {"type": "string"}, "nombre": {"type": "string"}, "tipo": {"type": "string", "enum": TIPOS_MAT},
                           "color": {"type": "string"}, "textura": {"type": "string", "enum": TEXTURAS},
                           "tejido": {"type": "string", "enum": TEJIDOS}}}},
        "piezas": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["id", "nombre", "tipo", "metodo", "x", "y", "z", "ancho", "fondo", "alto", "material", "animar",
                         "bisagra", "padre", "requiere", "espesor", "forma", "igual_a", "descripcion", "prompt_imagen", "detalle",
                         "cantidad", "codigo"],
            "properties": {
                "id": {"type": "string"}, "nombre": {"type": "string"},
                "tipo": {"type": "string", "enum": TIPOS}, "metodo": {"type": "string", "enum": ["blender", "meshy"]},
                "x": {"type": "number"}, "y": {"type": "number"}, "z": {"type": "number"},
                "ancho": {"type": "number"}, "fondo": {"type": "number"}, "alto": {"type": "number"},
                "material": {"type": "string"}, "animar": {"type": "boolean"},
                "bisagra": {"type": "string", "enum": ["ninguna", "izquierda", "derecha", "arriba", "abajo"]},
                "padre": {"type": "string"}, "requiere": {"type": "string"}, "espesor": {"type": "number"},
                "forma": {"type": "string", "enum": FORMAS}, "igual_a": {"type": "string"},
                "descripcion": {"type": "string"}, "prompt_imagen": {"type": "string"},
                "detalle": {"type": "string", "enum": ["bajo", "medio", "alto"]},
                "cantidad": {"type": "number"}, "codigo": {"type": "string"}}}},
        "supuestos": {"type": "array", "items": {"type": "string"}},
    },
}

INSTRUCCION = """Eres el planificador de Aureo, un generador de muebles 3D a escala real. Tu salida se construye tal cual: un
programa en Blender arma cada pieza como una caja con la posición y el tamaño que digas, y las piezas orgánicas se generan
con IA (Meshy) desde una imagen de primer plano y se ajustan a su caja. Planifica el mueble pieza por pieza.

DATOS
- Medidas reales del mueble (cm): ancho {ancho}, fondo {fondo}, alto {alto}.{extra_alto}
- Categoría que sugiere la visión: {categoria} (va {colocacion}). Cuidado propio de esa categoría: {nota}
  Puede estar equivocada: en "categoria" escribe la correcta, una de: {lista}. "colocacion": piso, pared o superficie.
- Modo pedido: {modo_texto}
- Animaciones: {animaciones}
- Nivel de detalle por defecto para Meshy: {detalle}
- Indicaciones de la persona: {prompt}
{imagenes}

FICHA DEL MUEBLE (la confirmó la persona: MANDA sobre lo que creas ver en la foto; cada dato tiene que quedar en el plan)
{ficha}
Las ALTURAS de repisas, cajones y divisiones mídelas en la FOTO ORIGINAL (imagen 1) como fracción del alto del mueble:
la imagen limpia las puede correr. Si la ficha da las alturas, usa esas.
Si un dato de la ficha está vacío o dice que no se ve, NO lo tomes como "ninguno": pon lo típico de ese tipo de mueble
(por ejemplo, una repisa interior que se saca en cada módulo con puertas) y anótalo en "supuestos".

SISTEMA DE COORDENADAS (cm)
- Origen en la esquina FRONTAL-IZQUIERDA del mueble, a nivel del piso (mirando el mueble de frente).
- x hacia la derecha (0 a ancho), y hacia ATRÁS (0 es la cara del frente, fondo es la pared de atrás), z hacia arriba.
- Cada pieza es una caja: (x, y, z) es su esquina frontal-izquierda-inferior y (ancho, fondo, alto) su tamaño.
- z = 0 es el PISO y crece hacia ARRIBA: lo que va arriba (un congelador superior, una cubierta, un techo) tiene z MAYOR
  que lo que va abajo (un zócalo, un cajón inferior). x = 0 es el borde IZQUIERDO visto de frente.
- Todo dentro del mueble, salvo lo que sobresale hacia el frente (tiradores: y negativo hasta -6) o hacia arriba (una llave
  o grifo sobre la cubierta: z por sobre el alto).

CÓMO SE ARMA UN MUEBLE DE PANELES (closet, cómoda, mueble de cocina, velador, vitrina, librero, alacena, refrigerador)
- Una "carcasa" (costados, techo, piso y fondo; abierta al frente) detrás de las puertas: y desde el grosor de las puertas
  (1,8 cm) hasta el fondo. "espesor" = grosor de sus tableros (1,5 a 2,5 cm). Si los costados son distintos (roble vs
  blanco), usa paneles separados en vez de carcasa.
- Puertas: tipo "puerta", en y = 0 con fondo 1,8 (vidrio o marco: forma "vidrio"). bisagra: izquierda o derecha (las que
  abren hacia el lado), abajo (abatible que cae hacia el frente) o arriba (sube). Deja 0,3 cm entre puertas vecinas.
- Cajones: tipo "cajon": la caja es el cajón entero: el frente en y = 0 y su fondo hacia atrás (casi todo el fondo del
  mueble). Se arma solo el frente, los costados y el piso.
- Repisas interiores: "repisa" (tablero) o "rejilla" (de alambre, como la de un refrigerador). Si quedan detrás de una
  puerta, "requiere" = id de esa puerta.
- Un cajón o una puerta puede llevar MÁS DE UNA manilla (un cajón largo con dos): son varias piezas tirador con el
  mismo "padre", repartidas en su frente. No partas un frente en dos porque tenga dos manillas.
- Tiradores: tipo "tirador" (forma barra, pomo o perfil) con "padre" = id de la puerta o cajón que mueven, apoyados en su
  cara del frente (y de -3 a 0). La caja del tirador es la barra completa (una barra vertical: ancho ~1,5, alto 10-30).
- Zócalo, cubierta (tipo "cubierta"), divisiones y travesaños: "panel". Patas: "pata" (forma cilindro, conica o cuadrada).
  Un aro de pletina que abraza el mueble (sube por delante, pasa sobre la cubierta, baja por atrás y cierra por el piso)
  es UNA "pata" con forma "marco": su caja es el aro por fuera (ancho = lo que se ve de frente, 3 a 8 cm; y desde -1,5
  hasta el fondo + 1,5; z de 0 a lo más alto que llega) y "espesor" el grueso de la pletina (1 a 2 cm).
- REFRIGERADOR: la carcasa con forma "refrigerador" (chapa de acero, forro blanco, rieles bajo cada repisa y patas;
  "espesor" = pared, unos 3,5 cm), sus puertas con forma "refrigerador" (unos 5 cm de grueso en y = 0 a 5: frente de acero,
  forro, burlete y "cantidad" = balcones en la contrapuerta; los balcones NUNCA van como piezas aparte), las repisas como "rejilla" (malla metálica) que se sacan, el
  cajón verdulero como "cajon" con forma "verdulero" y una tapa de "vidrio" fija sobre él, y la manilla vertical como
  "tirador" barra en el lado contrario a la bisagra. Las puertas cubren el frente entero, una sobre otra.
- Tiradores de barra con puntas negras (como los de la foto de ejemplo): forma "barra_puntas".
- Cubeta de lavaplatos: "cubeta" (abierta arriba), una sola pieza con "cantidad" = número de cubetas (se arman lado a lado
  bajo un borde de acero, con desagüe y cañería hacia el muro): su borde arriba a ras de la cubierta y su profundidad real (15 a 20 cm),
  hundida en la carcasa; la cubierta se calará sola donde esté la cubeta. Llave o grifo: "llave", con la BASE sobre la
  cubierta DETRÁS de la cubeta (entre el borde de atrás de la cubeta y el de la cubierta), nunca sobre la taza, y la
  salida hacia el frente, sobre la taza: su caja va de la salida (adelante) a la base (atrás), con el largo hacia el frente.
- Tapizados (sofá, sillón, cama): "cojin" para asientos, respaldos y brazos, sobre una base de "panel" o "pata".

BLENDER O MESHY (campo "metodo")
- "blender": lo geométrico y lo que necesita medidas exactas: tableros, puertas, cajones, repisas, rejillas, perfiles,
  patas rectas, cubiertas, cubetas, vidrios.
- "meshy" (solo en el modo híbrido): lo orgánico o con terminaciones específicas que en Blender quedaría genérico:
  manillas o pomos con diseño, una llave o grifo con forma especial, patas torneadas o talladas, adornos, molduras
  ornamentales, cojines con forma compleja. Para esas piezas usa tipo "organica" (o "tirador"/"llave" con metodo meshy),
  "descripcion" en español (qué es, material y terminación, como se ve en la foto), "prompt_imagen" en inglés: un primer
  plano de ESA pieza sola, aislada sobre fondo blanco, de frente, completa, con su material y terminación, sin el resto del
  mueble; y "detalle": bajo (pieza chica y simple), medio, alto (pieza protagonista con mucho detalle).
  "forma" en una pieza de Meshy: la aproximación geométrica si Meshy fallara (barra, pomo, cilindro, cuello_cisne, cojin).
- Piezas idénticas repetidas (cuatro manillas iguales): la primera lleva el pedido a Meshy y las demás "igual_a" = id de la
  primera, para generarla una sola vez.
- En modo solo Blender, nada va con meshy: las piezas especiales se aproximan con su tipo (tirador, llave, cojin).

ANIMACIONES ("animar")
- Si se pidieron: puertas (con su bisagra), cajones y las repisas o rejillas que se pueden sacar. Lo demás, false.
- Si no se pidieron: todo false.

PIEZAS ESPECIALES CON CÓDIGO (tipo "codigo")
- Si una pieza tiene una forma que ningún tipo hace bien (moldura, escurridor, celosía, respaldo de listones curvos, patas en
  X, perilla tallada que no amerita Meshy), escribe en "codigo" el CUERPO de una función de Python que la construye dentro de
  su caja y devuelve el objeto (o una lista). Solo puedes usar `c`, operaciones, bucles, listas, range/len/min/max/abs/round:
  sin import, sin open, sin atributos que empiecen con «_».
  c.x0, c.x1, c.y0, c.y1, c.z0, c.z1 = los límites de la caja en METROS (y0 es el frente: el frente mira a -Y); c.ancho,
  c.fondo, c.alto; c.mat (su material), c.interior, c.cromo, c.negro, c.materiales[id]; c.math, c.Vector;
  c.caja(nombre, (x0,x1), (y0,y1), (z0,z1), mat=None, bisel=0) · c.varilla(nombre, p1, p2, radio, mat=None, lados=12) ·
  c.tubo(nombre, [puntos], radio, mat=None) · c.cilindro(nombre, (x0,x1), (y0,y1), (z0,z1), mat=None, eje="z") ·
  c.cubeta(nombre, (x0,x1), (y0,y1), (z0,z1), mat=None, radio=0.03) · c.unir(nombre, [objetos]) · c.restar(obj, cortador).
  Ejemplo (celosía de 5 listones): "ls = []
for i in range(5):
    x = c.x0 + c.ancho * (i + 0.5) / 5
    ls.append(c.caja('l', (x - 0.01, x + 0.01), (c.y0, c.y1), (c.z0, c.z1)))
return c.unir('celosia', ls)"
- En las demás piezas "codigo" va vacío. Prefiere los tipos normales: el código es para lo que de verdad no calza.
{recetas}
MATERIALES
- Pocos materiales (2 a 6), con el color real de la foto en hex (#rrggbb) y textura madera, granito o marmol cuando
  corresponda; ratan para la rejilla de ratán, mimbre o esterilla (se arma calada). Interiores claros si no se ven.
- Un panel de otro material en una puerta o cajón (ratán, tela, vidrio): un "panel" con "padre" = esa puerta o cajón, del
  tamaño de la abertura que deja su marco; se arma rebajado en el marco, a la vista.
- Pomos: de 2 a 3,5 cm de diámetro, dentro de su puerta, a unos 2 a 4 cm del borde del lado que abre.
- Telas (tipo "tela"): en "tejido", el que más se parezca a la foto o a la ficha: {tejidos}. El color es el de la tela;
  la trama, el relieve y el brillo los pone el constructor. En los demás materiales, "tejido" va vacío ("").

OTROS CAMPOS
- id: corto, en minúsculas, sin espacios, único (puerta_izq, cajon_1, manilla_1…). nombre: en español, para la persona.
- Campos que no aplican: "" (padre, requiere, igual_a, descripcion, prompt_imagen, codigo), 0 (espesor, cantidad),
  "ninguna" (bisagra), "" (forma) y detalle "medio".
- resumen: 1 o 2 frases de cómo es el mueble. supuestos: lo que tuviste que suponer (lo que no se ve en la foto).
- Mide sobre la imagen limpia: las proporciones de puertas, cajones y divisiones salen de ahí, como fracción del ancho y del
  alto reales. Prefiere menos piezas bien puestas que muchas mal puestas (máximo 60).
{ejemplos}
- ANTES DE RESPONDER revisa: cada cosa que la persona o la foto dicen que va arriba, abajo, a la izquierda o a la derecha
  está donde corresponde según z y x; ninguna pieza se sale del mueble; las puertas cubren el frente sin superponerse."""

MODOS = {
    "blender": "IA + Blender: todo el mueble con geometría exacta en Blender (sin Meshy).",
    "hibrido": "IA + Blender + Meshy: la estructura en Blender y las piezas orgánicas o con terminaciones especiales en Meshy.",
}


def _texto(resp):
    return analizar._texto_de_respuesta(resp)


def _llamar_plan(contenido, modelo):
    clave = config.exigir(config.OPENAI_API_KEY, "OPENAI_API_KEY")
    cuerpo = {"model": modelo, "input": [{"role": "user", "content": contenido}],
              "text": {"format": {"type": "json_schema", "name": "plan_mueble", "schema": ESQUEMA, "strict": True}}}
    resp = net.post_json(f"{config.OPENAI_BASE}/responses", cuerpo, {"Authorization": f"Bearer {clave}"}, timeout=600)
    datos = json.loads(_texto(resp))
    return datos, resp.get("usage", {})


# Lo que el generador de imágenes cambiaba en los muebles (27-11, el mueble TV de FurniMesh: los aros de bronce que
# abrazan el mueble salían como pletinas sueltas). Va en la vista limpia y en las de apoyo.
FIDELIDAD_MUEBLE = ("Furniture: metal frames and supports keep their exact path around the piece and their width.")


def _correccion(carpeta: Path):
    """La corrección que escribió la persona para la imagen limpia; también guía las vistas que salen de la foto."""
    f = carpeta / "correccion.txt"
    return f.read_text(encoding="utf-8").strip() if f.exists() else ""


# Las vistas que salen de la foto (desde arriba, de lado, en 3/4) se pedían sin decir qué producto es, y con la regla
# general de quitar los objetos de la escena: en 3 de 4 vueltas del mueble lavaplatos, la vista desde arriba salió sin
# la cubeta ni la llave (Iga, 27-11). Ahora llevan el producto (el mismo que la vista limpia) y esto:
MONTADO = ("Everything built into or mounted on the piece is part of the product and must stay exactly as in the "
           "reference: sink basins and drainers, the faucet or tap, cooktops, handles, hinges and trims. Remove only loose "
           "objects that merely rest on it (bottles, pots, dishes, plants, decor).")


def _sobre_la_cubierta(ficha, entrada=None):
    """Lo que la ficha dice que va montado sobre la cubierta (cubetas, escurridor, llave), en el idioma del generador de
    imágenes. "" si no hay nada. Con esto la vista desde arriba no borra el lavaplatos (Iga, 27-11)."""
    r = {x["id"]: str(x.get("valor") or "").strip().lower() for x in (ficha or {}).get("respuestas", [])}
    try:
        cubetas = int(float(r.get("cubetas") or 0))
    except ValueError:
        cubetas = 0
    llave = r.get("llave", "").startswith("s") or bool((entrada or {}).get("tiene_grifo"))
    escurridor = r.get("escurridor", "").startswith("s")
    partes = []
    if cubetas:
        partes.append(f"{cubetas} stainless steel sink basin{'s' if cubetas > 1 else ''} set into the countertop")
    if escurridor:
        partes.append("a ribbed drainer next to the basin")
    if llave:
        partes.append("the faucet (tap) mounted behind the basin" if cubetas else "the faucet (tap)")
    if not partes:
        return ""
    return ("On top of the countertop there must be, exactly as in the reference photo: " + ", ".join(partes)
            + ". Do not remove or cover them.")


def _objeto(carpeta: Path):
    """Qué producto es, como lo dijo la visión al limpiar la foto (la frase de la vista limpia). Se guarda en objeto.txt;
    en un trabajo de antes, sale del análisis guardado (sin volver a pagarlo)."""
    f = carpeta / "objeto.txt"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    if (carpeta / "analisis_mueble.json").exists() and (carpeta / "entrada.png").exists():
        try:
            frase = analizar.frase(analizar.elegir(vision.analizar_mueble(carpeta / "entrada.png", carpeta), auto=True))
            f.write_text(frase, encoding="utf-8")
            return frase
        except Exception:      # noqa: BLE001 — sin la frase, la vista sale igual (con la regla de lo montado)
            return ""
    return ""


def _extra_imagen(carpeta: Path, extra=""):
    return " ".join(x for x in (FIDELIDAD_MUEBLE, extra or _correccion(carpeta)) if x)


def limpiar_foto(foto: Path, carpeta: Path, medidas, tiene_grifo=False, alto_extra=0, log=print, extra=""):
    """Paso 0 y 1 de Aureo: qué producto es, su categoría, y la vista frontal limpia con la proporción real."""
    carpeta.mkdir(parents=True, exist_ok=True)
    entrada, _ = image_prep.preparar_entrada(foto, carpeta / "entrada.png")
    analisis = vision.analizar_mueble(entrada, carpeta)
    objeto = analizar.elegir(analisis, auto=True)
    categoria, _, confianza = vision.resolver_categoria(analisis)
    frase = analizar.frase(objeto)
    (carpeta / "objeto.txt").write_text(frase, encoding="utf-8")
    alto, ancho, largo = medidas["alto"], medidas["ancho"], medidas["fondo"]
    sin_alto = tiene_grifo and not alto_extra
    texto_med = prompts.texto_medidas("frontal", alto, ancho, largo, tiene_grifo=sin_alto)
    destino = carpeta / "frontal.png"
    if extra:
        (carpeta / "correccion.txt").write_text(extra, encoding="utf-8")
    log("La IA está dejando solo el mueble, de frente y con su proporción real…")
    # extra: la corrección que escribió la persona (va al final del prompt, con el recordatorio del herraje de Aureo)
    ruta, meta = image_prep.generar_vista(entrada, destino, "frontal", "blanco", _extra_imagen(carpeta, extra), None, None,
                                          frase, texto_med)
    if not sin_alto:
        rel = proporcion.objetivo("frontal", alto + (alto_extra or 0), ancho, largo)
        if rel:
            crudo = ruta.with_name("frontal_crudo.png")
            ruta.replace(crudo)
            ajuste = proporcion.corregir(crudo, rel, ruta)
            if not ajuste or not ajuste.get("aplicado"):
                crudo.replace(ruta)
    return {"entrada": entrada, "frontal": ruta, "categoria": categoria, "confianza": confianza,
            "objeto": frase, "costo_usd": float(meta.get("costo_usd") or config.costo_imagen())}


def evaluar_ficha(medidas, prompt="", foto=None, carpeta=None, tiene_grifo=False, alto_extra=0, log=print):
    """Paso 1: con la foto limpia (si hay), la IA reconoce el tipo de mueble y propone su ficha llena."""
    carpeta = Path(carpeta)
    info, imagenes = {}, []
    if foto:
        info = limpiar_foto(Path(foto), carpeta, medidas, tiene_grifo, alto_extra, log)
        imagenes = [info["entrada"], info["frontal"]]
    log("La IA está reconociendo el mueble y llenando su ficha…")
    ficha = fichas.evaluar(medidas, prompt, imagenes)
    if info.get("categoria") and ficha["tipo"] == "otro":
        ficha["tipo"] = fichas.tipo_de(info["categoria"])
        ficha = fichas.normalizar(ficha)
    return ficha, {"costo_imagen_usd": round(info.get("costo_usd", 0), 4), "categoria_vision": info.get("categoria", ""),
                   "foto": info.get("objeto", "")}


def rehacer_imagen(foto, carpeta, medidas, extra, tiene_grifo=False, alto_extra=0, log=print, reevaluar=False, prompt=""):
    """Otra vuelta de la imagen limpia con la corrección de la persona («falta el módulo central de la TV»). La vista
    desde arriba se borra para que salga de nuevo con la imagen corregida. Con reevaluar, la ficha se vuelve a llenar."""
    carpeta = Path(carpeta)
    for _, archivo, _ in (("cenital", "superior.png", ""),) + VISTAS_APOYO:
        (carpeta / archivo).unlink(missing_ok=True)
        (carpeta / (archivo + ".rechazada")).unlink(missing_ok=True)
    log("La IA está rehaciendo la imagen limpia con tu corrección…")
    info = limpiar_foto(Path(foto), carpeta, medidas, tiene_grifo, alto_extra, log, extra)
    ficha = None
    if reevaluar:
        log("La IA está volviendo a llenar la ficha con la imagen nueva…")
        ficha = fichas.evaluar(medidas, "\n".join(x for x in (prompt, extra) if x), [info["entrada"], info["frontal"]])
    return ficha, info["costo_usd"]


def vista_superior(carpeta: Path, medidas, log=print, encima=""):
    """La planta (lo que se hizo a mano con el lavaplatos): de aquí salen cubetas, llave y lo que va sobre la cubierta."""
    destino = carpeta / "superior.png"
    if destino.exists():
        return destino, 0.0
    entrada = carpeta / "entrada.png"
    if not entrada.exists():
        return None, 0.0
    log("La IA está sacando la vista desde arriba (la planta de la cubierta)…")
    texto_med = prompts.texto_medidas("cenital", medidas["alto"], medidas["ancho"], medidas["fondo"])
    ruta, meta = image_prep.generar_vista(entrada, destino, "cenital", "blanco",
                                          " ".join(x for x in (_extra_imagen(carpeta), MONTADO, encima) if x), None, None, "", texto_med)
    rel = proporcion.objetivo("cenital", medidas["alto"], medidas["ancho"], medidas["fondo"])
    if rel:
        crudo = ruta.with_name("superior_crudo.png")
        ruta.replace(crudo)
        ajuste = proporcion.corregir(crudo, rel, ruta)
        if not ajuste or not ajuste.get("aplicado"):
            crudo.replace(ruta)
    return ruta, float(meta.get("costo_usd") or config.costo_imagen())


# Vistas de apoyo para la IA que planifica (Iga, 27-11): con solo el frente no ve el fondo de las piezas, los costados, si
# la cubierta sobresale ni dónde van las patas. Salen de la foto original, como la vista desde arriba.
# (vista para el generador, archivo, cómo se nombra en el plan)
VISTAS_APOYO = (("lateral", "lateral.png", "de lado (mide aquí el fondo de las piezas, el vuelo de la cubierta y "
                 "dónde van las patas)"),
                ("tres-cuartos", "tres_cuartos.png", "en 3/4 (frente, un costado y la cubierta a la vez: cómo se unen)"))


def vistas_apoyo(carpeta: Path, medidas, log=print, encima=""):
    """La vista de lado y la de 3/4. Las que ya están se reutilizan; una que falla no detiene el plan (sigue con lo que
    haya). AUREO_VISTAS_APOYO=0 las apaga. -> ([(archivo, descripción)], costo)."""
    if config.var("AUREO_VISTAS_APOYO", "1") == "0":
        return [], 0.0
    entrada = carpeta / "entrada.png"
    if not entrada.exists():
        return [], 0.0
    hechas, costo = [], 0.0
    for vista, archivo, que in VISTAS_APOYO:
        destino = carpeta / archivo
        if (carpeta / (archivo + ".rechazada")).exists():
            continue
        if not destino.exists():
            log(f"La IA está sacando la vista {que.split(' (')[0]}…")
            try:
                texto_med = prompts.texto_medidas(vista, medidas["alto"], medidas["ancho"], medidas["fondo"])
                ruta, meta = image_prep.generar_vista(entrada, destino, vista, "blanco",
                                                      " ".join(x for x in (_extra_imagen(carpeta), MONTADO, encima) if x), None, None, "",
                                                      texto_med)
                costo += float(meta.get("costo_usd") or config.costo_imagen())
                rel = proporcion.objetivo(vista, medidas["alto"], medidas["ancho"], medidas["fondo"])
                if rel:                     # solo en las ortográficas (la de lado); la de 3/4 queda como salió
                    crudo = ruta.with_name(archivo.replace(".png", "_crudo.png"))
                    ruta.replace(crudo)
                    ajuste = proporcion.corregir(crudo, rel, ruta)
                    if not ajuste or not ajuste.get("aplicado"):
                        crudo.replace(ruta)
                    f = (ajuste or {}).get("factor_necesario") or 1.0
                    if max(f, 1 / f) > 2.0:
                        # pedimos el costado y dibujó otra vez el frente (el mueble TV de 200 × 47 salió así, 27-11):
                        # una vista falsa confunde más de lo que ayuda
                        raise ValueError("la IA dibujó otra vista (la silueta no tiene la proporción de un costado)")
            except Exception as e:          # noqa: BLE001 — una vista de apoyo no vale un plan fallido
                destino.unlink(missing_ok=True)
                if "otra vista" in str(e):      # pagada y mal dibujada: no se vuelve a pedir en cada vuelta
                    (carpeta / (archivo + ".rechazada")).write_text(str(e), encoding="utf-8")
                log(f"Aviso: no salió la vista {que.split(' (')[0]} ({str(e)[:120]}); el plan sigue sin ella.")
                continue
        hechas.append((destino, que))
    return hechas, costo


def _compacto(plan, maximo=9000):
    """Un plan resuelto como ejemplo, sin lo que no enseña nada (campos vacíos)."""
    piezas = [{k: v for k, v in p.items() if v not in ("", 0, False, None, "ninguna", "medio") or k in ("x", "y", "z")}
              for p in plan["piezas"]]
    t = json.dumps({"nombre": plan.get("nombre"), "medidas": plan["medidas"], "materiales": plan.get("materiales", []),
                    "ficha": fichas.como_texto(plan.get("ficha")), "piezas": piezas}, ensure_ascii=False, separators=(",", ":"))
    return t[:maximo]


def ejemplos_para(tipo, de_biblioteca=()):
    """Lo aprendido para este tipo de mueble: los planes de ejemplo del repositorio y los muebles guardados en la
    biblioteca (los más nuevos), y las piezas con código que ya funcionaron (recetas)."""
    planes = []
    f = EJEMPLOS / f"{tipo}.json"
    if f.exists():
        planes.append(json.loads(f.read_text(encoding="utf-8")))
    planes += [p for p in de_biblioteca if (p.get("ficha") or {}).get("tipo") == tipo][:2]
    recetas = []
    for p in de_biblioteca:
        for q in p.get("piezas", []):
            if q.get("tipo") == "codigo" and q.get("codigo") and not seguro.revisar(q["codigo"]):
                recetas.append(f"- {q.get('nombre')} ({q['ancho']} × {q['fondo']} × {q['alto']} cm):\n{q['codigo']}")
    return planes[:3], recetas[:6]


def planificar(medidas, modo="hibrido", animaciones=True, detalle="medio", prompt="", foto=None, carpeta=None,
               tiene_grifo=False, alto_extra=0, categoria="", log=print, ficha=None, de_biblioteca=()):
    """Paso 2: el plan pieza por pieza. Devuelve (plan normalizado, informe). foto: Path o None (solo la descripción).
    Si el paso 1 ya dejó la foto limpia en la carpeta, se reutiliza (no se paga dos veces)."""
    carpeta = Path(carpeta)
    contenido, costo, info = [], 0.0, {}
    if foto and not (carpeta / "frontal.png").exists():
        info = limpiar_foto(Path(foto), carpeta, medidas, tiene_grifo, alto_extra, log)
        costo += info["costo_usd"]
        categoria = categoria or info["categoria"]
    elif foto:
        info = {"entrada": carpeta / "entrada.png", "frontal": carpeta / "frontal.png"}
    tipo = (ficha or {}).get("tipo") or "otro"
    superior = None
    if foto and tipo in ("mueble_cocina", "escritorio"):
        superior, c = vista_superior(carpeta, medidas, log, _sobre_la_cubierta(ficha, {"tiene_grifo": tiene_grifo}))
        costo += c
    apoyo = []
    if foto:
        apoyo, c = vistas_apoyo(carpeta, medidas, log, _sobre_la_cubierta(ficha, {"tiene_grifo": tiene_grifo}))
        costo += c
    perfil = categorias.perfil(categoria or "otro")
    if foto:
        imagenes = ("- Imagen 1: la foto original del cliente (materiales, colores y detalles).\n"
                    "- Imagen 2: la vista frontal limpia, con la proporción real del mueble (mide aquí lo de frente).")
        n = 3
        if superior:
            imagenes += f"\n- Imagen {n}: la vista desde arriba (mide aquí cubetas, llave y lo que va sobre la cubierta)."
            n += 1
        for _, que in apoyo:
            imagenes += f"\n- Imagen {n}: la vista {que}."
            n += 1
        if apoyo:
            imagenes += ("\n  Las vistas de apoyo las dibujó una IA desde la foto: sirven para el fondo y los costados; "
                         "si contradicen la foto o la vista frontal en lo que se ve de frente, manda el frente.")
    else:
        imagenes = "- No hay foto: diseña el mueble según las indicaciones y la ficha, con proporciones creíbles."
    medicion, perfil_px = None, None
    if foto and (carpeta / "frontal.png").exists() and not (tiene_grifo and not alto_extra):
        try:
            perfil_px = color_foto.perfil_vertical(carpeta / "frontal.png", medidas["alto"] + (alto_extra or 0))
        except Exception as e:      # noqa: BLE001 — sin perfil se planifica como antes
            log(f"Aviso: no se pudo medir el perfil de la imagen ({str(e)[:120]}).")
    if foto and tipo in TIPOS_MEDIDOS and (carpeta / "frontal.png").exists():
        pista = "\n".join(x for x in (color_foto.texto_perfil(perfil_px), fichas.como_texto(ficha) if ficha else "",
                                      f"Indicaciones: {prompt}" if prompt else "") if x)
        tres = next((r for r, q in apoyo if r.name == "tres_cuartos.png"), None)
        medicion = medir_frente(carpeta / "frontal.png", medidas, log, pista[:3500], tres)
        avisos_perfil = encajar_en_perfil(medicion, perfil_px)
    planes, recetas = ejemplos_para(tipo, de_biblioteca)
    texto_ej = ("EJEMPLOS RESUELTOS de este tipo de mueble (planes que quedaron bien; imita su estructura, su nivel de "
                "detalle y sus convenciones, NO sus medidas ni sus colores):\n" + "\n".join(_compacto(p) for p in planes)) if planes else ""
    texto_rec = ("Piezas con código que ya funcionaron en otros muebles (puedes reusarlas adaptando medidas):\n"
                 + "\n".join(recetas)) if recetas else ""
    texto = INSTRUCCION.format(
        ancho=medidas["ancho"], fondo=medidas["fondo"], alto=medidas["alto"],
        extra_alto=(f" Además, sobre la cubierta hay una llave o grifo de unos {alto_extra} cm." if alto_extra else
                    " La foto muestra una llave o grifo encima: el alto es SIN la llave." if tiene_grifo else ""),
        categoria=perfil["categoria"], colocacion="al piso" if perfil["colocacion"] == "piso" else f"en la {perfil['colocacion']}",
        nota=perfil.get("nota") or "—", modo_texto=MODOS.get(modo, MODOS["hibrido"]),
        animaciones="sí, puertas, cajones y repisas que se sacan" if animaciones else "no",
        detalle=detalle, prompt=prompt or "(ninguna)", imagenes=imagenes, lista=", ".join(categorias.lista()),
        ficha=(fichas.como_texto(ficha) or "(sin ficha)") + ("\n\n" + texto_medicion(medicion) if medicion else "")
              + ("\n\n" + color_foto.texto_perfil(perfil_px) if perfil_px else ""),
        ejemplos=texto_ej, recetas=texto_rec,
        tejidos="; ".join(f'"{i}" ({t.get("parecido") or t["nombre"]})' for i, t in telas.catalogo().items()) or "(ninguno)")
    contenido.append({"type": "input_text", "text": texto})
    if foto:
        contenido.append({"type": "input_image", "image_url": analizar._data_uri(info["entrada"])})
        contenido.append({"type": "input_image", "image_url": analizar._data_uri(info["frontal"])})
        if superior:
            contenido.append({"type": "input_image", "image_url": analizar._data_uri(superior)})
        for ruta, _ in apoyo:
            contenido.append({"type": "input_image", "image_url": analizar._data_uri(ruta)})
    log("La IA está planificando las piezas del mueble…")
    modelo = config.var("AUREO_MODELO_PLAN", "gpt-5.4")
    try:
        plan, uso = _llamar_plan(contenido, modelo)
    except net.HttpError as e:
        if e.codigo not in (400, 403, 404):
            raise
        modelo = config.OPENAI_VISION_MODEL
        plan, uso = _llamar_plan(contenido, modelo)
    plan = normalizar(plan, medidas, modo)
    plan["modo"], plan["animaciones"], plan["detalle"] = modo, bool(animaciones), detalle
    plan["ficha"] = ficha or None
    plan["medicion"] = medicion
    plan["perfil"] = perfil_px
    if medicion and perfil_px:
        plan.setdefault("supuestos", []).extend(avisos_perfil)
    plan.setdefault("supuestos", []).extend(frentes.patas_medidas(plan, medicion))
    plan.setdefault("supuestos", []).extend(aplicar_medicion(plan, medicion))
    plan.setdefault("supuestos", []).extend(resolver_choques(plan, medicion))
    plan.setdefault("supuestos", []).extend(ordenar_repisas(plan["piezas"], ficha, medido=bool(medicion)))
    plan.setdefault("supuestos", []).extend(frentes.ajustar(plan, medicion))
    if foto and (carpeta / "frontal.png").exists() and not (tiene_grifo and not alto_extra):
        # el color de cada material que se ve de frente, tomado de la imagen limpia (la IA escribe hex aproximados)
        plan["supuestos"].extend(color_foto.muestrear(plan, carpeta / "frontal.png", medidas["alto"] + (alto_extra or 0)))
    # la categoría la decide el plan (la visión fue la pista); lo que no está en la tabla de Aureo queda «otro»
    cat = str(plan.get("categoria") or "").strip().lower()
    plan["categoria"] = cat if cat in categorias.CATEGORIAS else perfil["categoria"]
    if plan.get("colocacion") not in ("piso", "pared", "superficie"):
        plan["colocacion"] = categorias.perfil(plan["categoria"])["colocacion"]
    return plan, {"modelo": modelo, "uso": uso, "costo_imagen_usd": round(costo, 4), "foto": info.get("objeto", ""),
                  "ejemplos": len(planes), "recetas": len(recetas)}


def _num(v, defecto=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return defecto


def normalizar(plan, medidas=None, modo=None):
    """Lo que llega de la IA o de la pantalla, dentro de reglas: ids únicos, cajas dentro del mueble (con lo que puede
    sobresalir), referencias que existen, nada de Meshy en el modo solo Blender. No inventa piezas."""
    m = medidas or plan.get("medidas") or {}
    A, F, H = (max(1.0, _num(m.get(k), 50)) for k in ("ancho", "fondo", "alto"))
    plan["medidas"] = {"ancho": round(A, 1), "fondo": round(F, 1), "alto": round(H, 1)}
    modo = modo or plan.get("modo") or "hibrido"
    mats, vistos = [], set()
    for mt in plan.get("materiales") or []:
        i = str(mt.get("id") or "").strip()[:30] or f"mat{len(mats) + 1}"
        if i in vistos:
            continue
        vistos.add(i)
        color = str(mt.get("color") or "#cccccc")
        if not (len(color) == 7 and color.startswith("#")):
            color = "#cccccc"
        tipo = mt.get("tipo") if mt.get("tipo") in TIPOS_MAT else "melamina"
        # el tejido solo en las telas; una tela sin tejido conocido (o de un plan de antes de la decisión 042) va con el de
        # por defecto
        tejido = ((mt.get("tejido") if mt.get("tejido") in TEJIDOS[1:] else telas.POR_DEFECTO) if tipo == "tela" else "")
        mats.append({"id": i, "nombre": str(mt.get("nombre") or i)[:40], "tipo": tipo,
                     "color": color, "textura": mt.get("textura") if mt.get("textura") in TEXTURAS else "ninguna", "tejido": tejido})
    plan["materiales"] = mats
    ids_mat = {x["id"] for x in mats}
    piezas, ids = [], set()
    for p in (plan.get("piezas") or [])[:80]:
        i = "".join(c for c in str(p.get("id") or "").lower() if c.isalnum() or c == "_")[:40] or f"pieza_{len(piezas) + 1}"
        while i in ids:
            i += "_b"
        ids.add(i)
        q = {k: p.get(k) for k in ESQUEMA["properties"]["piezas"]["items"]["required"]}
        q["id"] = i
        q["nombre"] = str(p.get("nombre") or i)[:60]
        q["tipo"] = p.get("tipo") if p.get("tipo") in TIPOS else "panel"
        q["metodo"] = "meshy" if p.get("metodo") == "meshy" and modo != "blender" else "blender"
        for k, maximo in (("ancho", A + 20), ("fondo", F + 20), ("alto", H + 80)):
            q[k] = round(min(max(_num(p.get(k), 1), 0.2), maximo), 2)
        q["x"] = round(min(max(_num(p.get("x")), -10), A + 10 - q["ancho"]), 2)
        q["y"] = round(min(max(_num(p.get("y")), -10), F + 5 - q["fondo"]), 2)
        q["z"] = round(min(max(_num(p.get("z")), 0), H + 80 - q["alto"]), 2)
        q["material"] = p.get("material") if p.get("material") in ids_mat else (mats[0]["id"] if mats else "")
        q["animar"] = bool(p.get("animar")) and q["tipo"] in ("puerta", "cajon", "repisa", "rejilla")
        q["bisagra"] = p.get("bisagra") if p.get("bisagra") in ("ninguna", "izquierda", "derecha", "arriba", "abajo") else "ninguna"
        if q["tipo"] == "puerta" and q["animar"] and q["bisagra"] == "ninguna":
            q["bisagra"] = "izquierda"
        q["espesor"] = round(min(max(_num(p.get("espesor")), 0), 10), 2)
        q["forma"] = p.get("forma") if p.get("forma") in FORMAS else ""
        q["detalle"] = p.get("detalle") if p.get("detalle") in MESHY_POLY else "medio"
        for k in ("padre", "requiere", "igual_a", "descripcion", "prompt_imagen"):
            q[k] = str(p.get(k) or "")[:600]
        q["cantidad"] = int(min(max(_num(p.get("cantidad")), 0), 12))
        q["codigo"] = str(p.get("codigo") or "")[:seguro.MAX_LARGO]
        if q["codigo"]:
            motivo = seguro.revisar(q["codigo"])
            if motivo:       # un código que no pasa la revisión no se guarda: la pieza queda como caja
                plan.setdefault("supuestos", []).append(f"El código de «{q['nombre']}» no pasó la revisión ({motivo}); quedó como caja.")
                q["codigo"] = ""
        if q["tipo"] == "codigo" and not q["codigo"]:
            q["tipo"] = "panel"
        if p.get("asset"):
            q["asset"] = str(p["asset"])[:40]
        if p.get("rehacer") and q["metodo"] == "meshy" and not q.get("asset"):
            q["rehacer"] = True      # la persona pidió otra versión de Meshy aunque ya esté modelada en el trabajo
        piezas.append(q)
    for q in piezas:
        for k in ("padre", "requiere", "igual_a"):
            if q[k] and (q[k] not in ids or q[k] == q["id"]):
                q[k] = ""
        if q["igual_a"] and next(x for x in piezas if x["id"] == q["igual_a"])["metodo"] != "meshy":
            q["igual_a"] = ""
        if q["metodo"] == "meshy" and not q["prompt_imagen"]:
            q["prompt_imagen"] = f"Close-up product photo of a single {q['nombre']}, isolated on a white background"
    # lo que se saca de detrás de una puerta la necesita abierta, aunque la IA no lo haya dicho
    puertas = [x for x in piezas if x["tipo"] == "puerta"]
    for q in piezas:
        if q["tipo"] in ("cajon", "repisa", "rejilla") and q["animar"] and not q["requiere"]:
            cx, cz = q["x"] + q["ancho"] / 2, q["z"] + q["alto"] / 2
            delante = [d for d in puertas if d["x"] <= cx <= d["x"] + d["ancho"] and d["z"] <= cz <= d["z"] + d["alto"] and d["y"] <= q["y"]]
            if delante:
                q["requiere"] = delante[0]["id"]
    # los balcones de una puerta de refrigerador van dentro de la puerta (cantidad): una pieza «balcón» suelta se descarta
    if any(x["tipo"] == "puerta" and x["forma"] == "refrigerador" and x["cantidad"] for x in piezas):
        sueltos = [x for x in piezas if x["tipo"] != "puerta" and "balc" in (x["id"] + " " + x["nombre"]).lower()]
        for x in sueltos:
            plan.setdefault("supuestos", []).append(f"«{x['nombre']}» se quitó: los balcones ya van en la puerta.")
        piezas = [x for x in piezas if x not in sueltos]
    for cambio in bisagra_por_manilla(piezas):
        plan.setdefault("supuestos", []).append(cambio)
    # la llave sobre la cubierta, detrás de la cubeta, mirando al frente (también al guardar un plan corregido)
    plan.setdefault("supuestos", []).extend(lavaplatos.acomodar_llaves(piezas))
    plan["piezas"] = piezas
    if plan.get("medicion") or any(x["tipo"] == "cajon" for x in piezas):     # también al guardar un plan corregido
        plan.setdefault("supuestos", []).extend(resolver_choques(plan, plan.get("medicion")))
    # cubierta, paneles rebajados, manillas y ratán (sin la medición: un plan corregido no vuelve a lo medido)
    plan.setdefault("supuestos", []).extend(frentes.ajustar(plan))
    plan["supuestos"] = [str(s)[:300] for s in (plan.get("supuestos") or [])][:16]
    plan["nombre"] = str(plan.get("nombre") or "Mueble")[:80]
    plan["resumen"] = str(plan.get("resumen") or "")[:600]
    return plan


def bisagra_por_manilla(piezas):
    """La bisagra va en el lado contrario a la manilla: una puerta con la manilla en su borde izquierdo abre con la bisagra
    a la derecha. Si el plan (o la ficha) dijo otra cosa, manda la manilla, que es lo que se ve en la foto. Devuelve los
    cambios hechos, para avisar."""
    cambios = []
    for d in [x for x in piezas if x.get("tipo") == "puerta" and x.get("bisagra") in ("izquierda", "derecha")]:
        manillas = [x for x in piezas if x.get("padre") == d["id"] and x.get("tipo") in ("tirador", "organica", "codigo")]
        if not manillas or d["ancho"] <= 0:
            continue
        cx = sum(m["x"] + m["ancho"] / 2 for m in manillas) / len(manillas)
        rel = (cx - d["x"]) / d["ancho"]
        lado = "derecha" if rel < 0.4 else "izquierda" if rel > 0.6 else None
        if lado and lado != d["bisagra"]:
            cambios.append(f"{d.get('nombre') or d['id']}: la bisagra pasó a la {lado} (la manilla está al otro lado)")
            d["bisagra"] = lado
    return cambios


def _respuesta(ficha, qid, confirmada=False):
    """El valor de una pregunta de la ficha. confirmada: solo si la persona lo dejó (lo que la IA supuso no cuenta)."""
    r = next((r for r in (ficha or {}).get("respuestas", []) if r.get("id") == qid), None)
    if not r or (confirmada and not r.get("seguro")):
        return ""
    return str(r.get("valor") or "").strip()


def ordenar_repisas(piezas, ficha, medido=False):
    """Las alturas de las repisas no se le dejan al ojo de la IA: si la ficha da las alturas, se usan tal cual; si dice
    que van a la misma distancia, se reparten parejas en cada columna (entre la de más abajo y la de más arriba).
    Una columna = las repisas o rejillas que se superponen en el ancho. Devuelve qué se hizo, para avisar."""
    import re
    estantes = [x for x in piezas if x["tipo"] in ("repisa", "rejilla")]
    columnas = []
    for x in sorted(estantes, key=lambda q: q["x"]):
        for col in columnas:
            c = col[0]
            traslape = min(x["x"] + x["ancho"], c["x"] + c["ancho"]) - max(x["x"], c["x"])
            if traslape > 0.5 * min(x["ancho"], c["ancho"]):
                col.append(x)
                break
        else:
            columnas.append([x])
    avisos = []
    alturas = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", _respuesta(ficha, "alturas_repisas", True))]
    # con el frente medido, «a la misma distancia» no pisa la medición (la imagen manda); las alturas escritas sí
    iguales = not medido and _respuesta(ficha, "repisas_iguales", True).lower().startswith(("s", "y"))
    for col in columnas:
        col.sort(key=lambda q: q["z"])
        if alturas and len(alturas) == len(col):
            for q, z in zip(col, sorted(alturas)):
                q["z"] = round(z, 2)
            avisos.append(f"Repisas de la columna en x = {col[0]['x']:g} cm: a las alturas de la ficha.")
        elif iguales and len(col) >= 3:
            z0, z1 = col[0]["z"], col[-1]["z"]
            paso = (z1 - z0) / (len(col) - 1)
            for i, q in enumerate(col):
                q["z"] = round(z0 + paso * i, 2)
            avisos.append(f"Repisas de la columna en x = {col[0]['x']:g} cm: repartidas cada {paso:.1f} cm.")
    return avisos


# ---------------- medir el frente (antes de planificar) ----------------
# La IA que planifica se equivoca al pasar «de arriba hacia abajo» (como se ve la imagen) a z que crece hacia arriba, y
# al contar nichos por nivel. Por eso, para los muebles de paneles, primero se MIDE el frente en la imagen limpia nivel
# por nivel, con una pregunta corta y concreta, y el código convierte eso a centímetros y corrige el plan.
TIPOS_MEDIDOS = ("librero", "closet", "comoda", "otro", "escritorio")
# Desde el 26-11-2026 (prueba de catálogo 3D, el arrimo Octavio de FORM) también se pregunta si el cuerpo va por COLUMNAS
# de alto completo (puerta | nicho | puerta): por pisos de lado a lado no se puede describir y salía «puertas arriba,
# nichos abajo». Y las patas van aparte del cuerpo: si son patas a la vista o un zócalo, su alto y si suben como postes.
CONTENIDOS = ["abierto", "puertas", "cajones", "fijo", "zocalo", "patas", "otro"]
_NIVEL = {"type": "object", "additionalProperties": False, "required": ["alto", "contenido", "divisiones", "cantidad", "manillas"],
          "properties": {"alto": {"type": "number"}, "contenido": {"type": "string", "enum": CONTENIDOS},
                         "divisiones": {"type": "array", "items": {"type": "number"}}, "cantidad": {"type": "integer"},
                         "manillas": {"type": "array", "items": {"type": "integer"}}}}
_PISO = {"type": "object", "additionalProperties": False, "required": ["alto", "contenido", "cantidad"],
         "properties": {"alto": {"type": "number"}, "contenido": {"type": "string", "enum": ["abierto", "puertas", "cajones", "fijo"]},
                        "cantidad": {"type": "integer"}}}
_COLUMNA = {"type": "object", "additionalProperties": False, "required": ["ancho", "pisos"],
            "properties": {"ancho": {"type": "number"}, "pisos": {"type": "array", "items": _PISO}}}
ESQUEMA_FRENTE = {
    "type": "object", "additionalProperties": False, "required": ["patas", "organizacion", "niveles", "columnas", "lateral"],
    "properties": {
        "patas": {"type": "object", "additionalProperties": False, "required": ["tipo", "alto", "postes", "soportes", "ancho_soporte"],
                  "properties": {"tipo": {"type": "string", "enum": ["patas", "zocalo", "soportes", "ninguno"]},
                                 "alto": {"type": "number"}, "postes": {"type": "boolean"},
                                 "soportes": {"type": "array", "items": {"type": "number"}},
                                 "ancho_soporte": {"type": "number"}}},
        "organizacion": {"type": "string", "enum": ["niveles", "columnas"]},
        "niveles": {"type": "array", "items": _NIVEL},
        "columnas": {"type": "array", "items": _COLUMNA},
        "lateral": {"type": "number"},
    },
}
INSTRUCCION_FRENTE = """Esta es la vista frontal limpia de un mueble ({ancho} cm de ancho x {alto} cm de alto), con su proporción real.
Mide su FRENTE. Primero lo de ABAJO del cuerpo, en "patas":
- "tipo": patas (patas a la vista: entre ellas se ve el fondo), zocalo (una franja cerrada abajo), soportes (lo sostienen
  marcos, patines o pies que NO están en las esquinas, sino hacia adentro: por ejemplo dos marcos metálicos que cruzan
  el frente cerca de cada extremo; los tableros quedan en el aire con los cantos a la vista y SIN costados hasta el
  piso) o ninguno (el cuerpo llega al piso).
- "alto": desde el piso hasta la parte de ABAJO del cuerpo, como fracción del alto TOTAL (0 si es ninguno). Míde con
  cuidado en la imagen: unas patas largas y delgadas suelen ser un cuarto o un tercio del alto.
- "postes": true si las patas siguen hacia arriba como postes en las esquinas del cuerpo, al ras del frente, hasta la
  cubierta (un mueble de marco: los costados del frente son esos postes); false si el cuerpo se apoya sobre las patas,
  y siempre false con soportes.
- "soportes": con soportes, el centro de cada uno como fracción del ancho desde el borde izquierdo (0) al derecho (1),
  por ejemplo [0.24, 0.76]; [] en los demás casos. Con soportes, "alto" es desde el piso hasta el tablero más bajo.
- "ancho_soporte": con soportes, el ancho de cada uno visto de frente, como fracción del ancho total (una pletina de
  5 cm en un mueble de 200 cm es 0.025); 0 en los demás casos.
Después, cómo se ORGANIZA el cuerpo ("organizacion"):
- "niveles": el cuerpo se divide en franjas horizontales de lado a lado (cajones arriba y puertas abajo; repisas que
  cruzan todo el ancho).
- "columnas": el cuerpo se divide en columnas de ALTO COMPLETO, cada una con lo suyo, separadas por divisiones verticales
  que van del piso al techo del cuerpo (puerta | nicho abierto con repisas | puerta). Si una puerta ocupa todo el alto
  del cuerpo y a su lado hay un nicho con repisas, es "columnas".
Con "niveles", en "niveles" van las franjas del CUERPO (sin las patas ni el zócalo), de ARRIBA hacia ABAJO como se ve la
imagen (el primer nivel es el de más arriba), y "columnas" va vacío. Un nivel es una franja de lado a lado entre dos
tableros horizontales (repisas, techo, piso) o un bloque de puertas o de cajones. Para cada nivel:
- "alto": su alto como fracción del alto TOTAL del mueble.
- "contenido": abierto (nichos o repisa abierta), puertas, cajones, fijo (la cubierta o un frente o panel ciego).
- "divisiones": las divisiones VERTICALES que hay DENTRO de ese nivel, como fracción del ancho total desde el borde
  izquierdo (0) al derecho (1), sin contar los costados exteriores. Un nivel con 3 nichos tiene 2 divisiones; uno con 2
  nichos, 1; uno sin divisiones, []. Cuenta los nichos de CADA nivel por separado, mirando con cuidado: muchos muebles
  alternan (2, 3, 2, 3) y cada nivel tiene sus propias divisiones en otras posiciones.
- "cantidad": puertas o cajones de ese nivel (0 si es abierto). Cuenta los FRENTES por sus juntas (las líneas
  verticales que separan un frente de otro), NUNCA por las manillas: un cajón largo puede tener 2 manillas. Con puertas
  o cajones, "divisiones" son esas juntas; una junta puede quedar escondida detrás de un soporte o aro que cruza el
  frente.
- "manillas": con puertas o cajones, cuántas manillas tiene cada frente, de izquierda a derecha (por ejemplo [1, 2, 1]:
  el del centro es un cajón largo con dos); [] si es abierto o fijo.
Con "columnas", en "columnas" van de IZQUIERDA a DERECHA y "niveles" va vacío. Para cada columna:
- "ancho": fracción del ancho total (todas suman 1, incluidos los costados).
- "pisos": lo que tiene esa columna de ARRIBA hacia ABAJO, separado por sus tableros horizontales: cada piso con "alto"
  (fracción del alto de la columna; los pisos de una columna suman 1), "contenido" (abierto, puertas, cajones o fijo) y
  "cantidad" (puertas o cajones lado a lado en ese piso; 0 si es abierto). Una puerta de alto completo es un solo piso de
  puertas; un nicho con una repisa al medio son dos pisos abiertos; un nicho arriba y dos cajones abajo, uno sobre otro,
  son tres pisos (abierto, cajones 1, cajones 1). Las puertas lisas sin manilla (push) también son puertas: un panel de
  madera de alto completo al lado de un nicho abierto suele ser una puerta.
"lateral": el grosor de los costados como fracción del ancho total.
Si viene una segunda imagen (el mueble en 3/4, dibujado por una IA desde la foto), úsala solo para ver los costados y
qué sostiene el cuerpo (si hay costados hasta el piso, postes o soportes hacia adentro); las medidas salen de la frontal.
Revisa al final: las patas y el cuerpo suman el alto total; y lo que se ve (cuántos nichos, puertas y repisas) es lo que
anotaste."""


def _cubierto(niveles, z0, z1, solido=True):
    """Qué parte de la franja z0..z1 cubren los niveles sólidos (o los abiertos)."""
    if z1 - z0 <= 0:
        return 1.0
    tot = 0.0
    for n in niveles:
        if (n["contenido"] not in ("abierto", "patas", "zocalo")) == solido:
            tot += max(0.0, min(z1, n["z1"]) - max(z0, n["z0"]))
    return tot / (z1 - z0)


def encajar_en_perfil(m, perfil, tolerancia=3.0):
    """El perfil medido por píxeles manda sobre las alturas que la IA midió a ojo (el mueble TV de FurniMesh: la IA puso
    los cajones entre 37,7 y 50 cm y en la imagen van de 24,9 a 47,9). Si los niveles calzan con las franjas, solo se
    corren sus bordes al borde más cercano (hasta 3 cm). Si no calzan, se rearman desde las franjas: la franja llena de
    más arriba lleva lo que la IA vio arriba (cajones o puertas, cuántos y sus divisiones), las demás llenas son tableros
    fijos, las abiertas son abiertas, la abierta de abajo son las patas y la angosta de arriba (aros, soportes que
    asoman) no es parte del cuerpo. De la IA queda el contenido; de los píxeles, las alturas. -> avisos."""
    if not m or not perfil or m.get("organizacion") == "columnas" or not m.get("niveles"):
        return []
    avisos = []
    llenas = [p for p in perfil if p["tipo"] == "lleno"]
    if not llenas:
        return []
    zb = min(p["z0"] for p in llenas) if perfil[-1]["tipo"] != "lleno" else 0.0
    techo = max(p["z1"] for p in llenas)
    cuerpo = [n for n in m["niveles"] if n["contenido"] not in ("patas", "zocalo") and n["z1"] - n["z0"] > 0.3]
    interiores = [p for p in perfil if p["z0"] >= zb - 0.05 and p["z1"] <= techo + 0.05]
    calza = (all(_cubierto(cuerpo, p["z0"], p["z1"]) >= 0.7 for p in interiores if p["tipo"] == "lleno")
             and all(_cubierto(cuerpo, p["z0"], p["z1"]) <= 0.3 for p in interiores if p["tipo"] == "abierto"))
    if calza:
        bordes = sorted({p["z0"] for p in perfil} | {p["z1"] for p in perfil})
        movidos = 0
        for n in m["niveles"]:
            for k in ("z0", "z1"):
                b = min(bordes, key=lambda x: abs(x - n[k]))
                if 0.05 < abs(b - n[k]) <= tolerancia:
                    n[k] = b
                    movidos += 1
        if movidos:
            avisos.append(f"{movidos} borde(s) de nivel se corrieron al perfil medido por píxeles.")
    else:
        arriba = next((n for n in cuerpo if n["contenido"] in ("cajones", "puertas")), cuerpo[0] if cuerpo else None)
        abierto_ia = next((n for n in cuerpo if n["contenido"] == "abierto" and n.get("divisiones_x")), None)
        nuevos, primera = [], True
        for p in interiores:                                   # de arriba hacia abajo
            if p["tipo"] == "lleno" and primera and arriba:
                nuevos.append({"contenido": arriba["contenido"], "cantidad": arriba.get("cantidad", 0),
                               "divisiones_x": list(arriba.get("divisiones_x") or []), "nichos": arriba.get("nichos", 0),
                               "manillas": list(arriba.get("manillas") or [])})
                primera = False
            elif p["tipo"] == "lleno":
                nuevos.append({"contenido": "fijo", "cantidad": 0, "divisiones_x": [], "nichos": 0})
            else:
                d = list((abierto_ia or {}).get("divisiones_x") or [])
                nuevos.append({"contenido": "abierto", "cantidad": 0, "divisiones_x": d, "nichos": len(d) + 1})
            nuevos[-1].update({"z0": p["z0"], "z1": p["z1"]})
        if zb > 0:
            nuevos.append({"contenido": "patas", "cantidad": 0, "divisiones_x": [], "nichos": 0, "z0": 0.0, "z1": zb})
        for i, n in enumerate(nuevos):
            n["nivel"] = i + 1
        antes = ", ".join(f"{n['contenido']} {n['z0']:g}-{n['z1']:g}" for n in m["niveles"])
        m["niveles"] = nuevos
        avisos.append(f"Las alturas que la IA midió a ojo no calzaban con la imagen ({antes}): los niveles se rearmaron "
                      f"desde el perfil medido por píxeles.")
    pt = m.get("patas") or {}
    if pt.get("tipo") in ("patas", "soportes") and zb and abs(zb - (pt.get("alto_cm") or 0)) > 0.5:
        avisos.append(f"Patas: {zb:g} cm hasta lo más bajo del cuerpo (medido por píxeles; la IA había medido "
                      f"{pt.get('alto_cm') or 0:g}).")
        pt["alto_cm"] = zb
    if techo < max(p["z1"] for p in perfil) - 0.5:
        m["sobresale_cm"] = round(max(p["z1"] for p in perfil) - techo, 1)
    return avisos


def medir_frente(frontal: Path, medidas, log=print, pista="", apoyo=None):
    """Los niveles del frente medidos en la imagen limpia, ya convertidos a cm con z desde el piso. None si falla.
    pista: lo que ya se sabe del mueble (la ficha confirmada, lo que escribió la persona), para entender lo que se ve."""
    log("La IA está midiendo el frente nivel por nivel (alturas y divisiones)…")
    clave = config.exigir(config.OPENAI_API_KEY, "OPENAI_API_KEY")
    cuerpo = {"model": config.var("AUREO_MODELO_PLAN", "gpt-5.4"),
              "input": [{"role": "user", "content": [
                  {"type": "input_text", "text": INSTRUCCION_FRENTE.format(ancho=medidas["ancho"], alto=medidas["alto"])
                   + (f"\n\nLo que ya se sabe de este mueble (úsalo para entender lo que ves; las medidas salen de la "
                      f"imagen):\n{pista}" if pista else "")},
                  {"type": "input_image", "image_url": analizar._data_uri(frontal)}]
                  + ([{"type": "input_image", "image_url": analizar._data_uri(apoyo)}] if apoyo else [])}],
              "text": {"format": {"type": "json_schema", "name": "frente", "schema": ESQUEMA_FRENTE, "strict": True}}}
    try:
        resp = net.post_json(f"{config.OPENAI_BASE}/responses", cuerpo, {"Authorization": f"Bearer {clave}"}, timeout=300)
        d = json.loads(analizar._texto_de_respuesta(resp))
    except Exception as e:
        log(f"No se pudo medir el frente ({e}); se planifica sin la medición.")
        return None
    return convertir_frente(d, medidas)


def _manillas(n):
    """Las manillas por frente que midió la IA, solo si calzan con la cantidad de frentes."""
    lista = [int(min(max(_num(x), 0), 4)) for x in (n.get("manillas") or [])]
    return lista if n.get("contenido") in ("cajones", "puertas") and len(lista) == int(n.get("cantidad") or 0) else []


def convertir_frente(d, medidas):
    """La respuesta de la medición (fracciones) en cm con z desde el piso. None si no sirve."""
    A, H = medidas["ancho"], medidas["alto"]
    crudos = [n for n in d.get("niveles") or [] if _num(n.get("alto")) > 0]
    pt = d.get("patas") or {}
    tipo_p = pt.get("tipo") if pt.get("tipo") in ("patas", "zocalo", "soportes") else "ninguno"
    soportes = sorted(round(A * min(max(_num(x), 0.0), 1.0), 1) for x in pt.get("soportes") or [] if 0 < _num(x) < 1)[:6]
    if tipo_p == "soportes" and not soportes:
        tipo_p = "patas"
    frac_p = min(max(_num(pt.get("alto")), 0.0), 0.6) if tipo_p != "ninguno" else 0.0
    zocalos = [n for n in crudos if n.get("contenido") in ("zocalo", "patas")]
    cuerpo = [n for n in crudos if n not in zocalos]
    if tipo_p == "ninguno" and zocalos:       # la medición vieja: el zócalo como último nivel
        tipo_p = "zocalo"
        frac_p = sum(_num(n["alto"]) for n in zocalos) / max(1e-6, sum(_num(n["alto"]) for n in crudos))
    zb = round(H * frac_p, 1) if frac_p * H >= 1 else 0.0
    if not zb and tipo_p != "soportes":
        tipo_p = "ninguno"
    patas = {"tipo": tipo_p, "alto_cm": zb, "postes": bool(pt.get("postes")) and tipo_p == "patas",
             "soportes_x": soportes if tipo_p == "soportes" else [],
             "soportes_ancho": round(min(max(_num(pt.get("ancho_soporte")), 0.0), 0.1) * A, 1) if tipo_p == "soportes" else 0.0}
    lateral = round(_num(d.get("lateral")) * A, 1)
    cols = [c for c in d.get("columnas") or [] if _num(c.get("ancho")) > 0]
    if d.get("organizacion") == "columnas" and len(cols) >= 2:
        total = sum(_num(c["ancho"]) for c in cols)
        x, salida = 0.0, []
        for i, c in enumerate(cols):
            w = A * _num(c["ancho"]) / total
            pisos = [p for p in c.get("pisos") or [] if _num(p.get("alto")) > 0][:8]
            if not pisos:
                pisos = [{"alto": 1, "contenido": "fijo", "cantidad": 0}]
            suma = sum(_num(p["alto"]) for p in pisos)
            f, niveles = 1.0, []
            for p in pisos:                                  # de arriba hacia abajo; f = fracción del cuerpo desde abajo
                alto = _num(p["alto"]) / suma
                contenido = p.get("contenido") if p.get("contenido") in ("abierto", "puertas", "cajones", "fijo") else "fijo"
                niveles.append({"f0": round(max(0.0, f - alto), 4), "f1": round(f, 4), "contenido": contenido,
                                "cantidad": int(min(max(_num(p.get("cantidad")), 0), 8)) if contenido != "abierto" else 0,
                                "z0": round(zb + (H - zb) * max(0.0, f - alto), 1), "z1": round(zb + (H - zb) * f, 1)})
                f -= alto
            niveles[-1]["f0"], niveles[-1]["z0"] = 0.0, zb
            salida.append({"columna": i + 1, "x0": round(x, 1), "x1": round(x + w, 1) if i < len(cols) - 1 else A,
                           "niveles": niveles})
            x += w
        return {"organizacion": "columnas", "columnas": salida, "niveles": [], "patas": patas, "lateral_cm": lateral}
    total = sum(_num(n["alto"]) for n in cuerpo)
    if not cuerpo or total <= 0:
        return None
    z = H
    salida = []
    for i, n in enumerate(cuerpo):          # de arriba hacia abajo → z desde el piso
        alto = (H - zb) * _num(n["alto"]) / total
        z1, z0 = z, z - alto
        divs = sorted(round(min(max(_num(f), 0.02), 0.98) * A, 1) for f in (n.get("divisiones") or []))
        salida.append({"nivel": i + 1, "z0": round(max(0, z0), 1), "z1": round(z1, 1), "contenido": n.get("contenido") or "otro",
                       "divisiones_x": divs, "nichos": len(divs) + 1 if n.get("contenido") == "abierto" else 0,
                       "cantidad": int(n.get("cantidad") or 0),
                       "manillas": _manillas(n)})
        z = z0
    if zb:
        salida.append({"nivel": len(salida) + 1, "z0": 0.0, "z1": zb, "contenido": "zocalo" if tipo_p == "zocalo" else "patas",
                       "divisiones_x": [], "nichos": 0, "cantidad": 0})
    return {"organizacion": "niveles", "niveles": salida, "columnas": [], "patas": patas, "lateral_cm": lateral}


def texto_medicion(m):
    if not m:
        return ""
    lineas = ["MEDICIÓN DEL FRENTE (calculada sobre la imagen limpia; MANDA: usa estas alturas y divisiones tal cual)."]
    pt = m.get("patas") or {}
    zb = pt.get("alto_cm") or 0
    if pt.get("tipo") == "patas":
        lineas.append(f"- Patas a la vista de {zb:g} cm: las patas van de z 0 a {zb:g} y el cuerpo parte en z = {zb:g} (sin zócalo).")
    elif pt.get("tipo") == "zocalo":
        lineas.append(f"- Zócalo cerrado de {zb:g} cm: el cuerpo parte en z = {zb:g}.")
    elif pt.get("tipo") == "soportes":
        lineas.append(f"- Lo sostienen {len(pt['soportes_x'])} soportes que NO están en las esquinas, centrados en x = "
                      f"{', '.join(f'{x:g}' for x in pt['soportes_x'])} cm" + (f", de {pt['soportes_ancho']:g} cm de ancho vistos de "
                      "frente" if pt.get("soportes_ancho") else "") + f": modela cada soporte donde se ve, del material que se ve. "
                      "Si es un aro de pletina que abraza el mueble (sube por delante, pasa sobre la cubierta, baja por atrás y "
                      "cierra por el piso), es UNA pata con forma \"marco\" por soporte, no varias piezas; lo que se ve del mismo metal "
                      "detrás de un aro, entre los tableros, es su tramo de atrás en perspectiva: no lo agregues aparte. Si solo baja por "
                      f"delante y cierra bajo el tablero más bajo (a {zb:g} cm del piso), son paneles de pletina. Si en la foto el soporte pasa por DELANTE del cuerpo (una pletina que "
                      "abraza los cajones), ese tramo va por delante de los frentes: y = -1,5 y fondo 1,5, sin cajones "
                      "detrás de él. NO pongas costados, postes ni patas en los extremos: los "
                      "tableros quedan en el aire, con los cantos a la vista.")
    else:
        lineas.append("- Sin patas ni zócalo: el cuerpo llega al piso.")
    if pt.get("postes"):
        lineas.append("- Es un mueble de MARCO: las patas son postes cuadrados en las cuatro esquinas, al ras del frente, desde el "
                      "piso hasta la cubierta; puertas y cajones van ENTRE los postes.")
    if m.get("sobresale_cm"):
        tope = max(n["z1"] for n in m["niveles"]) if m.get("niveles") else 0
        lineas.append(f"- El cuerpo termina en z = {tope:g} (ahí va su cubierta); los {m['sobresale_cm']:g} cm de más arriba son "
                      "solo lo que pasa por encima (aros o soportes), no un tablero.")
    if m.get("organizacion") == "columnas":
        lineas.append(f"- El cuerpo (z {zb:g} hasta la cubierta) va por COLUMNAS de alto completo, de izquierda a derecha:")
        for c in m["columnas"]:
            pisos = "; ".join(f"z {n['z0']:g} a {n['z1']:g}: {n['contenido']}" + (f" ({n['cantidad']})" if n["cantidad"] else "")
                              for n in c["niveles"])
            lineas.append(f"  - Columna {c['columna']}: x {c['x0']:g} a {c['x1']:g} cm, de arriba hacia abajo: {pisos}.")
        lineas.append("Entre columnas va una división vertical de alto completo (del piso al techo del cuerpo). NO pongas "
                      "tableros horizontales que crucen de una columna a otra (salvo el piso y el techo del cuerpo): cada "
                      "columna lleva sus propios tableros entre sus pisos, y las puertas y cajones cubren su piso.")
        return "\n".join(lineas)
    lineas.append("Niveles de ARRIBA hacia ABAJO, con z en cm desde el piso:")
    for n in m["niveles"]:
        extra = (f", {n['nichos']} nichos, divisiones verticales en x = {', '.join(f'{x:g}' for x in n['divisiones_x'])} cm"
                 if n["contenido"] == "abierto" and n["divisiones_x"] else ", sin divisiones" if n["contenido"] == "abierto" else
                 f", {n['cantidad']} {n['contenido']}" if n["cantidad"] else "")
        if n["contenido"] in ("cajones", "puertas") and n.get("divisiones_x"):
            extra += f", juntas entre frentes en x = {', '.join(f'{x:g}' for x in n['divisiones_x'])} cm"
        if n.get("manillas") and any(k != 1 for k in n["manillas"]):
            extra += (f", manillas por frente de izquierda a derecha: {', '.join(str(k) for k in n['manillas'])} "
                      "(un frente con 2 manillas es UNO solo, con dos piezas tirador del mismo padre)")
        lineas.append(f"- Nivel {n['nivel']}: z {n['z0']:g} a {n['z1']:g} cm, {n['contenido']}{extra}.")
    lineas.append("Pon un tablero horizontal (repisa o panel) en el límite entre cada nivel, y en cada nivel abierto sus divisiones.")
    return "\n".join(lineas)


def aplicar_medicion(plan, m):
    """La medición manda sobre lo que la IA haya puesto: los tableros horizontales entre niveles van a esas alturas y cada
    nivel abierto lleva exactamente sus divisiones medidas. Devuelve qué se corrigió. Un frente por columnas lo corrige
    frentes.columnas (aquí no hay niveles de lado a lado que imponer)."""
    if not m or m.get("organizacion") == "columnas" or not m.get("niveles"):
        return []
    piezas = plan["piezas"]
    avisos = []
    caja = next((x for x in piezas if x["tipo"] == "carcasa"), None)
    lat = (caja.get("espesor") or 1.8) if caja else 1.8
    A = plan["medidas"]["ancho"]
    x_in0 = (caja["x"] if caja else 0) + lat
    x_in1 = (caja["x"] + caja["ancho"] if caja else A) - lat
    horizontales = [x for x in piezas if x["tipo"] in ("repisa", "panel") and x["alto"] <= 3 and x["ancho"] >= (x_in1 - x_in0) * 0.6]
    usados = set()
    # 1. un tablero en cada límite entre niveles (el más cercano se lleva a esa altura)
    for n in m["niveles"][:-1]:
        z = n["z0"]
        candidatos = [h for h in horizontales if h["id"] not in usados and abs(h["z"] + h["alto"] / 2 - z) < 12]
        if candidatos:
            h = min(candidatos, key=lambda q: abs(q["z"] + q["alto"] / 2 - z))
            nuevo = round(z - h["alto"] / 2, 1)
            if abs(nuevo - h["z"]) > 0.4:
                avisos.append(f"«{h['nombre']}» a {nuevo:g} cm (medido en la imagen).")
            h["z"] = nuevo
            usados.add(h["id"])
    # una repisa en la que se apoyan divisiones es estructural: no se saca (las divisiones quedarían flotando)
    con_divisiones = [n for n in m["niveles"] if n["contenido"] == "abierto" and n["divisiones_x"]]
    for h in horizontales:
        zc = h["z"] + h["alto"] / 2
        if h.get("animar") and any(abs(zc - n["z0"]) < 3 or abs(zc - n["z1"]) < 3 for n in con_divisiones):
            h["animar"] = False
            h["requiere"] = ""
            avisos.append(f"«{h['nombre']}» queda fija: en ella se apoyan las divisiones.")
    # 2. las divisiones de cada nivel abierto: se quitan las que puso la IA y se ponen las medidas
    for n in m["niveles"]:
        if n["contenido"] != "abierto":
            continue
        # una división es del nivel: lo que cruza varios niveles (los montantes de bronce del mueble TV de FurniMesh,
        # 27-11) es estructura y se queda
        verticales = [x for x in piezas if x["tipo"] == "panel" and x["ancho"] <= 3 and x["alto"] > 8
                      and x["alto"] <= n["z1"] - n["z0"] + 4
                      and n["z0"] - 2 < x["z"] + x["alto"] / 2 < n["z1"] + 2 and x_in0 + 1 < x["x"] < x_in1 - 1]
        if len(verticales) == len(n["divisiones_x"]) and all(abs(v["x"] + v["ancho"] / 2 - d) < 3 for v, d in
                                                              zip(sorted(verticales, key=lambda q: q["x"]), n["divisiones_x"])):
            continue
        for v in verticales:
            piezas.remove(v)
        abajo = next((h for h in horizontales if abs(h["z"] + h["alto"] - n["z0"]) < 3 or abs(h["z"] + h["alto"] / 2 - n["z0"]) < 3), None)
        z0 = n["z0"] + (0.9 if abajo else 0)
        z1 = n["z1"] - (0.9 if n is not m["niveles"][0] else lat)
        ref = horizontales[0] if horizontales else caja
        y = ref["y"] if ref else 0
        fondo = ref["fondo"] if ref else plan["medidas"]["fondo"]
        mat = (ref or {}).get("material") or (plan["materiales"][0]["id"] if plan.get("materiales") else "")
        for i, dx in enumerate(n["divisiones_x"]):
            piezas.append({"id": f"division_n{n['nivel']}_{i + 1}", "nombre": f"División {i + 1} del nivel {n['nivel']} (desde arriba)",
                           "tipo": "panel", "metodo": "blender", "x": round(dx - 0.9, 1), "y": y, "z": round(z0, 1), "ancho": 1.8,
                           "fondo": fondo, "alto": round(max(1, z1 - z0), 1), "material": mat, "animar": False, "bisagra": "ninguna",
                           "padre": "", "requiere": "", "espesor": 0, "forma": "", "igual_a": "", "descripcion": "",
                           "prompt_imagen": "", "detalle": "medio", "cantidad": 0, "codigo": ""})
        avisos.append(f"Nivel {n['nivel']} (desde arriba): {len(n['divisiones_x']) + 1} nichos, como se midió en la imagen.")
    return avisos


def _traslapa(a, b, ejes=("x", "z"), minimo=0.3):
    """¿Las cajas a y b se superponen en esos ejes (al menos «minimo» del lado menor)?"""
    lado = {"x": "ancho", "y": "fondo", "z": "alto"}
    for e in ejes:
        t = min(a[e] + a[lado[e]], b[e] + b[lado[e]]) - max(a[e], b[e])
        if t <= minimo * min(a[lado[e]], b[lado[e]]):
            return False
    return True


def resolver_choques(plan, m=None):
    """Dos frentes no pueden ocupar el mismo lugar. Si un cajón quedó sobre una puerta: va a la franja libre de abajo
    (un zócalo o un frente fijo medido, de 10 cm o más), que deja de ser panel; si no hay, pasa detrás de la puerta (un
    cajón interior que la necesita abierta)."""
    piezas, avisos = plan["piezas"], []
    puertas = [x for x in piezas if x["tipo"] == "puerta"]
    cajones = [x for x in piezas if x["tipo"] == "cajon" and x["y"] < 3]
    chocan = [c for c in cajones if any(_traslapa(c, p) for p in puertas)]
    if not chocan:
        return avisos
    libres = [n for n in (m or {}).get("niveles", []) if n["contenido"] in ("zocalo", "fijo", "cajones") and n["z1"] - n["z0"] >= 10]
    libre = min(libres, key=lambda n: n["z0"]) if libres else None
    if libre:
        z0, z1 = libre["z0"] + (1 if libre["z0"] < 2 else 0.3), libre["z1"] - 0.3
        for c in chocan:
            c["z"], c["alto"] = round(z0, 1), round(max(5, z1 - z0), 1)
        # los paneles de frente que tapaban esa franja ya no van (ahora están los cajones)
        franja = {"x": chocan[0]["x"], "ancho": sum(c["ancho"] for c in chocan), "z": z0, "alto": z1 - z0}
        for x in [x for x in piezas if x["tipo"] == "panel" and x["y"] < 3 and x["fondo"] <= 3 and _traslapa(x, franja, minimo=0.5)]:
            piezas.remove(x)
        avisos.append(f"Los cajones chocaban con las puertas: van en la franja de abajo (z {z0:g} a {z1:g} cm).")
    else:
        for c in chocan:
            p = next(p for p in puertas if _traslapa(c, p))
            c["y"] = round(p["y"] + p["fondo"] + 0.5, 1)
            c["requiere"] = p["id"]
        avisos.append("Los cajones chocaban con las puertas: quedaron por dentro, detrás de ellas.")
    # sus manillas se van con ellos
    for c in chocan:
        for t in [t for t in piezas if t.get("padre") == c["id"]]:
            t["z"] = round(c["z"] + c["alto"] / 2 - t["alto"] / 2, 1)
            if c["y"] > 3:
                t["y"] = round(c["y"] - t["fondo"], 1)
    return avisos


def costo_estimado(plan, modeladas=()):
    """Lo que costaría construir: una imagen + una tarea de Meshy por pieza única de Meshy. Las que ya están modeladas en
    el trabajo (modeladas: sus ids) se reutilizan sin costo, salvo que la pieza pida rehacerse."""
    unicas = [p for p in plan["piezas"] if p["metodo"] == "meshy" and not p.get("igual_a") and not p.get("asset")
              and (p["id"] not in modeladas or p.get("rehacer"))]
    return {"piezas_meshy": len(unicas), "usd": round(len(unicas) * (config.costo_imagen() + 0.65), 2)}
