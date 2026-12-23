#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bancos_ibn.py — movimientos de las cuentas de Iberian Nexus via Enable Banking (PSD2). 17/11/2026.

Bancos: santander (Cuenta Negocios) y vivid (Vivid Money, ES). Las dos se quedan (17/11/2026).
Antes se llamaba banco_santander.py (copias en scripts/_archiv/).

Por que existe. Vivid solo da API en planes de pago y sin contraparte ni concepto. Enable Banking
en modo restringido (solo cuentas propias vinculadas en su panel) es gratis y lee por PSD2.
Aplicacion 6ad1b101, registrada el 17/11/2026 con benjamin@iberian-nexus.com.

Uso (Terminal del Mac, en AI-CoS/scripts, con ~/.aicos/venv/bin/python):
  info [texto]                         que bancos ve Enable Banking (nombre exacto, pais, validez)
  autorizar <banco> ["Nombre" [PAIS]]  primera vez y al caducar (~180 dias); confirma en el movil
  sincronizar                          lo mismo que hace la etapa `banco` del pipeline, ya
  anadir <banco> AAAA-MM-DD +/-IMPORTE "CONCEPTO"   movimiento anterior a la ventana PSD2, MANUAL
  importar_vivid                       extractos CSV de Vivid anteriores a la ventana PSD2 (una vez)
  intereses                            relee los extractos de las cuentas de intereses de Vivid y cuadra
                                       (tambien lo hace la etapa diaria; Benjamin deja 1 CSV al mes por cuenta)

