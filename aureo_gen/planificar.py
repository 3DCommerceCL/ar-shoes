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

from . import fichas, seguro

EJEMPLOS = Path(__file__).resolve().parent / "ejemplos"

TIPOS = ["carcasa", "panel", "cubierta", "puerta", "cajon", "repisa", "rejilla", "pata", "cilindro", "tirador", "vidrio",
         "cubeta", "llave", "cojin", "organica", "codigo"]
FORMAS = ["", "refrigerador", "verdulero", "barra", "barra_puntas", "pomo", "perfil", "cilindro", "conica", "cuadrada", "vidrio", "cuello_cisne", "cojin", "caja"]
TIPOS_MAT = ["madera", "melamina", "laca", "metal", "cromo", "vidrio", "piedra", "plastico", "tela", "cuero", "espejo"]
TEXTURAS = ["ninguna", "madera", "granito", "marmol"]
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
            "type": "object", "additionalProperties": False, "required": ["id", "nombre", "tipo", "color", "textura"],
            "properties": {"id": {"type": "string"}, "nombre": {"type": "string"}, "tipo": {"type": "string", "enum": TIPOS_MAT},
                           "color": {"type": "string"}, "textura": {"type": "string", "enum": TEXTURAS}}}},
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
- Tiradores: tipo "tirador" (forma barra, pomo o perfil) con "padre" = id de la puerta o cajón que mueven, apoyados en su
  cara del frente (y de -3 a 0). La caja del tirador es la barra completa (una barra vertical: ancho ~1,5, alto 10-30).
- Zócalo, cubierta (tipo "cubierta"), divisiones y travesaños: "panel". Patas: "pata" (forma cilindro, conica o cuadrada).
- REFRIGERADOR: la carcasa con forma "refrigerador" (chapa de acero, forro blanco, rieles bajo cada repisa y patas;
  "espesor" = pared, unos 3,5 cm), sus puertas con forma "refrigerador" (unos 5 cm de grueso en y = 0 a 5: frente de acero,
  forro, burlete y "cantidad" = balcones en la contrapuerta; los balcones NUNCA van como piezas aparte), las repisas como "rejilla" (malla metálica) que se sacan, el
  cajón verdulero como "cajon" con forma "verdulero" y una tapa de "vidrio" fija sobre él, y la manilla vertical como
  "tirador" barra en el lado contrario a la bisagra. Las puertas cubren el frente entero, una sobre otra.
- Tiradores de barra con puntas negras (como los de la foto de ejemplo): forma "barra_puntas".
- Cubeta de lavaplatos: "cubeta" (abierta arriba), una sola pieza con "cantidad" = número de cubetas (se arman lado a lado
  bajo un borde de acero, con desagüe y cañería hacia el muro): su borde arriba a ras de la cubierta y su profundidad real (15 a 20 cm),
  hundida en la carcasa; la cubierta se calará sola donde esté la cubeta. Llave o grifo: "llave", apoyada sobre la cubierta.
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
  corresponda. Interiores claros si no se ven.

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


def limpiar_foto(foto: Path, carpeta: Path, medidas, tiene_grifo=False, alto_extra=0, log=print, extra=""):
    """Paso 0 y 1 de Aureo: qué producto es, su categoría, y la vista frontal limpia con la proporción real."""
    carpeta.mkdir(parents=True, exist_ok=True)
    entrada, _ = image_prep.preparar_entrada(foto, carpeta / "entrada.png")
    analisis = vision.analizar_mueble(entrada, carpeta)
    objeto = analizar.elegir(analisis, auto=True)
    categoria, _, confianza = vision.resolver_categoria(analisis)
    frase = analizar.frase(objeto)
    alto, ancho, largo = medidas["alto"], medidas["ancho"], medidas["fondo"]
    sin_alto = tiene_grifo and not alto_extra
    texto_med = prompts.texto_medidas("frontal", alto, ancho, largo, tiene_grifo=sin_alto)
    destino = carpeta / "frontal.png"
    log("La IA está dejando solo el mueble, de frente y con su proporción real…")
    # extra: la corrección que escribió la persona (va al final del prompt, con el recordatorio del herraje de Aureo)
    ruta, meta = image_prep.generar_vista(entrada, destino, "frontal", "blanco", extra, None, None, frase, texto_med)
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
    (carpeta / "superior.png").unlink(missing_ok=True)
    log("La IA está rehaciendo la imagen limpia con tu corrección…")
    info = limpiar_foto(Path(foto), carpeta, medidas, tiene_grifo, alto_extra, log, extra)
    ficha = None
    if reevaluar:
        log("La IA está volviendo a llenar la ficha con la imagen nueva…")
        ficha = fichas.evaluar(medidas, "\n".join(x for x in (prompt, extra) if x), [info["entrada"], info["frontal"]])
    return ficha, info["costo_usd"]


