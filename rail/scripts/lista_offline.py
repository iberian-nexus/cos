"""lista_offline.py — Lista de tareas para trabajar SIN CONEXION (15/10/2026, encargo de Benjamin).

Cada mañana (primera pasada desde las 06:00) deja en 1_Hoy/_offline Tasks/ un .xlsx NUEVO
con la fecha en el nombre. Nunca reescribe uno existente: lo que Benjamin edita offline no se pisa.
Benjamin toma el de fecha más reciente.

Columnas A-D: ID · Hecho X/C · Comentario · Ejecutar X.
02/12/2026 (D8, Entrada_CoS retirada): al volver la conexión, Benjamin pega las filas marcadas
en un chat (/siguiente-tarea-cos) y el CoS las pasa a deltas. Este script no lee lo que escribe aquí.

Ficheros de más de GUARDAR días -> 9_Archivo/offline_Tasks/ (S3: mover, nunca borrar; D9).
"""
import os, sys, shutil, datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sesion_delta as sd
import reporte_voz as rv

CARPETA = os.path.join(sd.ROOT, "1_Hoy", "_offline Tasks")  # D9
ARCHIVO = os.path.join(sd.ROOT, "9_Archivo", "offline_Tasks")  # D9
HORA_MIN = 6
GUARDAR = 7


def _construir(salida, hoy):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.worksheet.datavalidation import DataValidation
    a, b, c = rv._clasificar(sd._master(), hoy)
    wb = Workbook(); ws = wb.active; ws.title = "Entrada"
    ws.append(["ID tarea", "Hecho (X/C)", "Comentario para el CoS", "Ejecutar (X)", "Bloque", "Unidad", "Tarea",
               "Vence", "Estado", "Qué falta", "Lo que sabe el CoS", "Entregable"])
    for blk, lst in (("1 · Depende de ti", a), ("2 · En espera", b), ("3 · Aparcada", c)):
        for t in lst:
            nota = t.get("nota_cos") or t.get("nota") or ""
            if "clickup_ingress" in nota[:60]:
                nota = ""
            ws.append([t.get("id"), None, None, None, blk, rv.WS_NOMBRE.get(t.get("ws"), t.get("ws")),
                       rv._txt(t.get("titulo"), 200), rv._cuando(t.get("deadline"), hoy), t.get("estado"),
                       rv._txt(t.get("siguiente_accion"), 600), rv._txt(nota, 500), rv._txt(t.get("entregable"), 200)])
    n = ws.max_row - 1
    for w in ("NUEVA-EPH", "NUEVA-WM", "NUEVA-NEX", "NUEVA-COS") * 3:
        ws.append([w, None, None, None, "Nueva (texto en C)"])
    for i, wd in enumerate([18, 8, 50, 8, 14, 14, 48, 14, 10, 60, 50, 30], 1):
        ws.column_dimensions[chr(64 + i)].width = wd
    edit, hdr, grey = PatternFill("solid", fgColor="FFF4CC"), PatternFill("solid", fgColor="1F3A5F"), Font(color="555555", size=9)
    thin = Side(style="thin", color="BBBBBB")
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top"); cell.border = Border(bottom=thin)
            if cell.column in (2, 3, 4):
                cell.fill = edit
            elif cell.column >= 10:
                cell.font = grey
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF"); cell.fill = hdr
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.freeze_panes = "E2"; ws.auto_filter.ref = "A1:L%d" % ws.max_row
    dv = DataValidation(type="list", formula1='"X,C"', allow_blank=True); dv.add("B2:B%d" % ws.max_row)
    dv2 = DataValidation(type="list", formula1='"X"', allow_blank=True); dv2.add("D2:D%d" % ws.max_row)
    ws.add_data_validation(dv); ws.add_data_validation(dv2)
    u = wb.create_sheet("Cómo usar")
    for l in ["LISTA OFFLINE — foto del %s, %d tareas. El Mac deja una nueva cada mañana y nunca toca las anteriores." % (sd._ahora().strftime("%d/%m/%Y %H:%M"), n),
              "Escribe solo en las columnas amarillas B, C y D:",
              "· Cerrar: X en B.",
              "· Responder o corregir (fecha, siguiente acción…): C en B + tu texto en C.",
              "· Comentario libre: solo texto en C.",
              "· Que el CoS la desarrolle ya: además X en D.",
              "· Tarea nueva: usa las filas NUEVA-… del final, texto en C.",
              "AL VOLVER LA CONEXIÓN: filtra B o C por 'no vacías', copia A–D de esas filas y pégalas en un chat con /siguiente-tarea-cos. Solo las marcadas.",
              "Este fichero no lo lee el Mac. Hasta que pegues las filas en un chat, el CoS no se entera de nada."]:
        u.append([l])
    u.column_dimensions["A"].width = 120
    for row in u.iter_rows():
        row[0].alignment = Alignment(wrap_text=True)
    u["A1"].font = Font(bold=True)
    wb.save(salida)
    return n


def run(forzar=False):
    ahora = sd._ahora(); hoy = ahora.date()
    os.makedirs(CARPETA, exist_ok=True)
    salida = os.path.join(CARPETA, "%s_CoS_Tareas_Offline.xlsx" % hoy.strftime("%Y%m%d"))
    movidos = 0
    os.makedirs(ARCHIVO, exist_ok=True)
    for fn in os.listdir(CARPETA):
        p = os.path.join(CARPETA, fn)
        if os.path.isfile(p) and fn[:8].isdigit():
            try:
                d = datetime.datetime.strptime(fn[:8], "%Y%m%d").date()
            except ValueError:
                continue
            if (hoy - d).days > GUARDAR:
                shutil.move(p, os.path.join(ARCHIVO, fn)); movidos += 1
    if os.path.exists(salida):
        return {"ok": True, "detalle": "ya existe la de hoy" + (", %d archivadas" % movidos if movidos else "")}
    if ahora.hour < HORA_MIN and not forzar:
        return {"ok": True, "detalle": "antes de las %02d:00" % HORA_MIN}
    n = _construir(salida, hoy)
    return {"ok": True, "detalle": "lista offline %s: %d tareas" % (os.path.basename(salida), n)}


if __name__ == "__main__":
    print(run(forzar="--forzar" in sys.argv))
