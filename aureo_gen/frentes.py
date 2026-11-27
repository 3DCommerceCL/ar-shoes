"""
Ajustes del frente que el plan de la IA no deja bien y que se corrigen con reglas (Iga, 26-11-2026, prueba de catálogo 3D
con productos de Klik, Amoble y FORM). Trabaja sobre el plan en cm, con el sistema de planificar: origen en la esquina
frontal-izquierda-piso, x a la derecha, y hacia atrás (el frente en y = 0), z hacia arriba. Cada función devuelve los
cambios hechos, para «supuestos».

  - patas_medidas: las patas miden lo que se midió en la imagen, y el cuerpo parte sobre ellas (el arrimo Octavio de FORM
    quedó con patas de 5 cm en vez de 17).
  - columnas: un frente que va por columnas de alto completo (puerta | nicho | puerta) no se puede describir por pisos de
    lado a lado; la medición por pisos lo partía en «puertas arriba, nichos abajo».
  - cubierta: una cubierta de más de 4,5 cm es la cubierta más el riel de debajo: queda de 3 cm y el resto es riel.
  - postes: en un mueble de marco (el buffet Argés de Amoble) las patas suben como postes hasta la cubierta, al ras del
    frente, y puertas y cajones van entre ellos.
  - insertos: un panel de otro material en una puerta o cajón (ratán, tela, vidrio) quedaba enterrado dentro del frente;
    ahora la puerta es un marco y el panel va rebajado en su abertura, a la vista.
  - manillas: un pomo mide 2 a 3,5 cm y queda dentro de su puerta, con margen del borde (los del Argés medían 5 cm y se
    chocaban al centro).
  - texturas_por_nombre: un material que se llama ratán, rejilla, mimbre o esterilla se arma como trama calada.
"""
RATAN = ("ratan", "ratán", "rattan", "rejilla", "mimbre", "esterilla", "caña", "cana ")
MANILLAS = ("pomo", "perilla", "manilla", "tirador", "jalador", "asa")


