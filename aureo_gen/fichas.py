"""
Fichas por tipo de mueble (decisión 038 de Jarvis): los datos que definen un mueble sin ambigüedad. La IA mira la foto,
reconoce el tipo y propone la ficha llena; la persona confirma o corrige, y recién ahí se planifica. Así el plan no tiene
que adivinar lo que no se ve (cuántas cubetas, si el módulo de arriba es cajón o frente fijo, si el congelador va arriba).

Agregar un tipo o una pregunta es agregarla aquí: la pantalla de Jarvis se arma sola con lo que diga esta tabla.
Cada pregunta: id, texto, tipo (numero | opcion | si_no | texto), opciones (si es opcion), ayuda.
"""
import json

from generator import analizar

MANILLAS = ["barra", "barra con puntas", "pomo", "perfil o tirador de uñero", "sin manilla (push)", "con diseño especial"]
_COMUNES = [
    {"id": "acabado_frentes", "texto": "Acabado de puertas y frentes", "tipo": "texto", "ayuda": "melamina blanca, laca gris, roble…"},
    {"id": "acabado_cuerpo", "texto": "Acabado del cuerpo (costados)", "tipo": "texto", "ayuda": "roble claro, igual a los frentes…"},
    {"id": "manillas", "texto": "Manillas", "tipo": "opcion", "opciones": MANILLAS},
    {"id": "notas", "texto": "Algo más que deba tener", "tipo": "texto", "ayuda": "lo que la foto no muestra o el plan suele equivocar"},
]