def vista_superior(carpeta: Path, medidas, log=print):
    """La planta (lo que se hizo a mano con el lavaplatos): de aquí salen cubetas, llave y lo que va sobre la cubierta."""
    destino = carpeta / "superior.png"
    if destino.exists():
        return destino, 0.0
    entrada = carpeta / "entrada.png"
    if not entrada.exists():
        return None, 0.0
    log("La IA está sacando la vista desde arriba (la planta de la cubierta)…")
    texto_med = prompts.texto_medidas("cenital", medidas["alto"], medidas["ancho"], medidas["fondo"])
    ruta, meta = image_prep.generar_vista(entrada, destino, "cenital", "blanco", "", None, None, "", texto_med)
    rel = proporcion.objetivo("cenital", medidas["alto"], medidas["ancho"], medidas["fondo"])
    if rel:
        crudo = ruta.with_name("superior_crudo.png")
        ruta.replace(crudo)
        ajuste = proporcion.corregir(crudo, rel, ruta)
        if not ajuste or not ajuste.get("aplicado"):
            crudo.replace(ruta)
    return ruta, float(meta.get("costo_usd") or config.costo_imagen())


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
        superior, c = vista_superior(carpeta, medidas, log)
        costo += c
    perfil = categorias.perfil(categoria or "otro")
    if foto:
        imagenes = ("- Imagen 1: la foto original del cliente (materiales, colores y detalles).\n"
                    "- Imagen 2: la vista frontal limpia, con la proporción real del mueble (mide aquí lo de frente).")
        if superior:
            imagenes += "\n- Imagen 3: la vista desde arriba (mide aquí cubetas, llave y lo que va sobre la cubierta)."
    else:
        imagenes = "- No hay foto: diseña el mueble según las indicaciones y la ficha, con proporciones creíbles."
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
        ficha=fichas.como_texto(ficha) or "(sin ficha)", ejemplos=texto_ej, recetas=texto_rec)
    contenido.append({"type": "input_text", "text": texto})
    if foto:
        contenido.append({"type": "input_image", "image_url": analizar._data_uri(info["entrada"])})
        contenido.append({"type": "input_image", "image_url": analizar._data_uri(info["frontal"])})
        if superior:
            contenido.append({"type": "input_image", "image_url": analizar._data_uri(superior)})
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
    plan.setdefault("supuestos", []).extend(ordenar_repisas(plan["piezas"], ficha))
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
        mats.append({"id": i, "nombre": str(mt.get("nombre") or i)[:40], "tipo": mt.get("tipo") if mt.get("tipo") in TIPOS_MAT else "melamina",
                     "color": color, "textura": mt.get("textura") if mt.get("textura") in TEXTURAS else "ninguna"})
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
    plan["piezas"] = piezas
    plan["supuestos"] = [str(s)[:300] for s in (plan.get("supuestos") or [])][:14]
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


def _respuesta(ficha, qid):
    return next((str(r.get("valor") or "").strip() for r in (ficha or {}).get("respuestas", []) if r.get("id") == qid), "")


def ordenar_repisas(piezas, ficha):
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
    alturas = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", _respuesta(ficha, "alturas_repisas"))]
    iguales = _respuesta(ficha, "repisas_iguales").lower().startswith(("s", "y"))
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


def costo_estimado(plan):
    """Lo que costaría construir: una imagen + una tarea de Meshy por pieza única de Meshy."""
    unicas = [p for p in plan["piezas"] if p["metodo"] == "meshy" and not p.get("igual_a") and not p.get("asset")]
    return {"piezas_meshy": len(unicas), "usd": round(len(unicas) * (config.costo_imagen() + 0.65), 2)}
