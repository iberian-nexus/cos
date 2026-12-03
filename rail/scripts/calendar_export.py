#!/usr/bin/env python3
"""AI-CoS F2 — Exporta disponibilidad de TODOS los calendarios.
Vía 1: EventKit (requiere permiso TCC de Calendario — funciona en ejecución manual).
Vía 2 (fallback launchd): lectura directa de ~/Library/Calendars/Calendar.sqlitedb (requiere Full Disk Access).
Salida: 00_Global/availability.json — solo ocupado/libre + workspace."""
import json, threading, datetime, os, sqlite3, shutil, tempfile

from config import load_config, AICOS_ROOT, log

CD_EPOCH = 978307200  # 2001-01-01 en epoch unix

def _dedup(blocks):
    """Elimina duplicados exactos manteniendo el orden. El fallback sqlite
    devuelve la misma ocurrencia varias veces cuando hay varias filas en
    OccurrenceCache para el mismo evento (ver L10)."""
    seen, out = set(), []
    for b in blocks:
        k = (b.get("start"), b.get("end"), b.get("ws"), b.get("all_day"), b.get("titulo"))
        if k in seen:
            continue
        seen.add(k)
        out.append(b)
    return out

def _write(blocks, seen_cals, cal_map, days_ahead, method, days_back=0, campos_extra=None):
    now = datetime.datetime.now()
    blocks = [b for b in blocks if b.get("ws") != "IGNORAR"]
    blocks = _dedup(blocks)
    blocks.sort(key=lambda b: b["start"])
    # L10: un evento de día completo (cumpleaños, festivo, calendario deportivo)
    # ocupa de 00:00 a 23:59 y, si va en busy_blocks, cualquier consumidor lo lee
    # como "ocupado ahora mismo" a cualquier hora del día. Van en su propia lista:
    # siguen siendo visibles, pero no pueden confundirse con tiempo ocupado real.
    # HISTORICO (11/09/2026, peticion de la revision contable). availability.json
    # sigue siendo EXACTAMENTE lo de siempre — solo futuro — porque hay cinco
    # consumidores que asumen eso. Lo que mira hacia atras va a su propio fichero:
    # el anexo mensual de justificacion de viajes se genera a primeros de mes sobre
    # el mes ya cerrado, y para entonces availability.json ya no tiene esos dias.
    hoy0 = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="minutes")
    if days_back:
        hist = {
            "generated": now.isoformat(timespec="seconds"),
            "method": method, "days_back": days_back, "days_ahead": days_ahead,
            "calendars_detected": sorted(seen_cals),
            "campos_extra": sorted(campos_extra or []),
            "schema": "1",
            "nota_schema": "Ventana completa (pasado + futuro). Uso previsto: acreditar "
                           "el motivo de negocio de un desplazamiento ya liquidado. "
                           "availability.json NO cambia: sigue trayendo solo futuro.",
            "eventos": blocks,
        }
        try:
            with open(os.path.join(AICOS_ROOT, "00_Global", "calendar_historico.json"), "w") as f:
                json.dump(hist, f, ensure_ascii=False, indent=1)
            log("calendar_export: historico OK (%d eventos, -%dd/+%dd, extra=%s)"
                % (len(blocks), days_back, days_ahead, ",".join(sorted(campos_extra or [])) or "ninguno"))
        except Exception as e:
            log("calendar_export: no pude escribir calendar_historico.json (%s)" % e)
    # availability.json: SOLO de hoy en adelante, como siempre
    blocks = [b for b in blocks if b.get("end", "") >= hoy0]
    timed   = [b for b in blocks if not b.get("all_day")]
    all_day = [b for b in blocks if b.get("all_day")]
    out = {
        "generated": now.isoformat(timespec="seconds"),
        "method": method,
        "days_ahead": days_ahead,
        "calendars_detected": sorted(seen_cals),
        "unmapped_calendars": sorted(c for c in seen_cals if c not in cal_map),
        "schema": "2",
        "nota_schema": "busy_blocks contiene SOLO eventos con hora (all_day=false). "
                       "Los eventos de dia completo estan en all_day_events y NUNCA "
                       "cuentan como ocupado (leccion L10).",
        "busy_blocks": timed,
        "all_day_events": all_day,
    }
    with open(os.path.join(AICOS_ROOT, "00_Global", "availability.json"), "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    log(f"calendar_export OK ({method}): {len(timed)} bloques con hora, {len(all_day)} de dia completo, {len(seen_cals)} calendarios")
    return out

def _eventkit(days_ahead, cal_map, days_back=0):
    import EventKit
    from Foundation import NSDate
    store = EventKit.EKEventStore.alloc().init()
    done = threading.Event(); granted = {"ok": False}
    def cb(g, e): granted["ok"] = bool(g); done.set()
    if hasattr(store, "requestFullAccessToEventsWithCompletion_"):
        store.requestFullAccessToEventsWithCompletion_(cb)
    else:
        store.requestAccessToEntityType_completion_(EventKit.EKEntityTypeEvent, cb)
    done.wait(20)
    if not granted["ok"]:
        raise PermissionError("EventKit sin permiso")
    cals = store.calendarsForEntityType_(EventKit.EKEntityTypeEvent)
    now = datetime.datetime.now()
    pred = store.predicateForEventsWithStartDate_endDate_calendars_(
        NSDate.dateWithTimeIntervalSince1970_((now - datetime.timedelta(days=days_back)).timestamp()),
        NSDate.dateWithTimeIntervalSince1970_((now + datetime.timedelta(days=days_ahead)).timestamp()), cals)
    seen, blocks = set(), []
    for ev in (store.eventsMatchingPredicate_(pred) or []):
        ct = str(ev.calendar().title()); seen.add(ct)
        try:
            _tit = ev.title()
            _tit = str(_tit).strip() if _tit else None
        except Exception:
            _tit = None
        try:
            if int(ev.availability()) == 1: continue
        except Exception: pass
        # location y attendees (11/09/2026): sin la ubicacion, un evento llamado
        # "Reunion" no acredita un desplazamiento ante Hacienda. Es el campo que
        # convierte una cita en prueba.
        try:
            _l = ev.location(); _loc = str(_l).strip() or None if _l else None
        except Exception:
            _loc = None
        _asis = []
        try:
            for p in (ev.attendees() or []):
                try:
                    u = p.URL()
                    _asis.append(str(u.resourceSpecifier() if u else p.name()))
                except Exception: pass
        except Exception: pass
        blocks.append({"start": datetime.datetime.fromtimestamp(ev.startDate().timeIntervalSince1970()).isoformat(timespec="minutes"),
                       "end": datetime.datetime.fromtimestamp(ev.endDate().timeIntervalSince1970()).isoformat(timespec="minutes"),
                       "all_day": bool(ev.isAllDay()), "ws": cal_map.get(ct, "SIN_MAPEAR"),
                       "calendario": ct,
                       "titulo": _tit,
                       "location": _loc, "attendees": _asis})
    return blocks, seen, {"location", "attendees"}

def _sqlite(days_ahead, cal_map, days_back=0):
    candidates = [
        "~/Library/Group Containers/group.com.apple.calendar/Calendar.sqlitedb",
        "~/Library/Calendars/Calendar.sqlitedb",
    ]
    con = None; tables = set(); tried = []
    for cand in candidates:
        src = os.path.expanduser(cand)
        if not os.path.exists(src):
            tried.append(f"{cand}: no existe"); continue
        tmpd = tempfile.mkdtemp()
        try:
            for ext in ("", "-wal", "-shm"):
                if os.path.exists(src + ext):
                    shutil.copy2(src + ext, os.path.join(tmpd, "Calendar.sqlitedb" + ext))
            c = sqlite3.connect(os.path.join(tmpd, "Calendar.sqlitedb"))
            t = {r[0] for r in c.cursor().execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if t:
                con = c; tables = t; break
            tried.append(f"{cand}: sin tablas"); c.close()
        except Exception as ex:
            tried.append(f"{cand}: {ex}")
    if con is None:
        raise RuntimeError(f"Ninguna BD de calendario legible: {tried}")
    cur = con.cursor()
    now = datetime.datetime.now()
    s = (now - datetime.timedelta(days=days_back)).timestamp() - CD_EPOCH
    e = (now + datetime.timedelta(days=days_ahead)).timestamp() - CD_EPOCH
    # La BD de Calendar.app cambia de esquema entre versiones de macOS y este
    # script no puede probarse desde el contenedor. En vez de adivinar nombres de
    # columna, se PREGUNTAN: lo que no exista, no se pide. Asi el volcado nunca
    # revienta por un campo ausente; simplemente sale sin el, y `campos_extra`
    # del fichero dice cual se consiguio.
    def _cols(tabla):
        try: return {r[1].upper() for r in cur.execute("PRAGMA table_info(%s)" % tabla)}
        except Exception: return set()
    extra = set()
    rows = []
    if "OccurrenceCache" in tables:
        ci = _cols("CalendarItem")
        loc = "i.location_id" if "LOCATION_ID" in ci else ("i.location" if "LOCATION" in ci else "NULL")
        if loc != "NULL": extra.add("location")
        rows = cur.execute(
            """SELECT o.occurrence_date, o.occurrence_end_date, c.title, i.all_day, i.summary, %s, i.ROWID
               FROM OccurrenceCache o
               JOIN CalendarItem i ON o.event_id = i.ROWID
               JOIN Calendar c ON i.calendar_id = c.ROWID
               WHERE o.occurrence_date < ? AND o.occurrence_end_date > ?""" % loc, (e, s)).fetchall()
    elif "ZOCCURRENCECACHE" in tables:
        ci = _cols("ZCALENDARITEM")
        loc = "i.ZLOCATION" if "ZLOCATION" in ci else "NULL"
        if loc != "NULL": extra.add("location")
        rows = cur.execute(
            """SELECT o.ZOCCURRENCEDATE, o.ZOCCURRENCEENDDATE, c.ZTITLE, i.ZALLDAY, i.ZTITLE, %s, i.Z_PK
               FROM ZOCCURRENCECACHE o
               JOIN ZCALENDARITEM i ON o.ZEVENT = i.Z_PK
               JOIN ZCALENDAR c ON i.ZCALENDAR = c.Z_PK
               WHERE o.ZOCCURRENCEDATE < ? AND o.ZOCCURRENCEENDDATE > ?""" % loc, (e, s)).fetchall()
    else:
        raise RuntimeError(f"Esquema sqlite desconocido; tablas: {sorted(tables)[:20]}")
    # La ubicacion suele ser un ID a una tabla Location; se resuelve a texto.
    loc_txt = {}
    for tb, pk, tit in (("Location", "ROWID", "title"), ("ZLOCATION", "Z_PK", "ZTITLE")):
        if tb in tables or tb.upper() in {x.upper() for x in tables}:
            try:
                cc = _cols(tb)
                col = tit.upper() if tit.upper() in cc else ("ZTITLE" if "ZTITLE" in cc else ("TITLE" if "TITLE" in cc else None))
                if col:
                    for r in cur.execute("SELECT %s, %s FROM %s" % (pk, col, tb)):
                        if r[1]: loc_txt[r[0]] = str(r[1])
            except Exception as ex:
                log("calendar_export: no pude leer ubicaciones de %s (%s)" % (tb, ex))
    # Asistentes: solo si la tabla existe. Sin ella el campo sale vacio, no rompe.
    asis = {}
    for tb, ev, nm in (("Participant", "owner_id", "email"), ("ZPARTICIPANT", "ZEVENT", "ZEMAIL")):
        if tb.upper() in {x.upper() for x in tables}:
            try:
                cc = _cols(tb)
                if ev.upper() in cc and nm.upper() in cc:
                    for r in cur.execute("SELECT %s, %s FROM %s" % (ev, nm, tb)):
                        if r[1]: asis.setdefault(r[0], []).append(str(r[1]))
                    extra.add("attendees")
            except Exception as ex:
                log("calendar_export: no pude leer asistentes de %s (%s)" % (tb, ex))
    seen, blocks = set(), []
    for row in rows:
        st, en, ct, ad = row[0], row[1], row[2], row[3]
        titulo = row[4] if len(row) > 4 else None
        lraw   = row[5] if len(row) > 5 else None
        eid    = row[6] if len(row) > 6 else None
        if st is None or en is None: continue
        ct = ct or "(sin nombre)"; seen.add(ct)
        ubic = loc_txt.get(lraw) if lraw is not None else None
        if ubic is None and isinstance(lraw, str) and lraw.strip(): ubic = lraw.strip()
        blocks.append({"start": datetime.datetime.fromtimestamp(st + CD_EPOCH).isoformat(timespec="minutes"),
                       "end": datetime.datetime.fromtimestamp(en + CD_EPOCH).isoformat(timespec="minutes"),
                       "all_day": bool(ad), "ws": cal_map.get(ct, "SIN_MAPEAR"),
                       "calendario": ct,
                       "titulo": (titulo or "").strip() or None,
                       "location": ubic or None,
                       "attendees": asis.get(eid) or []})
    shutil.rmtree(tmpd, ignore_errors=True)
    return blocks, seen, extra

def export_availability(days_ahead=14, days_back=45):
    """days_back: ventana hacia atras para `calendar_historico.json`. 45 dias cubre
    el caso que lo motiva — el anexo mensual de justificacion de viajes se genera a
    primeros de mes sobre el mes ya cerrado, asi que el evento mas antiguo que hace
    falta tiene ~35 dias. availability.json NO cambia: sigue siendo solo futuro."""
    cfg = load_config(); cal_map = cfg.get("calendar_map", {})
    days_back = int(cfg.get("calendar_days_back", days_back))
    try:
        blocks, seen, extra = _eventkit(days_ahead, cal_map, days_back)
        return _write(blocks, seen, cal_map, days_ahead, "eventkit", days_back, extra)
    except Exception as e1:
        log(f"calendar_export: EventKit no disponible ({e1}); probando sqlite")
        blocks, seen, extra = _sqlite(days_ahead, cal_map, days_back)
        return _write(blocks, seen, cal_map, days_ahead, "sqlite_fallback", days_back, extra)

if __name__ == "__main__":
    export_availability()