FICHAS = {
    "mueble_cocina": {"nombre": "Mueble de cocina / lavaplatos", "preguntas": [
        {"id": "puertas", "texto": "Puertas", "tipo": "numero"},
        {"id": "lado_bisagras", "texto": "Hacia dónde abre cada puerta (de izquierda a derecha)", "tipo": "texto", "ayuda": "izquierda, derecha, derecha"},
        {"id": "cajones", "texto": "Cajones", "tipo": "numero"},
        {"id": "donde_cajones", "texto": "Dónde van los cajones", "tipo": "texto", "ayuda": "arriba a la derecha, sobre la puerta angosta"},
        {"id": "cubetas", "texto": "Cubetas del lavaplatos", "tipo": "numero", "ayuda": "0 si es solo mueble"},
        {"id": "escurridor", "texto": "Escurridor junto a las cubetas", "tipo": "si_no"},
        {"id": "llave", "texto": "Llave o grifo sobre la cubierta", "tipo": "si_no"},
        {"id": "cubierta", "texto": "Cubierta", "tipo": "texto", "ayuda": "granito gris claro, 4 cm"},
        {"id": "zocalo", "texto": "Alto del zócalo (cm)", "tipo": "numero"},
        {"id": "repisas_internas", "texto": "Repisas interiores", "tipo": "numero"},
    ] + _COMUNES},
    "refrigerador": {"nombre": "Refrigerador", "preguntas": [
        {"id": "congelador", "texto": "Congelador", "tipo": "opcion", "opciones": ["arriba", "abajo", "al lado (side by side)", "sin congelador"]},
        {"id": "puertas", "texto": "Puertas", "tipo": "numero"},
        {"id": "rejillas", "texto": "Rejillas o repisas en el refrigerador", "tipo": "numero"},
        {"id": "repisas_congelador", "texto": "Repisas en el congelador", "tipo": "numero"},
        {"id": "verduleros", "texto": "Cajones verduleros", "tipo": "numero"},
        {"id": "repisas_puerta", "texto": "Repisas en la contrapuerta", "tipo": "si_no"},
        {"id": "dispensador", "texto": "Dispensador de agua o hielo", "tipo": "si_no"},
    ] + _COMUNES},
    "closet": {"nombre": "Clóset / ropero", "preguntas": [
        {"id": "puertas", "texto": "Puertas", "tipo": "numero"},
        {"id": "tipo_puertas", "texto": "Tipo de puertas", "tipo": "opcion", "opciones": ["batientes", "correderas", "sin puertas"]},
        {"id": "espejo", "texto": "Alguna puerta con espejo", "tipo": "si_no"},
        {"id": "cajones", "texto": "Cajones", "tipo": "numero"},
        {"id": "barras", "texto": "Barras para colgar", "tipo": "numero"},
        {"id": "repisas", "texto": "Repisas", "tipo": "numero"},
        {"id": "repisas_iguales", "texto": "Repisas a la misma distancia entre sí", "tipo": "si_no"},
        {"id": "alturas_repisas", "texto": "Alturas de las repisas (cm desde el piso, si las sabes)", "tipo": "texto", "ayuda": "30, 65, 100, 135"},
        {"id": "maletero", "texto": "Maletero arriba", "tipo": "si_no"},
    ] + _COMUNES},
    "comoda": {"nombre": "Cómoda / cajonera / velador", "preguntas": [
        {"id": "filas", "texto": "Filas de cajones", "tipo": "numero"},
        {"id": "columnas", "texto": "Columnas de cajones", "tipo": "numero"},
        {"id": "puertas", "texto": "Puertas", "tipo": "numero"},
        {"id": "patas", "texto": "Patas", "tipo": "opcion", "opciones": ["sin patas (zócalo)", "rectas", "cónicas", "torneadas o talladas", "metálicas"]},
        {"id": "alto_patas", "texto": "Alto de las patas (cm)", "tipo": "numero"},
    ] + _COMUNES},
    "librero": {"nombre": "Librero / estante / vitrina", "preguntas": [
        {"id": "columnas", "texto": "Columnas (módulos)", "tipo": "numero"},
        {"id": "repisas", "texto": "Repisas por columna", "tipo": "texto", "ayuda": "una cifra, o una por columna: 5, 4, 2, 4, 5"},
        {"id": "repisas_iguales", "texto": "Repisas a la misma distancia entre sí", "tipo": "si_no"},
        {"id": "alturas_repisas", "texto": "Alturas de las repisas (cm desde el piso, si las sabes)", "tipo": "texto", "ayuda": "30, 65, 100, 135"},
        {"id": "puertas", "texto": "Puertas", "tipo": "numero"},
        {"id": "vidrio", "texto": "Puertas de vidrio", "tipo": "si_no"},
        {"id": "fondo", "texto": "Con tapa trasera", "tipo": "si_no"},
        {"id": "cajones", "texto": "Cajones", "tipo": "numero"},
    ] + _COMUNES},
    "escritorio": {"nombre": "Escritorio / mesa", "preguntas": [
        {"id": "espesor_cubierta", "texto": "Espesor del tablero (cm)", "tipo": "numero"},
        {"id": "patas", "texto": "Patas", "tipo": "opcion", "opciones": ["4 patas rectas", "4 patas cónicas", "caballete", "laterales macizos", "pedestal central", "metálicas en U"]},
        {"id": "cajones", "texto": "Cajones", "tipo": "numero"},
        {"id": "travesano", "texto": "Travesaño o faldón bajo el tablero", "tipo": "si_no"},
    ] + _COMUNES},
    "sofa": {"nombre": "Sofá / sillón", "preguntas": [
        {"id": "cuerpos", "texto": "Cuerpos (asientos)", "tipo": "numero"},
        {"id": "brazos", "texto": "Brazos", "tipo": "opcion", "opciones": ["dos", "uno", "sin brazos"]},
        {"id": "cojines_respaldo", "texto": "Cojines de respaldo", "tipo": "numero"},
        {"id": "patas", "texto": "Patas", "tipo": "opcion", "opciones": ["sin patas", "cortas de madera", "metálicas", "torneadas"]},
        {"id": "tapiz", "texto": "Tapiz (material y color)", "tipo": "texto"},
    ] + _COMUNES[-1:]},
    "silla": {"nombre": "Silla / banqueta", "preguntas": [
        {"id": "respaldo", "texto": "Respaldo", "tipo": "opcion", "opciones": ["macizo", "de listones", "tapizado", "sin respaldo"]},
        {"id": "asiento", "texto": "Asiento", "tipo": "opcion", "opciones": ["madera", "tapizado", "rejilla o mimbre", "plástico"]},
        {"id": "patas", "texto": "Patas", "tipo": "opcion", "opciones": ["4 rectas", "4 cónicas", "torneadas", "metálicas", "trineo"]},
        {"id": "travesanos", "texto": "Travesaños entre patas", "tipo": "si_no"},
    ] + _COMUNES[-1:]},
    "otro": {"nombre": "Otro mueble", "preguntas": [
        {"id": "puertas", "texto": "Puertas", "tipo": "numero"},
        {"id": "cajones", "texto": "Cajones", "tipo": "numero"},
        {"id": "repisas", "texto": "Repisas", "tipo": "numero"},
        {"id": "repisas_iguales", "texto": "Repisas a la misma distancia entre sí", "tipo": "si_no"},
        {"id": "alturas_repisas", "texto": "Alturas de las repisas (cm desde el piso, si las sabes)", "tipo": "texto", "ayuda": "30, 65, 100, 135"},
    ] + _COMUNES},
}
# la categoría de Aureo (generator_muebles) → la ficha que corresponde
DE_CATEGORIA = {"comoda": "comoda", "velador": "comoda", "librero": "librero", "vitrina": "librero", "closet": "closet",
                "escritorio": "escritorio", "mesa": "escritorio", "sofa": "sofa", "sillon": "sofa", "silla": "silla",
                "banqueta": "silla", "alacena": "mueble_cocina", "repisa": "librero"}