Etapa `banco`: 1x/dia por cada banco con sesion relee 14 dias, anade lo nuevo al historico y
regenera el Excel del año. Desde 15 dias antes de caducar devuelve ok:false con el comando.
Secretos SOLO en ~/.aicos/enablebanking/. Escribe SOLO en Contabilidad/<año>/<Banco> statements/
(un historico y un Excel por año segun la fecha del movimiento) y no crea carpetas (S6).
Solo lectura: ninguna llamada de pagos. Con Redsys hay una sola sesion activa por proveedor.
"""
import json, os, sys, uuid, hashlib, datetime, time

try:
    from config import log
except Exception:
    def log(m):
        print(m)

APP_ID = "6ad1b101-dc12-4593-b7c3-d46f97c2bd70"
API = "https://api.enablebanking.com"
SECRETOS = os.path.expanduser("~/.aicos/enablebanking")
CLAVE = os.path.join(SECRETOS, APP_ID + ".pem")
ESTADO = os.path.join(SECRETOS, "estado.json")
REDIRECT = "https://iberian-nexus.com/eb-callback"
# 22/12/2026: el nombre de la carpeta de unidades compartidas depende del idioma de Google Drive
# ("Geteilte Ablagen" desde el 19/12, antes "Unidades compartidas"). Se usa la primera que exista.
_UNIDADES = ("Geteilte Ablagen", "Unidades compartidas", "Shared drives")
_CANDIDATAS = [os.path.expanduser(os.path.join(
    "~/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com", u, "Contabilidad")) for u in _UNIDADES]
CONTABILIDAD = next((c for c in _CANDIDATAS if os.path.isdir(c)), _CANDIDATAS[0])
BANCOS = {   # carpeta Contabilidad/<año>/<carpeta> (decision de Benjamin, 17/11/2026)
    "santander": {"carpeta": "Santander statements", "sesion": "sesion.json",
                  "hist": "_santander_ibn_movimientos.json", "excel": "Santander_IBN_Movimientos_%s.xlsx",
                  "aspsp": "Banco Santander", "pais": "ES"},
    "vivid": {"carpeta": "Vivid statements", "sesion": "sesion_vivid.json",
              "hist": "_vivid_ibn_movimientos.json", "excel": "Vivid_IBN_Movimientos_%s.xlsx",
              "aspsp": "Vivid Money", "pais": "ES"},
    # sin PSD2 (Vivid no las ofrece): se leen los extractos CSV que Benjamin deja en Vivid statements/
    "vivid_intereses": {"carpeta": "Vivid statements", "sesion": None,
                        "hist": "_vivid_intereses_movimientos.json",
                        "excel": "Vivid_Intereses_IBN_Movimientos_%s.xlsx", "aspsp": None, "pais": None},
}
RELEER_DIAS = 14
AVISO_DIAS = 15
DESDE_INICIAL = "2026-01-01"
CD = "cd \"$HOME/Library/CloudStorage/GoogleDrive-benjamin@iberian-nexus.com/Meine Ablage/AI-CoS/scripts\" && "


def _cfg(banco):
    if banco not in BANCOS:
        sys.exit("banco desconocido: %s (validos: %s)" % (banco, ", ".join(BANCOS)))
    return BANCOS[banco]


def _sesion(banco):
    return os.path.join(SECRETOS, _cfg(banco)["sesion"] or "_no_existe_")


def _dir(banco, anio):
    return os.path.join(CONTABILIDAD, str(anio), _cfg(banco)["carpeta"])


# ── API ────────────────────────────────────────────────────────────────────
def _jwt():
    import jwt as pyjwt
    with open(CLAVE, "rb") as f:
        key = f.read()
    iat = int(time.time())
    return pyjwt.encode({"iss": "enablebanking.com", "aud": "api.enablebanking.com",
                         "iat": iat, "exp": iat + 3600},
                        key, algorithm="RS256", headers={"kid": APP_ID})


def _req(metodo, ruta, **kw):
    import requests
    r = requests.request(metodo, API + ruta, headers={"Authorization": "Bearer " + _jwt()},
                         timeout=60, **kw)
    if r.status_code >= 400:
        raise RuntimeError("%s %s -> HTTP %s: %s" % (metodo, ruta, r.status_code, r.text[:400]))
    return r.json()


def _leer(ruta, defecto):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return defecto


def _escribir(ruta, obj, privado=False):
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    if privado:
        os.chmod(tmp, 0o600)
    os.replace(tmp, ruta)


def _aspsps(pais=None):
    return _req("GET", "/aspsps", params={"country": pais} if pais else {}).get("aspsps") or []


# ── info y autorizar (a mano) ─────────────────────────────────────────────
def info(texto=None):
    textos = [texto.lower()] if texto else ["santander", "vivid"]
    for a in _aspsps():
        n = (a.get("name") or "")
        if any(t in n.lower() for t in textos):
            mx = a.get("maximum_consent_validity")
            print("%-32s pais=%-3s psu_types=%-24s validez_max=%s" % (
                n, a.get("country"), a.get("psu_types"),
                ("%d dias" % (int(mx) // 86400)) if mx else "no informada"))


def _elegir_aspsp(banco, nombre, pais):
    nombre = nombre or _cfg(banco)["aspsp"]
    pais = pais or _cfg(banco)["pais"]
    lista = _aspsps(pais)
    if nombre:
        cands = [a for a in lista if a.get("name") == nombre]
    else:
        cands = [a for a in lista if banco in (a.get("name") or "").lower()
                 and "business" in (a.get("psu_types") or ["business"])]
    if len(cands) != 1:
        print("No hay un unico candidato. Mira: bancos_ibn.py info %s" % banco)
        for a in cands:
            print("  - %r pais=%s psu_types=%s" % (a.get("name"), a.get("country"), a.get("psu_types")))
        sys.exit('Repite con nombre y pais exactos: bancos_ibn.py autorizar %s "Nombre" PAIS' % banco)
    return cands[0]


def autorizar(banco, nombre=None, pais=None):
    from urllib.parse import urlparse, parse_qs
    if not os.path.exists(CLAVE):
        sys.exit("Falta la clave: %s" % CLAVE)
    a = _elegir_aspsp(banco, nombre, pais)
    pais = a.get("country") or pais or _cfg(banco)["pais"]
    max_s = a.get("maximum_consent_validity") or 90 * 86400
    dias = max(1, min(180, int(max_s) // 86400))
    hasta = (datetime.datetime.now(datetime.timezone.utc)
             + datetime.timedelta(days=dias) - datetime.timedelta(hours=1))
    r = _req("POST", "/auth", json={
        "access": {"valid_until": hasta.isoformat()},
        "aspsp": {"name": a["name"], "country": pais},
        "state": str(uuid.uuid4()),
        "redirect_url": REDIRECT,
        "psu_type": "business",
    })
    print("\nBanco: %s (%s) · consentimiento pedido: %d dias\n" % (a["name"], pais, dias))
    print("1. Abre este enlace y entra con las credenciales de la SL:\n\n   %s\n" % r["url"])
    print("2. Al terminar acabas en una pagina que no carga (%s?...)." % REDIRECT)
    print("   Copia la URL ENTERA de la barra del navegador y pegala aqui.\n")
    pegado = input("URL: ").strip()
    q = parse_qs(urlparse(pegado).query)
    if "error" in q:
        sys.exit("El banco devolvio error: %s" % q)
    code = (q.get("code") or [pegado])[0]
    s = _req("POST", "/sessions", json={"code": code})
    cuentas = []
    for c in s.get("accounts") or []:
        if isinstance(c, str):
            c = {"uid": c}
        cuentas.append({"uid": c.get("uid"), "iban": (c.get("account_id") or {}).get("iban"),
                        "nombre": c.get("name"), "moneda": c.get("currency")})
    if not cuentas:
        sys.exit("La sesion no trae cuentas. Respuesta: %s" % json.dumps(s)[:600])
    valid = (s.get("access") or {}).get("valid_until") or hasta.isoformat()
    os.makedirs(SECRETOS, exist_ok=True)
    _escribir(_sesion(banco), {"session_id": s.get("session_id"), "aspsp": a["name"], "pais": pais,
                               "cuentas": cuentas, "valid_until": valid,
                               "autorizado": datetime.datetime.now().isoformat(timespec="seconds")},
              privado=True)
    print("\nOK. Sesion guardada en %s · valida hasta %s" % (_sesion(banco), valid))
    desde = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    for c in cuentas:
        print("\nCuenta %s (%s)" % (c["iban"] or c["uid"], c["nombre"] or ""))
        try:
            txs = _movimientos(c["uid"], desde)
        except Exception as e:
            print("  Lectura de prueba fallida: %s" % e)
            continue
        print("  Movimientos de los ultimos 30 dias: %d. Muestra:" % len(txs))
        for t in txs[:5]:
            n = _norm(t, c["iban"])
            print("   %s  %10.2f  %-30s  %s" % (n["fecha"], n["importe"], n["contraparte"][:30], n["concepto"][:60]))


# ── lectura y normalizacion ───────────────────────────────────────────────
def _movimientos(uid, desde):
    out, ck = [], None
    for _ in range(200):
        p = {"date_from": desde}
        if ck:
            p["continuation_key"] = ck
        d = _req("GET", "/accounts/%s/transactions" % uid, params=p)
        out += d.get("transactions") or []
        ck = d.get("continuation_key")
        if not ck:
            break
    return out


def _num(x):
    try:
        return float(str(x).replace(",", "."))
    except Exception:
        return None


def _norm(t, iban):
    amt = t.get("transaction_amount") or {}
    imp = abs(_num(amt.get("amount")) or 0.0)
    if (t.get("credit_debit_indicator") or "").upper() == "DBIT":
        imp = -imp
    otro = (t.get("creditor") if imp < 0 else t.get("debtor")) or {}
    cta = (t.get("creditor_account") if imp < 0 else t.get("debtor_account")) or {}
    ri = t.get("remittance_information") or []
    concepto = " | ".join(x for x in (ri if isinstance(ri, list) else [ri]) if x)
    fecha = t.get("booking_date") or t.get("value_date") or t.get("transaction_date") or ""
    bat = t.get("balance_after_transaction") or {}
    saldo = _num((bat.get("balance_amount") or {}).get("amount")) if isinstance(bat, dict) else None
    btc = t.get("bank_transaction_code") or {}
    clave = t.get("entry_reference") or t.get("transaction_id")
    if not clave:
        clave = "h:" + hashlib.sha1(("%s|%s|%s|%s|%s" % (iban, fecha, imp, otro.get("name"), concepto))
                                    .encode("utf-8")).hexdigest()[:16]
    return {"id": clave, "fecha": fecha, "fecha_valor": t.get("value_date") or "",
            "importe": round(imp, 2), "moneda": amt.get("currency") or "EUR",
            "contraparte": otro.get("name") or "", "iban_contraparte": cta.get("iban") or "",
            "concepto": concepto, "tipo": btc.get("description") or btc.get("code") or "",
            "saldo": saldo, "estado": t.get("status") or "", "cuenta": iban or ""}


def _excel(banco, hist, ahora, anio):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Movimientos"
    ws.append(["Fecha", "Fecha valor", "Importe", "Moneda", "Contraparte", "IBAN contraparte",
               "Concepto", "Tipo", "Saldo", "Cuenta", "ID"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for m in sorted(hist.values(), key=lambda m: (m["fecha"], m["id"])):
        ws.append([m["fecha"], m["fecha_valor"], m["importe"], m["moneda"], m["contraparte"],
                   m["iban_contraparte"], m["concepto"], m["tipo"], m["saldo"], m["cuenta"], m["id"]])
    for col in (3, 9):
        for fila in ws.iter_rows(min_row=2, min_col=col, max_col=col):
            fila[0].number_format = "#,##0.00"
    for col, ancho in zip("ABCDEFGHIJK", (11, 11, 12, 7, 32, 26, 60, 18, 12, 26, 20)):
        ws.column_dimensions[col].width = ancho
    ws.freeze_panes = "A2"
    info_ws = wb.create_sheet("Info")
    info_ws.append(["Lo escribe scripts/bancos_ibn.py (etapa banco del pipeline). Se regenera cada dia: no editar aqui."])
    info_ws.append(["Ultima sincronizacion", ahora])
    info_ws.append(["Movimientos", len(hist)])
    destino = os.path.join(_dir(banco, anio), _cfg(banco)["excel"] % anio)
    tmp = os.path.join(_dir(banco, anio), "~tmp_" + os.path.basename(destino))
    wb.save(tmp)
    os.replace(tmp, destino)


def _cargar_hist(banco):
    hist = {}
    if os.path.isdir(CONTABILIDAD):
        for n in sorted(os.listdir(CONTABILIDAD)):
            if n.isdigit():
                for m in _leer(os.path.join(_dir(banco, n), _cfg(banco)["hist"]), []) or []:
                    hist[m["id"]] = m
    return hist


def _guardar_hist(banco, hist, hoy):
    ahora = datetime.datetime.now().isoformat(timespec="seconds")
    por_anio = {}
    for m in hist.values():
        por_anio.setdefault((m["fecha"] or hoy)[:4], {})[m["id"]] = m
    faltan = [_dir(banco, a) for a in sorted(por_anio) if not os.path.isdir(_dir(banco, a))]
    if faltan:
        return "falta la carpeta %s (no la crea el script, S6)" % ", ".join(faltan)
    for a, h in por_anio.items():
        _escribir(os.path.join(_dir(banco, a), _cfg(banco)["hist"]),
                  sorted(h.values(), key=lambda m: (m["fecha"], m["id"])))
        _excel(banco, h, ahora, a)
    return None


def anadir(banco, fecha, importe, concepto):
    """Movimiento que PSD2 ya no devuelve (fuera de los ~90 dias). Lo teclea Benjamin; queda MANUAL."""
    datetime.date.fromisoformat(fecha)
    imp = round(float(importe.replace(",", ".")), 2)
    hist = _cargar_hist(banco)
    ses = _leer(_sesion(banco), {})
    iban = ((ses.get("cuentas") or [{}])[0]).get("iban") or ""
    mid = "manual:" + hashlib.sha1(("%s|%s|%s" % (fecha, imp, concepto)).encode("utf-8")).hexdigest()[:12]
    if mid in hist:
        sys.exit("Ya estaba: %s %s %s" % (fecha, imp, concepto))
    hist[mid] = {"id": mid, "fecha": fecha, "fecha_valor": "", "importe": imp, "moneda": "EUR",
                 "contraparte": "", "iban_contraparte": "", "concepto": concepto, "tipo": "MANUAL",
                 "saldo": None, "estado": "BOOK", "cuenta": iban}
    err = _guardar_hist(banco, hist, datetime.date.today().isoformat())
    if err:
        sys.exit(err)
    print("Anadido a %s: %s  %.2f  %s" % (banco, fecha, imp, concepto))



def _csv_vivid_filas(ruta):
    """Extracto CSV de la cuenta corriente de Vivid. Dos formatos vistos (17/11/2026):
    nuevo ';' con 'Completed date;Counterparty name;Counterparty IBAN;...;Running balance amount' (dd-mm-aaaa)
    antiguo ',' con 'Completed date,Counterparty name,Reference,Payment amount,Payment currency' (dd.mm.aaaa)."""
    import csv
    with open(ruta, encoding="utf-8-sig") as f:
        cab = f.readline()
        f.seek(0)
        rd = csv.DictReader(f, delimiter=";" if cab.count(";") > cab.count(",") else ",")
        for r in rd:
            fe = (r.get("Completed date") or "").strip()
            if not fe:
                continue
            d, m, a = fe.replace(".", "-").split("-")[:3]
            yield {"fecha": "%s-%s-%s" % (a[:4], m.zfill(2), d.zfill(2)),
                   "contraparte": (r.get("Counterparty name") or "").strip(),
                   "iban_contraparte": (r.get("Counterparty IBAN") or "").strip(),
                   "tipo": (r.get("Transaction type") or "").strip(),
                   "concepto": (r.get("Reference") or "").strip(),
                   "importe": round(float(r.get("Payment amount") or 0), 2),
                   "moneda": (r.get("Payment currency") or "EUR").strip(),
                   "saldo": _num(r.get("Running balance amount")) if r.get("Running balance amount") else None,
                   "cuenta": (r.get("Account IBAN") or "").strip(),
                   "nuevo": "Running balance amount" in r}


def importar_vivid():
    """Historico anterior a la ventana PSD2 desde los extractos CSV de Vivid Money (cuenta corriente).
    Solo entra lo anterior al primer movimiento que ya trajo PSD2: sin solape, sin duplicados.
    Idempotente. Las cuentas de intereses y de inversion NO entran aqui."""
    import glob
    hist = _cargar_hist("vivid")
    psd2 = [m["fecha"] for m in hist.values() if ":" not in m["id"]]
    if not psd2:
        sys.exit("Primero autoriza y sincroniza Vivid por PSD2 (autorizar vivid; sincronizar). "
                 "El corte del import es el primer movimiento PSD2.")
    corte = min(psd2)
    rutas = []
    for n in sorted(os.listdir(CONTABILIDAD)):
        if n.isdigit():
            base = _dir("vivid", n)
            rutas += glob.glob(os.path.join(base, "Statement ES*.csv"))
            rutas += glob.glob(os.path.join(base, "*", "Statement ES*.csv"))
    nuevas, antiguas = [], []
    for r in rutas:
        for f in _csv_vivid_filas(r):
            (nuevas if f["nuevo"] else antiguas).append(f)
    inicio_nuevo = min([f["fecha"] for f in nuevas] or [corte])
    filas, vistos = [], set()
    for f in nuevas:   # con saldo: la clave es unica aunque el fichero se solape con otro
        k = (f["fecha"], f["contraparte"], f["iban_contraparte"], f["tipo"], f["concepto"], f["importe"], f["saldo"])
        if k not in vistos:
            vistos.add(k)
            filas.append((k, f))
    cuenta = {}
    for f in antiguas:   # sin saldo: solo antes del primer extracto nuevo; repetidos reales se numeran
        if f["fecha"] >= inicio_nuevo:
            continue
        k0 = (f["fecha"], f["contraparte"], f["concepto"], f["importe"])
        cuenta[k0] = cuenta.get(k0, 0) + 1
        filas.append((k0 + (cuenta[k0],), f))
    ses = _leer(_sesion("vivid"), {})
    iban = ((ses.get("cuentas") or [{}])[0]).get("iban") or ""
    n_nuevos = 0
    for k, f in filas:
        if f["fecha"] >= corte:
            continue
        mid = "csv:" + hashlib.sha1(repr(k).encode("utf-8")).hexdigest()[:16]
        if mid not in hist:
            n_nuevos += 1
        hist[mid] = {"id": mid, "fecha": f["fecha"], "fecha_valor": "", "importe": f["importe"],
                     "moneda": f["moneda"], "contraparte": f["contraparte"],
                     "iban_contraparte": f["iban_contraparte"], "concepto": f["concepto"],
                     "tipo": (f["tipo"] or "CSV") + " (extracto)", "saldo": f["saldo"],
                     "estado": "BOOK", "cuenta": f["cuenta"] or iban}
    err = _guardar_hist("vivid", hist, datetime.date.today().isoformat())
    if err:
        sys.exit(err)
    print("Vivid: %d ficheros, %d movimientos del extracto anteriores al %s anadidos (%d nuevos). Total: %d"
          % (len(rutas), sum(1 for k, f in filas if f["fecha"] < corte), corte, n_nuevos, len(hist)))



# ── cuentas de intereses de Vivid (sin PSD2): extractos CSV ───────────────
_ALIAS = {"fecha": ("Fecha contable", "Booking date", "Completed date"),
          "contraparte": ("Nombre de la contraparte", "Counterparty name"),
          "tipo": ("Tipo de transacción", "Transaction type"),
          "ref": ("Referencia", "Reference"),
          "importe": ("Importe del pago", "Payment amount"),
          "moneda": ("Divisa", "Currency", "Payment currency")}


def _col(r, campo):
    for k in _ALIAS[campo]:
        if k in r and r[k] is not None:
            return r[k].strip()
    return ""


def _leer_extracto_intereses(ruta):
    """(cuenta, fecha_fin, saldo_fin, filas) o None si no es un extracto de cuenta de intereses."""
    import csv, re
    with open(ruta, encoding="utf-8-sig") as f:
        lineas = f.read().splitlines()
    sep = ";" if lineas and lineas[0].count(";") >= lineas[0].count(",") else ","
    cuenta, saldos, ini = None, [], None
    for i, l in enumerate(lineas):
        c0 = l.split(sep)[0].strip()
        m = re.match(r"(N[uú]mero de cuenta de Vivid Invest|Vivid Invest account number):\s*([0-9a-f-]+)", c0)
        if m:
            cuenta = m.group(2)
        m = re.match(r"(Saldo el|Balance on)\s+(\d\d)[.-](\d\d)[.-](\d{4})", c0)
        if m:
            v = _num(l.split(sep)[1]) if len(l.split(sep)) > 1 else None
            saldos.append(("%s-%s-%s" % (m.group(4), m.group(3), m.group(2)), v))
        if c0 in _ALIAS["fecha"]:
            ini = i
            break
    if ini is None or not cuenta or "ISIN" in lineas[ini]:
        return None
    filas = []
    for r in csv.DictReader(lineas[ini:], delimiter=sep):
        fe = _col(r, "fecha")
        if not re.match(r"\d\d[.-]\d\d[.-]\d{4}", fe):
            continue
        d, mth, a = fe.replace(".", "-").split("-")[:3]
        filas.append({"fecha": "%s-%s-%s" % (a, mth, d), "contraparte": _col(r, "contraparte"),
                      "tipo": _col(r, "tipo") or "EXTRACTO", "concepto": _col(r, "ref"),
                      "importe": round(_num(_col(r, "importe")) or 0.0, 2),
                      "moneda": _col(r, "moneda") or "EUR"})
    fin = max(saldos) if saldos else (None, None)
    return cuenta, fin[0], fin[1], filas


# 22/12/2026: Vivid llama "Transaction statement ..." a los extractos nuevos (antes "Statement Interest ...").
# Si un fichero no es de una cuenta de intereses, _leer_extracto_intereses lo descarta.
_PATRONES_INTERESES = ("Statement Interest*.csv", "Transaction statement*.csv")


def _rutas_intereses(anio):
    """Extractos de las cuentas de intereses de un año: carpeta de Vivid y todas sus subcarpetas."""
    import glob
    base = _dir("vivid_intereses", anio)
    return sorted(r for p in _PATRONES_INTERESES
                  for r in glob.glob(os.path.join(base, "**", p), recursive=True))


def importar_intereses(hablar=False):
    """Lee todos los extractos de las cuentas de intereses (tambien en subcarpetas) y rehace su historico.
    Los extractos se solapan: un movimiento repetido cuenta tantas veces como en el fichero que mas
    veces lo tenga. Cuadre: la suma por cuenta hasta la fecha del extracto mas reciente tiene que dar
    su saldo final (los saldos iniciales son 0 el 01/03/2026)."""
    rutas = []
    for n in sorted(os.listdir(CONTABILIDAD)) if os.path.isdir(CONTABILIDAD) else []:
        if n.isdigit():
            rutas += _rutas_intereses(n)
    if not rutas:
        return {"ok": True, "saltado": "sin extractos de intereses"}
    maximos, datos, finales = {}, {}, {}
    for r in rutas:
        x = _leer_extracto_intereses(r)
        if not x:
            continue
        cuenta, ffin, sfin, filas = x
        if ffin and (cuenta not in finales or ffin > finales[cuenta][0]):
            finales[cuenta] = (ffin, sfin, os.path.basename(r))
        cnt = {}
        for f in filas:
            # clave sin tipo ni contraparte: Vivid cambia de idioma y de formato entre extractos
            # (TRANSFER IN / TRANSFERENCIA ENTRANTE / sin columna de tipo)
            k = (cuenta, f["fecha"], f["importe"])
            cnt[k] = cnt.get(k, 0) + 1
            prev = datos.get(k)
            if prev is None or (prev["tipo"] == "EXTRACTO" and f["tipo"] != "EXTRACTO") \
                    or (not prev["concepto"] and f["concepto"]):
                datos[k] = dict(f, tipo=f["tipo"] if f["tipo"] != "EXTRACTO" else (prev or f)["tipo"])
        for k, v in cnt.items():
            maximos[k] = max(maximos.get(k, 0), v)
    hist = {}
    for k, veces in maximos.items():
        f = datos[k]
        for i in range(veces):
            mid = "int:" + hashlib.sha1(repr(k + (i,)).encode("utf-8")).hexdigest()[:16]
            hist[mid] = {"id": mid, "fecha": f["fecha"], "fecha_valor": "", "importe": f["importe"],
                         "moneda": f["moneda"], "contraparte": f["contraparte"], "iban_contraparte": "",
                         "concepto": f["concepto"], "tipo": f["tipo"], "saldo": None, "estado": "BOOK",
                         "cuenta": "Intereses " + k[0][:8]}
    descuadres = []
    for cuenta, (ffin, sfin, nombre) in finales.items():
        suma = round(sum(m["importe"] for m in hist.values()
                         if m["cuenta"] == "Intereses " + cuenta[:8] and m["fecha"] <= ffin), 2)
        if sfin is not None and abs(suma - sfin) > 0.005:
            descuadres.append("cuenta %s: movimientos %.2f vs saldo %.2f a %s (%s)" % (cuenta[:8], suma, sfin, ffin, nombre))
        if hablar:
            print("Cuenta de intereses %s: saldo %.2f a %s, movimientos suman %.2f %s"
                  % (cuenta[:8], sfin or 0, ffin, suma, "OK" if sfin is not None and abs(suma - sfin) <= 0.005 else "DESCUADRE"))
    err = _guardar_hist("vivid_intereses", hist, datetime.date.today().isoformat())
    if err:
        return {"ok": False, "motivo": "vivid_intereses: " + err}
    out = {"ok": not descuadres, "movimientos": len(hist), "cuentas": len(finales)}
    if descuadres:
        out["motivo"] = "vivid_intereses no cuadra (falta algun extracto): " + "; ".join(descuadres)
    return out


# ── etapa del pipeline ────────────────────────────────────────────────────
def _sync_banco(banco, forzar, hoy, est):
    ses = _leer(_sesion(banco), {})
    cmd = CD + "~/.aicos/venv/bin/python bancos_ibn.py autorizar " + banco
    try:
        vu = datetime.datetime.fromisoformat(ses["valid_until"].replace("Z", "+00:00"))
        dias = (vu - datetime.datetime.now(datetime.timezone.utc)).days
    except Exception:
        dias = None
    if dias is not None and dias < 0:
        return {"ok": False, "motivo": "%s: consentimiento caducado; en Terminal: %s" % (banco, cmd)}
    aviso = None
    if dias is not None and dias <= AVISO_DIAS:
        aviso = "%s: el consentimiento caduca en %d dias; en Terminal: %s" % (banco, dias, cmd)
    if not forzar and est.get(banco, {}).get("ultimo_dia") == hoy:
        return {"ok": aviso is None, "motivo": aviso, "saltado": True, "dias": dias}
    hist = _cargar_hist(banco)
    desde = ((datetime.date.today() - datetime.timedelta(days=RELEER_DIAS)).isoformat()
             if hist else DESDE_INICIAL)
    nuevos = 0
    for c in ses.get("cuentas") or []:
        try:
            txs = _movimientos(c["uid"], desde)
        except RuntimeError:
            if hist:
                raise
            txs = _movimientos(c["uid"], (datetime.date.today() - datetime.timedelta(days=89)).isoformat())
        for t in txs:
            if (t.get("status") or "BOOK") != "BOOK":
                continue
            n = _norm(t, c.get("iban"))
            if n["id"] not in hist:
                nuevos += 1
            hist[n["id"]] = n
    err = _guardar_hist(banco, hist, hoy)
    if err:
        return {"ok": False, "motivo": "%s: %s" % (banco, err)}
    est[banco] = {"ultimo_dia": hoy, "nuevos": nuevos, "total": len(hist)}
    log("banco %s: %d nuevos, %d en total, consentimiento %s dias" % (banco, nuevos, len(hist), dias))
    return {"ok": aviso is None, "motivo": aviso, "nuevos": nuevos, "total": len(hist), "dias": dias}


def run(forzar=False):
    hoy = datetime.date.today().isoformat()
    est = _leer(ESTADO, {})
    if "ultimo_dia" in est:   # formato antiguo (solo Santander)
        est = {"santander": est}
    res, motivos = {}, []
    for banco in BANCOS:
        if not _cfg(banco)["sesion"] or not os.path.exists(_sesion(banco)):
            continue
        # 23/12/2026 (COS-20261218-L2): tras un HTTP 429 (cupo diario de accesos del
        # consentimiento PSD2 agotado) no se reintenta hasta el dia siguiente.
        if not forzar and est.get(banco, {}).get("cupo_agotado") == hoy:
            r = {"ok": False, "motivo": "%s: cupo diario del banco agotado (HTTP 429); se reintenta manana" % banco,
                 "saltado": True}
        else:
            try:
                r = _sync_banco(banco, forzar, hoy, est)
            except Exception as e:
                if "HTTP 429" in str(e):
                    est[banco] = dict(est.get(banco, {}), cupo_agotado=hoy)
                r = {"ok": False, "motivo": "%s: %s" % (banco, str(e)[:300])}
        res[banco] = r
        if r.get("motivo"):
            motivos.append(r["motivo"])
    try:
        # solo cuando cambian los extractos de intereses (si no, reescribiria el Excel cada 30 min)
        firma = sorted("%s|%d" % (os.path.basename(f), int(os.path.getmtime(f)))
                       for n in (os.listdir(CONTABILIDAD) if os.path.isdir(CONTABILIDAD) else []) if n.isdigit()
                       for f in _rutas_intereses(n))
        firma = hashlib.sha1("\n".join(firma).encode("utf-8")).hexdigest()
        if forzar or est.get("vivid_intereses", {}).get("firma") != firma:
            ri = importar_intereses()
            if ri.get("ok") or ri.get("saltado"):
                est["vivid_intereses"] = {"firma": firma, "dia": hoy}
        else:
            ri = {"saltado": "extractos sin cambios"}
    except Exception as e:
        ri = {"ok": False, "motivo": "vivid_intereses: %s" % str(e)[:300]}
    if not ri.get("saltado"):
        res["vivid_intereses"] = {k: v for k, v in ri.items() if k in ("movimientos",)}
        if ri.get("motivo"):
            motivos.append(ri["motivo"])
    if res or "vivid_intereses" in est:
        os.makedirs(SECRETOS, exist_ok=True)
        _escribir(ESTADO, est, privado=True)
    out = {"ok": not motivos, "motivo": " · ".join(motivos) or None,
           "bancos": ", ".join(res) or "ninguno con sesion"}
    for b, r in res.items():
        for k in ("nuevos", "total", "dias", "movimientos"):
            if k in r:
                out["%s_%s" % (b, k)] = r[k]
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "autorizar" and len(a) >= 2 and a[1] in BANCOS:
        autorizar(a[1], a[2] if len(a) > 2 else None, a[3] if len(a) > 3 else None)
    elif a and a[0] == "autorizar":   # compatibilidad: autorizar "Banco Santander"
        autorizar("santander", a[1] if len(a) > 1 else None)
    elif a and a[0] == "anadir" and len(a) == 5:
        anadir(a[1], a[2], a[3], a[4])
    elif a and a[0] == "anadir" and len(a) == 4:
        anadir("santander", a[1], a[2], a[3])
    elif a and a[0] == "intereses":
        print(importar_intereses(hablar=True))
    elif a and a[0] == "importar_vivid":
        importar_vivid()
    elif a and a[0] == "info":
        info(a[1] if len(a) > 1 else None)
    elif a and a[0] == "sincronizar":
        print(run(forzar=True))
    else:
        print(__doc__)