def _n(v, defecto=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return defecto


def _cara(p):
    return p["x"], p["x"] + p["ancho"], p["z"], p["z"] + p["alto"]


def _grosor_frente(p):
    """El grosor de la cara de un frente: una puerta entera; de un cajón, solo su frente (como t_cajon)."""
    return p["fondo"] if p["tipo"] == "puerta" else min(2.0, p["fondo"] / 3)


def _quitar(piezas, ids):
    """Quita esas piezas y lo que cuelga de ellas (tiradores, insertos), y limpia lo que las requería."""
    ids = set(ids)
    while True:
        hijos = {p["id"] for p in piezas if p.get("padre") in ids and p["id"] not in ids}
        if not hijos:
            break
        ids |= hijos
    piezas[:] = [p for p in piezas if p["id"] not in ids]
    for p in piezas:
        if p.get("requiere") in ids:
            p["requiere"] = ""
    return ids


def _id_libre(piezas, base):
    ids = {p["id"] for p in piezas}
    i, nuevo = 1, base
    while nuevo in ids:
        i += 1
        nuevo = f"{base}_{i}"
    return nuevo


def _pieza(piezas, base, nombre, tipo, x, y, z, ancho, fondo, alto, material, **extra):
    p = {"id": _id_libre(piezas, base), "nombre": nombre, "tipo": tipo, "metodo": "blender", "x": round(x, 2), "y": round(y, 2),
         "z": round(z, 2), "ancho": round(ancho, 2), "fondo": round(fondo, 2), "alto": round(alto, 2), "material": material,
         "animar": False, "bisagra": "ninguna", "padre": "", "requiere": "", "espesor": 0, "forma": "", "igual_a": "",
         "descripcion": "", "prompt_imagen": "", "detalle": "medio", "cantidad": 0, "codigo": ""}
    p.update(extra)
    piezas.append(p)
    return p


def _techo(piezas, H):
    """Donde termina el cuerpo por arriba: la parte de abajo de la cubierta (o el alto, si no hay)."""
    tapas = [p for p in piezas if p["tipo"] == "cubierta" and p["z"] + p["alto"] >= H - 2]
    return min(p["z"] for p in tapas) if tapas else H


# ---------------- patas ----------------
def patas_medidas(plan, m):
    """Las patas a la vista miden lo medido en la imagen y el cuerpo se reparte entre ellas y el alto: todo lo que va en el
    cuerpo pasa de [patas del plan, alto] a [patas medidas, alto] (se conserva su orden y proporción), y lo que va bajo el
    cuerpo (una base metálica) sube con él. Va ANTES de aplicar_medicion, que después pone los tableros en sus alturas."""
    pt = (m or {}).get("patas") or {}
    zb = _n(pt.get("alto_cm"))
    if pt.get("tipo") != "patas" or zb < 3:
        return []
    piezas, H = plan["piezas"], plan["medidas"]["alto"]
    patas = [p for p in piezas if p["tipo"] == "pata" and p["z"] < 1]
    if not patas:
        return []
    hp = max(p["alto"] for p in patas)
    if abs(hp - zb) < 1.5 or hp >= H - 5 or zb >= H - 5:
        return []
    k = (H - zb) / (H - hp)
    for p in piezas:
        if p in patas:
            p["alto"] = round(zb, 2)
            continue
        z0, z1 = p["z"], p["z"] + p["alto"]
        if z0 >= hp - 0.6:
            if p["alto"] <= 3 or (p["tipo"] in ("tirador", "organica", "cilindro") and p.get("padre")) or p["tipo"] == "cilindro":
                c = zb + ((z0 + z1) / 2 - hp) * k            # lo chico (tableros, manillas) conserva su tamaño
                n0 = c - p["alto"] / 2
                if n0 + p["alto"] > H and z1 <= H + 0.1:
                    n0 = H - p["alto"]
                p["z"] = round(max(0.0, n0), 2)
            else:
                n0, n1 = zb + (z0 - hp) * k, zb + (z1 - hp) * k
                p["z"], p["alto"] = round(max(0.0, n0), 2), round(max(0.2, n1 - n0), 2)
        elif z1 <= hp + 0.6:
            p["z"] = round(z0 + (zb - hp), 2)
    return [f"Las patas miden {zb:g} cm (medido en la imagen; el plan decía {hp:g}): el cuerpo parte sobre ellas."]


# ---------------- frente por columnas ----------------
def columnas(plan, m):
    """El cuerpo va por columnas de alto completo, de izquierda a derecha: una división vertical entre columnas del piso al
    techo del cuerpo, ningún tablero que cruce de una columna a otra, cada puerta cubre su columna entera y cada columna
    abierta lleva las repisas que se vieron."""
    if not m or m.get("organizacion") != "columnas" or len(m.get("columnas") or []) < 2:
        return []
    piezas, med = plan["piezas"], plan["medidas"]
    A, F, H = med["ancho"], med["fondo"], med["alto"]
    cols = m["columnas"]
    pt = m.get("patas") or {}
    zb = _n(pt.get("alto_cm")) if pt.get("tipo") in ("patas", "zocalo") else 0.0
    techo = _techo(piezas, H)
    avisos = []
    tableros = [h for h in piezas if h["tipo"] in ("repisa", "panel") and h["alto"] <= 3 and h["ancho"] >= 8]
    piso = next((h for h in tableros if h["ancho"] >= A * 0.6 and abs(h["z"] + h["alto"] / 2 - (zb + 0.9)) < 3), None)
    z_in0 = (piso["z"] + piso["alto"]) if piso else zb
    ref = piso or (tableros[0] if tableros else None)
    y_in = ref["y"] if ref else 1.8
    f_in = ref["fondo"] if ref else max(5.0, F - 3.6)
    mat = (ref or {}).get("material") or ((plan.get("materiales") or [{}])[0].get("id") or "")
    bordes = [c["x1"] for c in cols[:-1]]

    # 1. lo horizontal que cruza de una columna a otra (salvo el piso y el techo del cuerpo) no va
    cruzan = [h["id"] for h in tableros if h is not piso and z_in0 + 3 < h["z"] + h["alto"] / 2 < techo - 3
              and any(h["x"] + 3 < b < h["x"] + h["ancho"] - 3 for b in bordes)]
    for i in _quitar(piezas, cruzan):
        avisos.append(f"Se quitó «{i}»: cruzaba de una columna a otra.")

    # 2. una división de alto completo en cada borde entre columnas (las que la IA puso en otro lugar no van)
    verticales = [v for v in piezas if v["tipo"] == "panel" and v["ancho"] <= 3 and v["alto"] > 8 and v["y"] < F / 2
                  and 3 < v["x"] < A - 3 and v["z"] + v["alto"] > z_in0 + 4]
    usadas, cambio = set(), False
    for b in bordes:
        cerca = [v for v in verticales if abs(v["x"] + v["ancho"] / 2 - b) < 6 and v["id"] not in usadas]
        if cerca:
            v = min(cerca, key=lambda q: abs(q["x"] + q["ancho"] / 2 - b))
            nuevo = (round(b - v["ancho"] / 2, 2), round(z_in0, 2), round(techo - z_in0, 2))
            cambio |= any(abs(a - b2) > 0.05 for a, b2 in zip((v["x"], v["z"], v["alto"]), nuevo))
            v["x"], v["z"], v["alto"] = nuevo
        else:
            v = _pieza(piezas, "division_columna", f"División entre columnas (x = {b:g} cm)", "panel",
                       b - 0.9, y_in, z_in0, 1.8, f_in, techo - z_in0, mat)
            cambio = True
        usadas.add(v["id"])
    sobran = [v["id"] for v in verticales if v["id"] not in usadas]
    for i in _quitar(piezas, sobran):
        avisos.append(f"Se quitó «{i}»: no calzaba con las columnas medidas.")
    if cambio or sobran:
        avisos.append(f"Frente por columnas: {len(cols)} columnas de alto completo, con divisiones en x = "
                      + ", ".join(f"{b:g}" for b in bordes) + " cm.")

    # 3. cada columna, con sus propios pisos de arriba a abajo (puerta de alto completo; o nicho, cajón y cajón): un tablero
    # entre piso y piso, las puertas y cajones de cada piso cubriéndolo, y nada que se abra en un piso abierto
    for i, c in enumerate(cols):
        avisos += _columna(piezas, plan, c, i, len(cols), zb, z_in0, techo, y_in, f_in, mat)
    return avisos


def _reubicar(piezas, q, x, z, ancho, alto):
    """Mueve un frente a su caja nueva y lo que cuelga de él (manillas, insertos) en la misma proporción."""
    ox, oz, oa, oh = q["x"], q["z"], q["ancho"], q["alto"]
    for h in [h for h in piezas if h.get("padre") == q["id"]]:
        if h.get("inserto") or h["tipo"] in ("panel", "vidrio", "codigo"):
            h["x"] = round(x + (h["x"] - ox) * ancho / max(oa, 0.1), 2)
            h["z"] = round(z + (h["z"] - oz) * alto / max(oh, 0.1), 2)
            h["ancho"] = round(h["ancho"] * ancho / max(oa, 0.1), 2)
            h["alto"] = round(h["alto"] * alto / max(oh, 0.1), 2)
        else:
            cx = x + (h["x"] + h["ancho"] / 2 - ox) * ancho / max(oa, 0.1)
            cz = z + (h["z"] + h["alto"] / 2 - oz) * alto / max(oh, 0.1)
            h["x"], h["z"] = round(cx - h["ancho"] / 2, 2), round(cz - h["alto"] / 2, 2)
    q["x"], q["z"], q["ancho"], q["alto"] = round(x, 2), round(z, 2), round(ancho, 2), round(alto, 2)


def _columna(piezas, plan, c, i, ncols, zb, z_in0, techo, y_in, f_in, mat):
    avisos = []
    F = plan["medidas"]["fondo"]
    lat0 = 1.8 if i == 0 else 0.9
    lat1 = 1.8 if i == ncols - 1 else 0.9
    xi0, xi1 = c["x0"] + lat0, c["x1"] - lat1                       # el interior de la columna
    xf0, xf1 = c["x0"] + (0.15 if i > 0 else 0), c["x1"] - (0.15 if i < ncols - 1 else 0)    # el frente
    subs = c.get("niveles") or []
    if not subs:
        return avisos

    def Z(f):
        return zb + (techo - zb) * f

    def en_columna(p):
        return c["x0"] <= p["x"] + p["ancho"] / 2 <= c["x1"]

    # tableros: uno en cada límite entre pisos de la columna (el más cercano se lleva ahí)
    tableros = [h for h in piezas if h["tipo"] in ("repisa", "panel") and h["alto"] <= 3 and h["ancho"] >= 5 and en_columna(h)
                and h["ancho"] <= c["x1"] - c["x0"] + 4 and z_in0 + 2 < h["z"] + h["alto"] / 2 < techo - 2 and h["y"] < F / 2]
    usados, cambios = set(), 0
    for s in subs[:-1]:                                                 # el límite de abajo de cada piso, salvo el último
        zf = Z(s["f0"])
        cerca = [h for h in tableros if h["id"] not in usados and abs(h["z"] + h["alto"] / 2 - zf) < 8]
        if cerca:
            h = min(cerca, key=lambda q: abs(q["z"] + q["alto"] / 2 - zf))
            nuevo = (round(xi0, 2), round(xi1 - xi0, 2), round(zf - h["alto"] / 2, 2))
            cambios += any(abs(a - b) > 0.05 for a, b in zip((h["x"], h["ancho"], h["z"]), nuevo))
            h["x"], h["ancho"], h["z"] = nuevo
            h["animar"], h["requiere"] = False, ""
        else:
            h = _pieza(piezas, f"tablero_col{i + 1}", f"Tablero de la columna {i + 1}", "repisa", xi0, y_in, zf - 0.9,
                       xi1 - xi0, f_in, 1.8, mat)
            cambios += 1
        usados.add(h["id"])
    # lo demás: en un piso abierto sobra (se vería); detrás de puertas o cajones es interior y queda en su columna
    sobran = []
    for h in [h for h in tableros if h["id"] not in usados]:
        zc = h["z"] + h["alto"] / 2
        s = next((s for s in subs if Z(s["f0"]) <= zc <= Z(s["f1"])), None)
        if s and s["contenido"] == "abierto":
            sobran.append(h["id"])
        elif abs(h["x"] - xi0 - 0.2) > 0.05 or abs(h["ancho"] - (xi1 - xi0 - 0.4)) > 0.05:
            h["x"], h["ancho"] = round(xi0 + 0.2, 2), round(xi1 - xi0 - 0.4, 2)
            cambios += 1
    _quitar(piezas, sobran)
    # frentes: cada piso de puertas o cajones, cubierto por los suyos lado a lado
    for k, s in enumerate(subs):
        lo = Z(s["f0"]) + (0.15 if k < len(subs) - 1 else 0)
        hi = Z(s["f1"]) - (0.15 if k > 0 else 0)
        aca = [q for q in piezas if q["tipo"] in ("puerta", "cajon") and q["y"] < 3 and en_columna(q)
               and Z(s["f0"]) - 0.5 <= q["z"] + q["alto"] / 2 <= Z(s["f1"]) + 0.5]
        if s["contenido"] == "abierto":
            if aca:
                _quitar(piezas, [q["id"] for q in aca])
                avisos.append(f"Columna {i + 1}: el piso abierto no lleva puerta ni cajón.")
            continue
        if s["contenido"] not in ("puertas", "cajones"):
            continue
        tipo = "puerta" if s["contenido"] == "puertas" else "cajon"
        otros = [q["id"] for q in aca if q["tipo"] != tipo]
        mios = sorted([q for q in aca if q["tipo"] == tipo], key=lambda q: q["x"])
        _quitar(piezas, otros)
        n = max(1, int(s.get("cantidad") or len(mios) or 1))
        if len(mios) > n:
            _quitar(piezas, [q["id"] for q in mios[n:]])
            mios = mios[:n]
        modelo = mios[0] if mios else next((q for q in piezas if q["tipo"] == tipo), None)
        while len(mios) < n:
            mios.append(_pieza(piezas, f"{tipo}_col{i + 1}", f"{'Puerta' if tipo == 'puerta' else 'Cajón'} de la columna {i + 1}",
                               tipo, xf0, 0, lo, 10, (modelo or {}).get("fondo", 1.8 if tipo == "puerta" else max(10.0, F - 4)),
                               10, (modelo or {}).get("material", mat), animar=bool((modelo or {}).get("animar", True))))
            cambios += 1
        paso = (xf1 - xf0) / n
        for j, q in enumerate(mios):
            x = xf0 + paso * j + (0.15 if j else 0)
            ancho = paso - (0.15 if j else 0) - (0.15 if j < n - 1 else 0)
            if any(abs(a - b) > 0.05 for a, b in zip((q["x"], q["z"], q["ancho"], q["alto"]), (x, lo, ancho, hi - lo))):
                _reubicar(piezas, q, x, lo, ancho, hi - lo)
                cambios += 1
            if tipo == "puerta" and q.get("animar"):
                q["bisagra"] = ("derecha" if i == ncols - 1 else "izquierda") if n == 1 else ("izquierda" if j < n / 2 else "derecha")
        if tipo == "puerta":     # lo que se saca detrás de estas puertas las necesita abiertas
            for r in [r for r in piezas if r["tipo"] in ("repisa", "rejilla") and r.get("animar") and en_columna(r)
                      and lo <= r["z"] <= hi]:
                r["requiere"] = mios[0]["id"]
    if cambios:
        resumen = " + ".join(f"{s['contenido']}{' ×' + str(s['cantidad']) if s.get('cantidad', 0) > 1 else ''}" for s in subs)
        avisos.append(f"Columna {i + 1} (x {c['x0']:g} a {c['x1']:g} cm): {resumen}, como se midió.")
    return avisos


# ---------------- cubierta ----------------
def cubierta(piezas, H, maximo=4.5, queda=3.0):
    avisos = []
    for c in [p for p in piezas if p["tipo"] == "cubierta" and not p.get("forma")]:
        arriba = c["z"] + c["alto"]
        if c["alto"] <= maximo or arriba < H - 2:
            continue
        viejo, nuevo = c["z"], arriba - queda
        c["z"], c["alto"] = round(nuevo, 2), queda
        # lo vertical que llegaba hasta la cubierta sube hasta ella
        for p in piezas:
            if p is not c and p["tipo"] in ("panel", "carcasa", "pata") and p["alto"] > 8 and abs(p["z"] + p["alto"] - viejo) < 1.5:
                p["alto"] = round(nuevo - p["z"], 2)
        # el frente entre el cuerpo y la cubierta: un riel (los rieles finos que la IA puso ahí no van)
        finos = [p["id"] for p in piezas if p["tipo"] == "panel" and p["y"] < 2 and p["fondo"] <= 3 and not p.get("padre")
                 and p["z"] >= viejo - 1 and p["z"] + p["alto"] <= nuevo + 1]
        _quitar(piezas, finos)
        if nuevo - viejo >= 1:
            _pieza(piezas, "riel_cubierta", "Riel bajo la cubierta", "panel", c["x"], 0, viejo, c["ancho"], 1.8,
                   nuevo - viejo, c["material"])
        avisos.append(f"La cubierta medía {arriba - viejo:g} cm de grueso: queda de {queda:g} cm con un riel de "
                      f"{nuevo - viejo:.1f} cm debajo.")
    return avisos


# ---------------- piezas que se superponen ----------------
FIJAS = ("panel", "pata", "carcasa", "cubierta", "repisa")


def _dentro(a, b, tol=0.05):
    return all(b[k] - tol <= a[k] and a[k] + a[d] <= b[k] + b[d] + tol for k, d in (("x", "ancho"), ("y", "fondo"), ("z", "alto")))


def superpuestas(piezas):
    """Dos piezas en el mismo lugar se ven mal: con caras en el mismo plano, Cycles las pinta negras y el visor las hace
    parpadear (el poste trasero del Argés iba dentro del delantero, que la IA hizo de todo el fondo; el costado del arrimo
    se metía en la cubierta). Una pieza fija tapada entera por otra no va, y lo vertical termina bajo la cubierta."""
    avisos = []
    con_hijos = {p.get("padre") for p in piezas} | {p.get("requiere") for p in piezas}
    fijas = [p for p in piezas if p["tipo"] in FIJAS and not p.get("animar") and not p.get("padre") and not p.get("codigo")]
    # una carcasa es hueca: lo que va adentro (divisiones, repisas) no está tapado aunque su caja lo contenga (así se
    # quitaron las divisiones del buffet Moscú el 27-11)
    # y un aro de pletina (forma "marco") también es hueco: abraza el mueble, no lo tapa
    macizas = [b for b in fijas if b["tipo"] != "carcasa" and b.get("forma") != "marco"]
    tapadas = [a["id"] for a in fijas if a["id"] not in con_hijos and a["tipo"] != "carcasa"
               and any(b is not a and _dentro(a, b) and (b["ancho"] * b["fondo"] * b["alto"] > a["ancho"] * a["fondo"] * a["alto"] or b["id"] < a["id"])
                       for b in macizas)]
    for i in _quitar(piezas, tapadas):
        avisos.append(f"Se quitó «{i}»: quedaba dentro de otra pieza.")
    for c in [p for p in piezas if p["tipo"] == "cubierta"]:
        for p in piezas:
            if (p is c or p["tipo"] not in ("panel", "pata", "carcasa") or p.get("animar") or p["alto"] <= 8
                    or p.get("forma") == "marco"):          # el aro pasa por encima de la cubierta, a propósito
                continue
            arriba = p["z"] + p["alto"]
            cruza = (min(p["x"] + p["ancho"], c["x"] + c["ancho"]) - max(p["x"], c["x"]) > 0.1
                     and min(p["y"] + p["fondo"], c["y"] + c["fondo"]) - max(p["y"], c["y"]) > 0.1)
            if cruza and p["z"] < c["z"] - 1 and arriba > c["z"] + 0.05:
                p["alto"] = round(c["z"] - p["z"], 2)
                avisos.append(f"«{p['nombre']}» termina bajo la cubierta (se metía en ella).")
    return avisos


# ---------------- mueble de marco ----------------
def tableros_en_perfil(plan):
    """Un tablero ancho (repisa, panel, cubierta) que cae donde la imagen limpia muestra el fondo (una franja abierta del
    perfil medido por píxeles) está mal ubicado: se corre a la franja llena más cercana, pegado a su borde (el mueble TV
    de FurniMesh: la IA puso la repisa de abajo en el piso y en la imagen hay 9 cm de aire bajo ella)."""
    perfil = plan.get("perfil") or []
    llenas = [b for b in perfil if b["tipo"] == "lleno"]
    if not llenas:
        return []
    A = plan["medidas"]["ancho"]
    avisos = []
    for t in plan["piezas"]:
        if t["tipo"] not in ("repisa", "panel", "cubierta") or t.get("padre") or t["ancho"] < 0.6 * A or t["alto"] > 6:
            continue
        z0, z1 = t["z"], t["z"] + t["alto"]
        dentro = sum(max(0.0, min(z1, b["z1"]) - max(z0, b["z0"])) for b in perfil if b["tipo"] == "abierto")
        if dentro < 0.6 * t["alto"]:
            continue
        b = min(llenas, key=lambda b: min(abs(b["z0"] - z1), abs(b["z1"] - z0)))
        nuevo = b["z0"] if z1 <= b["z0"] + 0.01 else round(b["z1"] - t["alto"], 2)
        if abs(nuevo - t["z"]) > 0.05:
            avisos.append(f"«{t['nombre']}» estaba donde la imagen muestra el fondo (z {t['z']:g}); va a z {nuevo:g}.")
            t["z"] = nuevo
    # una franja llena sin frentes y con UN solo tablero horizontal es ese tablero: va desde abajo de la franja y con el
    # grosor de su frente, sin la cara de arriba que se ve por la perspectiva (el mueble TV de FurniMesh: la IA lo hizo
    # de 9,8 cm, o de 1,8 cm pegado arriba a 18,2 cm; su frente, medido en la esquina, son 4,2 cm a 9,3 del piso)
    horizontal = lambda t: (t["tipo"] in ("repisa", "panel") and not t.get("padre") and t["ancho"] >= 0.6 * A
                            and t["fondo"] > t["alto"])
    for b in llenas:
        cruza = lambda t: min(t["z"] + t["alto"], b["z1"]) - max(t["z"], b["z0"]) > 0.3
        tableros = [t for t in plan["piezas"] if horizontal(t) and cruza(t)]
        frentes = [t for t in plan["piezas"] if t["tipo"] in ("cajon", "puerta", "carcasa") and cruza(t)]
        if len(tableros) != 1 or frentes:
            continue
        t = tableros[0]
        grueso = round(b["z1"] - b["z0"] - (b.get("cara_arriba") or 0), 2)
        if grueso >= 1.5 and (abs(grueso - t["alto"]) > 0.05 or abs(t["z"] - b["z0"]) > 0.05):
            avisos.append(f"«{t['nombre']}»: va de z {b['z0']:g} con {grueso:g} cm de grosor, el de su frente en la imagen"
                          + (f" (los {b['cara_arriba']:g} cm de más arriba son su cubierta vista desde un poco más alto)."
                             if b.get("cara_arriba") else "."))
            t["z"], t["alto"] = b["z0"], grueso
    return avisos


def paredes_repetidas(piezas):
    """Una carcasa ya trae costados, piso, techo y fondo: un panel suelto en el mismo lugar que una de sus paredes la
    repite (sus caras quedan en el mismo plano y parpadean, y un piso de más asoma bajo el cuerpo). El mueble TV de
    FurniMesh, 27-11: la IA puso la carcasa del cuerpo y además sus dos costados, su fondo y su piso aparte."""
    avisos, quitar = [], []
    for c in [p for p in piezas if p["tipo"] == "carcasa"]:
        e = _n(c.get("espesor")) or 1.8
        x0, x1, y0, y1, z0, z1 = c["x"], c["x"] + c["ancho"], c["y"], c["y"] + c["fondo"], c["z"], c["z"] + c["alto"]
        losas = [((x0 - 0.5, x0 + e + 0.5), (y0 - 1, y1 + 1), (z0 - 1, z1 + 1)),        # costado izquierdo
                 ((x1 - e - 0.5, x1 + 0.5), (y0 - 1, y1 + 1), (z0 - 1, z1 + 1)),        # costado derecho
                 ((x0 - 1, x1 + 1), (y0 - 1, y1 + 1), (z0 - 1, z0 + e + 1)),            # piso
                 ((x0 - 1, x1 + 1), (y0 - 1, y1 + 1), (z1 - e - 1, z1 + 1)),            # techo
                 ((x0 - 1, x1 + 1), (y1 - e - 0.5, y1 + 0.5), (z0 - 1, z1 + 1))]        # fondo
        for p in piezas:
            if p is c or p["tipo"] not in ("panel", "repisa") or p.get("padre") or p.get("animar"):
                continue
            caja = ((p["x"], p["x"] + p["ancho"]), (p["y"], p["y"] + p["fondo"]), (p["z"], p["z"] + p["alto"]))
            for losa in losas:
                if all(lo - 0.01 <= a and b <= hi + 0.01 for (a, b), (lo, hi) in zip(caja, losa)):
                    quitar.append(p["id"])
                    avisos.append(f"Se quitó «{p['nombre']}»: repetía una pared de «{c['nombre']}».")
                    break
    _quitar(piezas, quitar)
    return avisos


def pegados_al_aro(piezas):
    """Lo que se ve del aro por detrás, entre los tableros (su tramo de atrás en perspectiva), la IA lo dibuja a veces
    como un apoyo aparte del mismo metal, unos centímetros al lado del aro. Una pieza fija angosta del material de un aro
    y a menos de 12 cm de él no va."""
    aros = [p for p in piezas if p["tipo"] == "pata" and p.get("forma") == "marco"]
    quitar = []
    for p in piezas:
        if p in aros or p.get("padre") or p.get("animar") or p["tipo"] not in ("panel", "pata", "cilindro"):
            continue
        if p["ancho"] > 6 or p["fondo"] > 6:
            continue
        cx = p["x"] + p["ancho"] / 2
        if any(a.get("material") == p.get("material") and abs(cx - (a["x"] + a["ancho"] / 2)) < 12 for a in aros):
            quitar.append(p["id"])
    _quitar(piezas, quitar)
    return [f"Se quitó «{i}»: era el tramo de atrás de un aro visto en perspectiva." for i in quitar]


def _meter_frentes(piezas, b, dentro, espesor, junta):
    """Los frentes van dentro de la caja b: entre sus paredes, con la misma junta a cada lado; los de una misma franja se
    reparten el ancho de adentro en la proporción que tenían. Un cajón no es más hondo que la caja."""
    x0, x1 = b["x"] + espesor + junta, b["x"] + b["ancho"] - espesor - junta
    z0, z1 = b["z"] + espesor + junta, b["z"] + b["alto"] - espesor - junta
    filas = {}
    for f in sorted(dentro, key=lambda f: f["x"]):
        filas.setdefault(round(f["z"] + f["alto"] / 2), []).append(f)
    for fila in filas.values():
        util = x1 - x0 - junta * (len(fila) - 1)
        total = sum(f["ancho"] for f in fila)
        x = x0
        for f in fila:
            na = f["ancho"] * util / total
            fz0, fz1 = max(f["z"], z0), min(f["z"] + f["alto"], z1)
            _reubicar(piezas, f, x, fz0, max(na, 1), max(fz1 - fz0, 1))
            if f["tipo"] == "cajon":
                f["fondo"] = round(min(f["fondo"], b["y"] + b["fondo"] - espesor - 0.5 - f["y"]), 2)
            x += na + junta


def cuerpo_hueco(piezas, espesor=1.8, junta=0.3):
    """Un bloque macizo (panel grueso en las tres medidas) con cajones o puertas metidos en él es el cuerpo que los
    guarda: pasa a ser una carcasa hueca, abierta al frente, y sus frentes quedan dentro, con la misma junta a cada lado.
    Así se ve el marco de madera alrededor de los cajones, y al abrirlos hay espacio detrás (el mueble TV de FurniMesh,
    27-11: la IA hizo el cuerpo de 200 × 47 × 22 cm macizo y los cajones encima de él).
    Lo mismo con una carcasa abierta al ras del frente (y = 0) cuyos frentes tapan sus paredes: van dentro (en la otra
    vuelta del mismo mueble la IA puso los cajones por delante de la caja, tapando sus cantos). Una carcasa que empieza
    detrás de las puertas (y >= 1,5) es un mueble de puertas sobrepuestas y no se toca."""
    avisos = []
    frentes = [f for f in piezas if f["tipo"] in ("cajon", "puerta") and f["y"] < 3 and not f.get("padre")]
    for b in [q for q in piezas if not q.get("padre") and not q.get("animar")
              and ((q["tipo"] == "panel" and min(q["ancho"], q["fondo"], q["alto"]) > 6) or (q["tipo"] == "carcasa" and q["y"] < 1))]:
        dentro = [f for f in frentes if b["x"] - 0.1 <= f["x"] + f["ancho"] / 2 <= b["x"] + b["ancho"] + 0.1
                  and b["z"] - 0.1 <= f["z"] + f["alto"] / 2 <= b["z"] + b["alto"] + 0.1]
        if not dentro:
            continue
        if b["tipo"] == "panel":
            b["tipo"], b["espesor"] = "carcasa", espesor
            _meter_frentes(piezas, b, dentro, espesor, junta)
            avisos.append(f"«{b['nombre']}» era un bloque macizo con {len(dentro)} frente(s) metidos en él: pasa a ser una "
                          f"caja hueca de {espesor:g} cm y los frentes van dentro, con {junta:g} cm de junta.")
            continue
        e = _n(b.get("espesor")) or espesor
        tapan = [f for f in dentro if f["x"] < b["x"] + e - 0.05 or f["x"] + f["ancho"] > b["x"] + b["ancho"] - e + 0.05
                 or f["z"] < b["z"] + e - 0.05 or f["z"] + f["alto"] > b["z"] + b["alto"] - e + 0.05]
        if tapan:
            _meter_frentes(piezas, b, dentro, e, junta)
            avisos.append(f"Los frentes de «{b['nombre']}» tapaban sus cantos: van dentro de la caja, con {junta:g} cm de junta.")
    return avisos


def frentes_centrados(piezas, junta=0.3):
    """Un cajón o una puerta entre dos tableros (o dentro de su carcasa) queda con la misma junta arriba y abajo. El mueble
    TV de FurniMesh salió con 0,9 cm de aire bajo los cajones y 0 sobre ellos: la sombra gruesa de abajo hace ver el
    cajón descuadrado, corrido hacia arriba en un hueco que le queda grande (Iga, 27-11). Solo se toca un frente que está
    solo en su espacio (no una pila de cajones) y que no queda a más de 4 cm de llenarlo (una ranura a propósito)."""
    frentes = [f for f in piezas if f["tipo"] in ("cajon", "puerta") and f["y"] < 3 and not f.get("padre")
               and f.get("forma") != "verdulero"]
    avisos = []
    for f in frentes:
        fx0, fx1 = f["x"], f["x"] + f["ancho"]
        enx = lambda q: min(fx1, q["x"] + q["ancho"]) - max(fx0, q["x"]) >= 0.5 * f["ancho"]
        caras = []                    # (abajo de la cara, arriba de la cara) de cada tablero que lo encierra
        for q in piezas:
            if q is f or q.get("padre") or not enx(q) or q["y"] > 3:
                continue
            if q["tipo"] in ("repisa", "panel", "cubierta") and q["alto"] <= 6 and q["ancho"] >= 5:
                caras.append((q["z"], q["z"] + q["alto"]))
            elif q["tipo"] == "carcasa" and q["z"] <= f["z"] + 0.6 and q["z"] + q["alto"] >= f["z"] + f["alto"] - 0.6:
                e = _n(q.get("espesor")) or 1.8
                caras += [(q["z"], q["z"] + e), (q["z"] + q["alto"] - e, q["z"] + q["alto"])]
        abajo = [arr for ab, arr in caras if arr <= f["z"] + 0.6]
        arriba = [ab for ab, arr in caras if ab >= f["z"] + f["alto"] - 0.6]
        if not abajo or not arriba:
            continue
        z0, z1 = max(abajo), min(arriba)
        espacio = z1 - z0
        # solo un frente metido en su hueco; uno sobrepuesto (tapa el canto del tablero) se deja como está
        if espacio <= 2 * junta + 1 or not (0 <= espacio - f["alto"] <= 4) or f["z"] < z0 - 0.05 or f["z"] + f["alto"] > z1 + 0.05:
            continue
        otros = [g for g in frentes if g is not f and enx(g) and g["z"] < z1 - 0.1 and g["z"] + g["alto"] > z0 + 0.1]
        if otros:
            continue
        nz, na = round(z0 + junta, 2), round(espacio - 2 * junta, 2)
        if abs(nz - f["z"]) > 0.1 or abs(na - f["alto"]) > 0.1:
            avisos.append(f"«{f['nombre']}» queda centrado en su espacio, con {junta:g} cm de junta arriba y abajo "
                          f"(tenía {f['z'] - z0:.1f} abajo y {z1 - f['z'] - f['alto']:.1f} arriba).")
            _reubicar(piezas, f, f["x"], nz, f["ancho"], na)
    return avisos


def manillas_repartidas(piezas):
    """Un frente con varias manillas en fila (un cajón largo con dos) las lleva repartidas parejo: cada una al centro de
    su parte del ancho (con dos, a un cuarto y a tres cuartos). La IA las dejó corridas hacia un lado (27-11)."""
    avisos = []
    for f in [q for q in piezas if q["tipo"] in ("cajon", "puerta") and not q.get("padre")]:
        hijos = sorted([h for h in piezas if h.get("padre") == f["id"] and h["tipo"] == "tirador"], key=lambda h: h["x"])
        if len(hijos) < 2 or any(abs((h["z"] + h["alto"] / 2) - (hijos[0]["z"] + hijos[0]["alto"] / 2)) > 2 for h in hijos):
            continue
        k, movidas = len(hijos), 0
        for i, h in enumerate(hijos):
            cx = f["x"] + f["ancho"] * (i + 0.5) / k
            nx = round(cx - h["ancho"] / 2, 2)
            if abs(nx - h["x"]) > 0.05:
                h["x"] = nx
                movidas += 1
        if movidas:
            avisos.append(f"Las {k} manillas de «{f['nombre']}» quedan repartidas parejo en su frente.")
    return avisos


def aros(piezas):
    """Un aro de pletina (pata forma "marco") abraza el mueble por fuera: arranca en el piso y su barra de arriba pasa
    POR ENCIMA de lo que cruza, y por delante y por detrás de ello (al ras, sus caras quedaban en el mismo plano que la
    cubierta y se veían negras, 27-11)."""
    avisos = []
    for a in [p for p in piezas if p["tipo"] == "pata" and p.get("forma") == "marco"]:
        e = min(max(_n(a.get("espesor")) or 1.5, 0.6), 4.0)
        cruza = [q for q in piezas if q is not a and q.get("forma") != "marco" and not q.get("padre")
                 and q["x"] < a["x"] + a["ancho"] - 0.1 and q["x"] + q["ancho"] > a["x"] + 0.1]
        if not cruza:
            continue
        arriba = max(q["z"] + q["alto"] for q in cruza)
        y0, y1 = min(q["y"] for q in cruza), max(q["y"] + q["fondo"] for q in cruza)
        z0 = 0.0 if a["z"] < 3 else a["z"]
        z1 = max(a["z"] + a["alto"], arriba + e)
        ny0, ny1 = min(a["y"], y0 - e), max(a["y"] + a["fondo"], y1 + e)
        nuevo = (round(z0, 2), round(z1 - z0, 2), round(ny0, 2), round(ny1 - ny0, 2))
        if nuevo != (a["z"], a["alto"], a["y"], a["fondo"]):
            a["z"], a["alto"], a["y"], a["fondo"] = nuevo
            avisos.append(f"«{a['nombre']}» abraza el mueble por fuera: pasa por encima de la cubierta y por delante y atrás.")
    return avisos


def cuerpo_para_cajones(plan, m):
    """Una franja medida de cajones o puertas sin un cuerpo que la encierre (ni carcasa ni tablero encima) son frentes
    sueltos: la IA hizo los 3 cajones del mueble TV como bloques, sin la caja que se ve alrededor en la foto (27-11).
    Se le pone un bloque del ancho de los frentes y del alto de la franja, del material de los frentes; cuerpo_hueco lo
    vuelve caja y mete los frentes dentro."""
    if not m or m.get("organizacion") != "niveles":
        return []
    piezas, avisos = plan["piezas"], []
    for n in m.get("niveles") or []:
        tipo = {"cajones": "cajon", "puertas": "puerta"}.get(n.get("contenido"))
        if not tipo:
            continue
        aca = [q for q in piezas if q["tipo"] == tipo and q["y"] < 3 and not q.get("padre")
               and n["z0"] - 1 < q["z"] + q["alto"] / 2 < n["z1"] + 1]
        if not aca:
            continue
        x0, x1 = min(q["x"] for q in aca), max(q["x"] + q["ancho"] for q in aca)
        arriba = max(q["z"] + q["alto"] for q in aca)
        con_caja = any(c["tipo"] == "carcasa" and c["x"] <= x0 + 1 and c["x"] + c["ancho"] >= x1 - 1
                       and c["z"] <= n["z0"] + 1 and c["z"] + c["alto"] >= arriba - 1 for c in piezas)
        con_tapa = any(t["tipo"] in ("cubierta", "panel", "repisa") and not t.get("padre") and t["alto"] <= 6
                       and t["ancho"] >= 0.5 * (x1 - x0) and abs(t["z"] - arriba) < 1.5 for t in piezas)
        if con_caja or con_tapa:
            continue
        piezas.append({"id": f"cuerpo_nivel_{n['nivel']}", "nombre": f"Cuerpo de los {n['contenido']}", "tipo": "panel",
                       "x": round(x0, 2), "y": 0.0, "z": n["z0"], "ancho": round(x1 - x0, 2),
                       "fondo": plan["medidas"]["fondo"], "alto": round(n["z1"] - n["z0"], 2), "material": aca[0].get("material")})
        avisos.append(f"Los {n['contenido']} del nivel {n['nivel']} no tenían un cuerpo que los encierre: se les pone su caja.")
    return avisos


def juntas_medidas(piezas, m):
    """En una franja medida de cajones o puertas, si el plan trae más frentes que los medidos, se juntan los vecinos cuya
    unión no calza con ninguna junta medida (a 4 cm), y el frente unido se queda con las manillas de los dos (el mueble
    TV de FurniMesh: el cajón del centro es uno largo con 2 manillas y la IA lo partió en dos; Iga, 27-11)."""
    if not m or m.get("organizacion") != "niveles":
        return []
    avisos = []
    for n in m.get("niveles") or []:
        tipo = {"cajones": "cajon", "puertas": "puerta"}.get(n.get("contenido"))
        cantidad = int(n.get("cantidad") or 0)
        if not tipo or cantidad < 1:
            continue
        aca = sorted([q for q in piezas if q["tipo"] == tipo and q["y"] < 3 and not q.get("padre")
                      and n["z0"] - 1 < q["z"] + q["alto"] / 2 < n["z1"] + 1], key=lambda q: q["x"])
        juntas = n.get("divisiones_x") or []
        # una junta medida a menos de 6 cm de un aro o soporte que cruza el frente va detrás de él (se midió en 50 y el aro
        # está centrado en 54: la junta asomaba a su lado)
        soportes = [q for q in piezas if q["tipo"] in ("pata", "panel") and not q.get("padre")
                    and q["y"] < 0 and q["ancho"] <= 8 and q["z"] < n["z0"] + 1 and q["z"] + q["alto"] > n["z1"] - 1]
        cruzan = [q["x"] + q["ancho"] / 2 for q in soportes]
        juntas = [min(cruzan, key=lambda c: abs(c - j)) if cruzan and min(abs(c - j) for c in cruzan) < 6 else j for j in juntas]
        # un frente de menos de 8 cm no es un cajón ni una puerta (salió uno de 4 cm cuando la ficha decía 4 cajones y
        # eran 3): se une al vecino más angosto, y la junta que lo creó no cuenta
        while len(aca) > 1:
            angosto = next((q for q in aca if q["ancho"] < 8), None)
            if not angosto:
                break
            k = aca.index(angosto)
            vecinos = [aca[j] for j in (k - 1, k + 1) if 0 <= j < len(aca)]
            v = min(vecinos, key=lambda q: q["ancho"])
            sobra, queda = angosto, v
            x0, x1 = min(v["x"], angosto["x"]), max(v["x"] + v["ancho"], angosto["x"] + angosto["ancho"])
            # lo que colgaba del frente angosto (una manilla de 2 cm) no va: era parte del mismo error
            piezas[:] = [h for h in piezas if h.get("padre") != sobra["id"] and h is not sobra]
            _reubicar(piezas, queda, x0, queda["z"], x1 - x0, queda["alto"])
            aca.remove(sobra)
            juntas = [j for j in juntas if not x0 + 1 < j < x1 - 1]
            avisos.append(f"«{sobra['nombre']}» medía {sobra['ancho']:g} cm: no es un frente, va con «{queda['nombre']}».")
        i = 0
        while len(aca) > cantidad and i < len(aca) - 1:
            a, b = aca[i], aca[i + 1]
            union = (a["x"] + a["ancho"] + b["x"]) / 2
            if any(abs(union - j) < 4 for j in juntas):
                i += 1
                continue
            for h in piezas:
                if h.get("padre") == b["id"]:
                    h["padre"] = a["id"]
            for q in piezas:
                if q.get("requiere") == b["id"]:
                    q["requiere"] = a["id"]
            a["ancho"] = round(b["x"] + b["ancho"] - a["x"], 2)
            piezas.remove(b)
            aca.pop(i + 1)
            avisos.append(f"«{a['nombre']}» y «{b['nombre']}» son un solo {'cajón' if tipo == 'cajon' else 'frente'}: "
                          f"la medición no ve junta entre ellos (queda con sus manillas).")
        # cada unión entre frentes va en la junta medida más cercana (a 6 cm), con 0,3 cm de junta. Si en esa unión hay un
        # aro o soporte que cruza el frente, los frentes terminan ANTES de él y detrás va una división fija de madera:
        # si no, al abrir los cajones atraviesan el aro (Iga, 27-11, con el mueble TV abierto en Jarvis)
        if len(aca) == cantidad:
            for a, b in zip(aca, aca[1:]):
                union = (a["x"] + a["ancho"] + b["x"]) / 2
                fin_b = b["x"] + b["ancho"]
                c = min(soportes, key=lambda q: abs(q["x"] + q["ancho"] / 2 - union)) if soportes else None
                if c is not None and abs(c["x"] + c["ancho"] / 2 - union) < 6:
                    x0, x1 = c["x"] - 0.3, c["x"] + c["ancho"] + 0.3
                    if abs(a["x"] + a["ancho"] - x0) > 0.05 or abs(b["x"] - x1) > 0.05:
                        _reubicar(piezas, a, a["x"], a["z"], x0 - a["x"], a["alto"])
                        _reubicar(piezas, b, x1, b["z"], fin_b - x1, b["alto"])
                        avisos.append(f"«{a['nombre']}» y «{b['nombre']}» terminan antes de «{c['nombre']}»: al abrirse no lo "
                                      "atraviesan.")
                    avisos += _division_tras(piezas, c, a)
                    continue
                j = min(juntas, key=lambda x: abs(x - union)) if juntas else None
                if j is None or not 0.1 < abs(j - union) < 6:
                    continue
                _reubicar(piezas, a, a["x"], a["z"], j - 0.15 - a["x"], a["alto"])
                _reubicar(piezas, b, j + 0.15, b["z"], fin_b - j - 0.15, b["alto"])
                avisos.append(f"La junta entre «{a['nombre']}» y «{b['nombre']}» va en x = {j:g} cm, donde se midió.")
    return avisos


def _division_tras(piezas, c, frente):
    """La división fija de madera detrás de un aro o soporte que cruza el frente, entre los dos frentes que separa: del
    ancho del soporte, de la caja de adentro hacia atrás (o del alto y el fondo de los frentes, si no hay caja)."""
    caja = next((q for q in piezas if q["tipo"] == "carcasa" and q["x"] <= c["x"] and q["x"] + q["ancho"] >= c["x"] + c["ancho"]
                 and q["z"] <= frente["z"] + 0.5 and q["z"] + q["alto"] >= frente["z"] + frente["alto"] - 0.5), None)
    if caja:
        e = _n(caja.get("espesor")) or 1.8
        z0, z1, y1, mat = caja["z"] + e, caja["z"] + caja["alto"] - e, caja["y"] + caja["fondo"] - e, caja.get("material")
    else:
        z0, z1, y1, mat = frente["z"], frente["z"] + frente["alto"], frente["y"] + frente["fondo"], frente.get("material")
    i = f"division_tras_{c['id']}"
    nueva = {"x": round(c["x"], 2), "y": 0.0, "z": round(z0, 2), "ancho": round(c["ancho"], 2), "fondo": round(y1, 2),
             "alto": round(z1 - z0, 2)}
    d = next((q for q in piezas if q["id"] == i), None)
    if d and all(abs(d[k] - v) < 0.05 for k, v in nueva.items()):
        return []
    if d:
        d.update(nueva)
        return []
    piezas.append({"id": i, "nombre": f"División detrás de «{c['nombre']}»", "tipo": "panel", "material": mat, **nueva})
    return [f"Detrás de «{c['nombre']}» va una división fija de madera, entre los frentes."]


def huecos_en_frentes(piezas, m):
    """En una franja medida de cajones o de puertas, los frentes cubren todo su ancho: si entre dos quedó un hueco que
    nada tapa (el mueble TV de FurniMesh: la medición tomó las pletinas de bronce por divisiones y la IA dejó 4 cm sin
    cajón), se reparten de nuevo entre el primero y el último, en la proporción que tenían. Lo que va por delante
    (una pletina, y < 0) no cuenta como tapa."""
    if not m or m.get("organizacion") != "niveles":
        return []
    avisos = []
    for n in m.get("niveles") or []:
        tipo = {"cajones": "cajon", "puertas": "puerta"}.get(n.get("contenido"))
        if not tipo:
            continue
        aca = sorted([q for q in piezas if q["tipo"] == tipo and q["y"] < 3 and not q.get("padre")
                      and n["z0"] - 1 < q["z"] + q["alto"] / 2 < n["z1"] + 1], key=lambda q: q["x"])
        if len(aca) < 2:
            continue
        huecos = []
        for a, b in zip(aca, aca[1:]):
            x0, x1 = a["x"] + a["ancho"], b["x"]
            if x1 - x0 <= 1.5:
                continue
            tapa = [q for q in piezas if q not in aca and 0 <= q["y"] < 3 and q["x"] < x1 - 0.5 and q["x"] + q["ancho"] > x0 + 0.5
                    and min(q["z"] + q["alto"], n["z1"]) - max(q["z"], n["z0"]) >= (n["z1"] - n["z0"]) / 2]
            if not tapa:
                huecos.append(round(x1 - x0, 1))
        if not huecos:
            continue
        x0, x1, junta = aca[0]["x"], aca[-1]["x"] + aca[-1]["ancho"], 0.3
        total = sum(q["ancho"] for q in aca)
        util = x1 - x0 - junta * (len(aca) - 1)
        x = x0
        for q in aca:
            ancho = q["ancho"] * util / total
            _reubicar(piezas, q, x, q["z"], ancho, q["alto"])
            x += ancho + junta
        avisos.append(f"Nivel {n['nivel']}: quedaban huecos sin {'cajón' if tipo == 'cajon' else 'puerta'} "
                      f"({', '.join(f'{h:g}' for h in huecos)} cm); los {len(aca)} frentes se reparten el ancho completo.")
    return avisos


def sin_costados(piezas, m, A, H):
    """Con soportes hacia adentro (dos marcos de bronce que cruzan el frente, el mueble TV de FurniMesh, 27-11) el cuerpo
    no tiene costados hasta el piso: se quitan los verticales de alto casi completo en los extremos (costados, postes o
    patas de esquina que la IA puso por costumbre). Un costado que solo encierra un nivel (el de los cajones) se queda."""
    pt = (m or {}).get("patas") or {}
    if pt.get("tipo") != "soportes":
        return []
    avisos = []
    for p in list(piezas):
        extremo = p["x"] <= 1.0 or p["x"] + p["ancho"] >= A - 1.0
        vertical = p["ancho"] <= 6 and p["alto"] >= 0.6 * H and p["z"] < 3
        if extremo and vertical and p["tipo"] in ("pata", "panel") and not p.get("padre"):
            piezas.remove(p)
            avisos.append(f"Se quitó «{p['nombre']}»: el mueble va sobre soportes hacia adentro, sin costados hasta el piso.")
    return avisos


def postes(piezas, m, A, H):
    pt = (m or {}).get("patas") or {}
    if not pt.get("postes"):
        return []
    patas = [p for p in piezas if p["tipo"] == "pata" and p["z"] < 1 and p.get("forma") in ("", "cuadrada")]
    frente = [p for p in patas if p["y"] < 5]
    izq = [p for p in frente if p["x"] + p["ancho"] / 2 < A / 2]
    der = [p for p in frente if p["x"] + p["ancho"] / 2 >= A / 2]
    if not izq or not der:
        return []
    techo = _techo(piezas, H)
    subieron = sum(1 for p in patas if abs(p["alto"] - (techo - p["z"])) > 0.05)
    for p in patas:
        p["alto"], p["forma"] = round(techo - p["z"], 2), "cuadrada"
    costados = 0
    x_in0 = max(p["x"] + p["ancho"] for p in izq) + 0.15
    x_in1 = min(p["x"] for p in der) - 0.15
    # los costados van entre el poste de adelante y el de atrás (encima de ellos, con la cara afuera en el mismo plano,
    # se ven negros en el render y parpadean en el visor)
    atras = [p for p in patas if p not in frente]
    for s in [q for q in piezas if q["tipo"] == "panel" and q["ancho"] <= 6 and q["alto"] > 20 and not q.get("padre")
              and (q["x"] < x_in0 or q["x"] + q["ancho"] > x_in1)]:
        lado = [p for p in patas if abs((p["x"] + p["ancho"] / 2) - (s["x"] + s["ancho"] / 2)) < 6]
        y0 = max([s["y"]] + [p["y"] + p["fondo"] for p in lado if p in frente and p["fondo"] < s["fondo"]])
        y1 = min([s["y"] + s["fondo"]] + [p["y"] for p in lado if p in atras and p["y"] > s["y"]])
        if y1 - y0 > 2 and (y0 > s["y"] + 0.05 or y1 < s["y"] + s["fondo"] - 0.05):
            s["y"], s["fondo"] = round(y0, 2), round(y1 - y0, 2)
            costados += 1
    # un lado sin costado (la IA puso solo los postes): se ve a través del mueble; va uno entre los postes, un poco adentro
    tableros = [h for h in piezas if h["tipo"] in ("panel", "repisa") and h["alto"] <= 3 and h["ancho"] >= A * 0.6]
    piso_z = min((h["z"] for h in tableros), default=None)
    for lado in (izq, der):
        p = lado[0]
        tras = [q for q in atras if abs(q["x"] - p["x"]) < 6]
        x0 = p["x"] + 0.4 if p in izq else p["x"] + p["ancho"] - 2.2
        hay = any(q["tipo"] in ("panel", "carcasa") and q["ancho"] <= 6 and q["alto"] > 20 and abs(q["x"] + q["ancho"] / 2 - (x0 + 0.9)) < 4
                  for q in piezas)
        if hay or piso_z is None or not tras:
            continue
        y0, y1 = p["y"] + p["fondo"], tras[0]["y"]
        if y1 - y0 > 5 and techo - piso_z > 10:
            _pieza(piezas, "costado_" + ("izq" if p in izq else "der"), f"Costado {'izquierdo' if p in izq else 'derecho'}",
                   "panel", x0, y0, piso_z, 1.8, y1 - y0, techo - piso_z, p["material"])
            costados += 1
    movidos = 0
    for q in piezas:
        es_frente = q["tipo"] in ("puerta", "cajon") or (q["tipo"] == "panel" and q["y"] < 2 and q["fondo"] <= 3 and not q.get("padre"))
        if not es_frente or q["x"] + q["ancho"] <= x_in0 or q["x"] >= x_in1:
            continue
        a, b = max(q["x"], x_in0), min(q["x"] + q["ancho"], x_in1)
        if b - a > 2 and (abs(a - q["x"]) > 0.05 or abs(b - q["x"] - q["ancho"]) > 0.05):
            q["x"], q["ancho"] = round(a, 2), round(b - a, 2)
            movidos += 1
    if not (subieron or movidos or costados):
        return []
    return [f"Mueble de marco: las patas suben como postes hasta la cubierta; {movidos} frentes y {costados} costados "
            "quedan entre ellos."]


# ---------------- paneles rebajados ----------------
def insertos(piezas):
    avisos = []
    frentes = {p["id"]: p for p in piezas if p["tipo"] in ("puerta", "cajon") and not p.get("forma")}
    for q in piezas:
        par = frentes.get(q.get("padre"))
        if not par or q["tipo"] not in ("panel", "vidrio") or q.get("material") == par.get("material") or q["fondo"] > 3:
            continue
        px0, px1, pz0, pz1 = _cara(par)
        x0, x1 = max(q["x"], px0 + 1.0), min(q["x"] + q["ancho"], px1 - 1.0)
        z0, z1 = max(q["z"], pz0 + 1.0), min(q["z"] + q["alto"], pz1 - 1.0)
        if x1 - x0 < 3 or z1 - z0 < 3:
            continue
        e = _grosor_frente(par)
        nuevo = {"x": round(x0, 2), "ancho": round(x1 - x0, 2), "z": round(z0, 2), "alto": round(z1 - z0, 2),
                 "y": round(par["y"] + min(0.5, e * 0.3), 2), "fondo": round(min(0.6, e * 0.35), 2)}
        if not q.get("inserto"):
            avisos.append(f"«{q['nombre']}» va rebajado en el marco de «{par['nombre']}», a la vista.")
        q.update(nuevo)
        q["inserto"] = True
    return avisos


# ---------------- manillas ----------------
def manillas(piezas, pomo=3.0):
    frentes = {p["id"]: p for p in piezas if p["tipo"] in ("puerta", "cajon")}
    cambiadas = []
    for q in piezas:
        par = frentes.get(q.get("padre"))
        if not par or q["tipo"] not in ("tirador", "organica"):
            continue
        nombre = (q["id"] + " " + q.get("nombre", "")).lower()
        es_pomo = q.get("forma") == "pomo" or "pomo" in nombre or "perilla" in nombre
        if q["tipo"] == "organica" and not any(w in nombre for w in MANILLAS):
            continue
        antes = (q["x"], q["z"], q["ancho"], q["alto"], q["y"], q["fondo"])
        px0, px1, pz0, pz1 = _cara(par)
        cx, cz = q["x"] + q["ancho"] / 2, q["z"] + q["alto"] / 2
        if es_pomo:
            d = min(q["ancho"], q["alto"])
            d = d if 2.0 <= d <= 3.5 else pomo
            q["ancho"] = q["alto"] = round(d, 2)
            q["fondo"] = round(min(max(q["fondo"], 1.8), 3.0), 2)
            mx = mz = d / 2 + 1.5
        else:
            q["ancho"] = round(min(q["ancho"], max(1.0, px1 - px0 - 2)), 2)
            q["alto"] = round(min(q["alto"], max(1.0, pz1 - pz0 - 2)), 2)
            mx, mz = q["ancho"] / 2 + 1.0, q["alto"] / 2 + 1.0
        cx = min(max(cx, px0 + mx), px1 - mx) if px1 - px0 > 2 * mx else (px0 + px1) / 2
        cz = min(max(cz, pz0 + mz), pz1 - mz) if pz1 - pz0 > 2 * mz else (pz0 + pz1) / 2
        q["x"], q["z"] = round(cx - q["ancho"] / 2, 2), round(cz - q["alto"] / 2, 2)
        if q["y"] + q["fondo"] > par["y"] + 0.3 or q["y"] + q["fondo"] < par["y"] - 0.3:
            q["y"] = round(par["y"] - q["fondo"], 2)       # apoyada en la cara del frente
        if any(abs(a - b) > 0.05 for a, b in zip(antes, (q["x"], q["z"], q["ancho"], q["alto"], q["y"], q["fondo"]))):
            cambiadas.append(q["nombre"])
    if not cambiadas:
        return []
    return [f"Manillas ajustadas a su tamaño y dentro de su puerta o cajón: {', '.join(cambiadas[:6])}"
            + ("…" if len(cambiadas) > 6 else "") + "."]


# ---------------- materiales ----------------
TRANSPARENTE = ("transparente", "acrílico", "acrilico", "vidrio", "cristal", "policarbonato")


def texturas_por_nombre(plan):
    avisos = []
    for mt in plan.get("materiales") or []:
        nombre = f" {mt.get('nombre', '')} {mt.get('id', '')} ".lower().replace("_", " ")
        # un material que se llama acrílico o transparente se ve a través (la IA lo deja «plástico», que es opaco: la
        # puerta de la vitrina Klik tapaba las repisas)
        if mt.get("tipo") not in ("vidrio", "espejo") and any(w in nombre for w in TRANSPARENTE) and "opaco" not in nombre:
            mt["tipo"] = "vidrio"
            avisos.append(f"«{mt.get('nombre')}» es transparente: se arma como vidrio.")
        if mt.get("textura") != "ratan" and any(w in nombre for w in RATAN):
            mt["textura"] = "ratan"
            avisos.append(f"«{mt.get('nombre')}» se arma como trama de ratán calada.")
    return avisos


def ajustar(plan, m=None):
    """Todo lo que va después de planificar (y al guardar un plan corregido, sin la medición: ahí no se rehace lo medido).
    Se puede correr más de una vez: lo ya ajustado queda igual."""
    piezas, med = plan["piezas"], plan["medidas"]
    avisos = texturas_por_nombre(plan)
    avisos += cubierta(piezas, med["alto"])
    if m:
        avisos += columnas(plan, m)
        avisos += postes(piezas, m, med["ancho"], med["alto"])
        avisos += sin_costados(piezas, m, med["ancho"], med["alto"])
        avisos += juntas_medidas(piezas, m)
        avisos += huecos_en_frentes(piezas, m)
        avisos += cuerpo_para_cajones(plan, m)
    avisos += superpuestas(piezas)
    avisos += insertos(piezas)
    avisos += tableros_en_perfil(plan)
    avisos += cuerpo_hueco(piezas)
    avisos += paredes_repetidas(piezas)
    avisos += pegados_al_aro(piezas)
    avisos += frentes_centrados(piezas)
    avisos += manillas(piezas)
    avisos += manillas_repartidas(piezas)
    avisos += aros(piezas)
    if m:          # la caja reparte los frentes en proporción: las juntas vuelven a donde se midieron
        avisos += juntas_medidas(piezas, m)
    return avisos