ESQUEMA = {
    "type": "object", "additionalProperties": False, "required": ["tipo", "confianza", "descripcion", "respuestas"],
    "properties": {
        "tipo": {"type": "string", "enum": list(FICHAS)},
        "confianza": {"type": "number"},
        "descripcion": {"type": "string"},
        "respuestas": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["id", "valor", "seguro"],
                                                  "properties": {"id": {"type": "string"}, "valor": {"type": "string"}, "seguro": {"type": "boolean"}}}},
    },
}

INSTRUCCION = """Mira el mueble de la foto (o la descripción) y llena su ficha técnica, para construirlo en 3D sin adivinar.
1. "tipo": cuál de estas fichas corresponde: {tipos}.
2. "respuestas": responde TODAS las preguntas de esa ficha (y solo esas), con el id exacto. "valor" en texto corto
   (números como "2", sí/no como "sí"/"no", opciones con el texto exacto de la opción). "seguro": false si no se ve bien en
   la foto y lo estás suponiendo (la persona lo va a revisar).
   Lo que NO se ve (el interior, la parte de atrás) NO se responde "no visible" ni "no": se responde lo TÍPICO de ese tipo
   de mueble (por ejemplo, una repisa interior por módulo con puertas, dos rejillas en un refrigerador) con seguro=false.
   "Repisas a la misma distancia": mira la FOTO ORIGINAL; si los espacios entre repisas se ven parejos, "sí".
3. "descripcion": una frase de cómo es el mueble.
Medidas reales (cm): ancho {ancho}, fondo {fondo}, alto {alto}. Indicaciones de la persona: {prompt}

FICHAS:
{fichas}"""


def tipo_de(categoria):
    return DE_CATEGORIA.get(categoria or "", "otro")


def evaluar(medidas, prompt="", imagenes=(), modelo=None):
    """La IA reconoce el tipo y propone la ficha llena. imagenes: rutas (la foto y la vista limpia)."""
    from generator import config, net
    texto = INSTRUCCION.format(
        tipos=", ".join(FICHAS), ancho=medidas["ancho"], fondo=medidas["fondo"], alto=medidas["alto"], prompt=prompt or "(ninguna)",
        fichas=json.dumps({k: {"nombre": v["nombre"], "preguntas": [{x: q[x] for x in q if x in ("id", "texto", "opciones")} for q in v["preguntas"]]}
                           for k, v in FICHAS.items()}, ensure_ascii=False))
    contenido = [{"type": "input_text", "text": texto}] + [{"type": "input_image", "image_url": analizar._data_uri(p)} for p in imagenes]
    clave = config.exigir(config.OPENAI_API_KEY, "OPENAI_API_KEY")
    modelo = modelo or config.var("AUREO_MODELO_PLAN", "gpt-5.4")
    cuerpo = {"model": modelo, "input": [{"role": "user", "content": contenido}],
              "text": {"format": {"type": "json_schema", "name": "ficha_mueble", "schema": ESQUEMA, "strict": True}}}
    resp = net.post_json(f"{config.OPENAI_BASE}/responses", cuerpo, {"Authorization": f"Bearer {clave}"}, timeout=300)
    d = json.loads(analizar._texto_de_respuesta(resp))
    return normalizar(d)


def normalizar(d):
    tipo = d.get("tipo") if d.get("tipo") in FICHAS else "otro"
    dadas = {r.get("id"): r for r in d.get("respuestas") or []}
    respuestas = []
    for q in FICHAS[tipo]["preguntas"]:
        r = dadas.get(q["id"]) or {}
        respuestas.append({"id": q["id"], "valor": str(r.get("valor") or "")[:200], "seguro": bool(r.get("seguro", False))})
    return {"tipo": tipo, "confianza": float(d.get("confianza") or 0), "descripcion": str(d.get("descripcion") or "")[:300],
            "respuestas": respuestas}


def como_texto(ficha):
    """La ficha confirmada, para el prompt del plan: estas respuestas MANDAN sobre lo que se vea en la foto."""
    if not ficha:
        return ""
    preguntas = {q["id"]: q["texto"] for q in FICHAS.get(ficha.get("tipo"), FICHAS["otro"])["preguntas"]}
    lineas = [f"- {preguntas.get(r['id'], r['id'])}: {r['valor']}" for r in ficha.get("respuestas", []) if str(r.get("valor") or "").strip()]
    return f"Tipo: {FICHAS.get(ficha.get('tipo'), FICHAS['otro'])['nombre']}\n" + "\n".join(lineas)


def publicas():
    """La tabla para la pantalla."""
    return {k: {"nombre": v["nombre"], "preguntas": v["preguntas"]} for k, v in FICHAS.items()}
