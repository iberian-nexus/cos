#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render_cierre.py — hoja de cierre mensual IBN en PDF (3 paginas A4 apaisado).

Aprobada por Benjamin el 25/09/2026 (ejemplo v3, cierre de agosto).
El modelo pone los NUMEROS (un JSON), este script solo DIBUJA. Asi el PDF nace en
el Mac y nunca pasa por el conector (Ley 2). Dependencia unica: matplotlib, en el
venv de launchd (~/.aicos/venv/bin/python).

Los graficos salen del HISTORIAL (cierres_historial.json, un punto por mes, lo
mantiene contable_push.py), no de lo que el modelo reconstruya cada mes.

Pagina 1: alertas, 16 KPIs, 4 graficos. Pagina 2: balance y PyG acumulada
(PGC PYMES abreviado). Pagina 3: detalle del mes, hechos posteriores, pendientes.

Uso manual: python3 render_cierre.py datos.json historial.json salida.pdf
"""
import json, sys, logging
logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)  # sin esto, cada fuente ausente ensucia pipeline.log
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import FancyBboxPatch

# Paleta de referencia validada (skill dataviz, modo claro) — slots en orden fijo.
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#4a3aa7"]
STATUS = {"good": "#0ca30c", "warning": "#fab219", "serious": "#ec835a", "critical": "#d03b3b", "info": "#898781"}
STATUS_TXT = {"good": "OK", "warning": "VIGILAR", "serious": "SERIO", "critical": "CRÍTICO", "info": "NOTA"}
SURF, INK, INK2, MUTED, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9"
BRAND = "#12407D"

plt.rcParams.update({
    "font.family": ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"], "font.size": 8,
    "axes.edgecolor": GRID, "axes.labelcolor": INK2, "xtick.color": MUTED, "ytick.color": MUTED,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "axes.grid.axis": "y",
    "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True, "legend.frameon": False,
    "legend.fontsize": 7, "figure.facecolor": SURF, "axes.facecolor": SURF,
})
W, H = 11.69, 8.27


def eur(v, dec=0):
    s = f"{abs(v):,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("−" if v < 0 else "") + s


def _fmt_axis(ax):
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: eur(v)))
    ax.tick_params(length=0)


def cabecera(fig, d, pagina):
    fig.text(0.035, 0.955, "Cierre mensual — " + d["mes_txt"], fontsize=18, weight="bold", color=BRAND)
    fig.text(0.035, 0.925, d["entidad"], fontsize=9, color=INK2)
    fig.text(0.965, 0.958, f"Emitida {d['emitida']}", fontsize=7.5, color=MUTED, ha="right")
    fig.text(0.965, 0.940, f"Banco cubierto hasta {d['banco_hasta']}", fontsize=7.5, color=MUTED, ha="right")
    fig.text(0.965, 0.922, f"Página {pagina}/3", fontsize=7.5, color=MUTED, ha="right")
    if d.get("provisional"):
        fig.text(0.60, 0.953, " PROVISIONAL — el extracto no cubre el mes completo ", fontsize=8.5, weight="bold",
                 color="white", ha="center", bbox=dict(boxstyle="round,pad=0.3", fc=STATUS["critical"], ec="none"))
    fig.add_artist(plt.Line2D([0.035, 0.965], [0.912, 0.912], color=BRAND, lw=1.2))


def alertas(fig, d, y0=0.885):
    for i, a in enumerate(d.get("alertas", [])[:3]):
        y = y0 - i * 0.027
        c = STATUS.get(a["nivel"], MUTED)
        fig.text(0.035, y, " " + STATUS_TXT.get(a["nivel"], "") + " ", fontsize=6.8, weight="bold", color="white",
                 va="center", bbox=dict(boxstyle="round,pad=0.25", fc=c, ec="none"))
        fig.text(0.092, y, a["texto"], fontsize=8.2, color=INK, va="center")


def tiles(fig, d, top=0.795, bottom=0.465):
    ks = d["kpis"][:16]
    grupos = []
    for k in ks:
        if k["grupo"] not in grupos:
            grupos.append(k["grupo"])
    ncol = 4; nrow = (len(ks) + 3) // 4
    x0, x1, gap = 0.035, 0.965, 0.008
    tw = (x1 - x0 - gap * (ncol - 1)) / ncol
    th = (top - bottom - gap * (nrow - 1)) / nrow
    for i, k in enumerate(ks):
        r, c = divmod(i, ncol)
        x, y = x0 + c * (tw + gap), top - (r + 1) * th - r * gap
        fig.add_artist(FancyBboxPatch((x, y), tw, th, boxstyle="round,pad=0,rounding_size=0.006",
                                      transform=fig.transFigure, fc="#f2f4f5", ec="none"))
        if c == 0:
            fig.text(x - 0.006, y + th / 2, k["grupo"].upper(), rotation=90, fontsize=6, color=MUTED,
                     ha="right", va="center", weight="bold")
        fig.text(x + 0.010, y + th - 0.018, k["label"], fontsize=7.5, color=INK2)
        fig.text(x + 0.010, y + th * 0.36, k["valor"], fontsize=13.5, weight="bold", color=INK)
        fig.text(x + 0.010, y + 0.010, k.get("sub", ""), fontsize=6.8, color=MUTED)
        if k.get("estado"):
            col = STATUS[k["estado"]]
            fig.text(x + tw - 0.010, y + th - 0.018, STATUS_TXT[k["estado"]] + " ●", fontsize=6.5,
                     color=INK2, ha="right", weight="bold")
            fig.add_artist(FancyBboxPatch((x, y), 0.004, th, boxstyle="square,pad=0", transform=fig.transFigure,
                                          fc=col, ec="none"))


def g_gastos(ax, h):
    m = h["meses"]; base = [0] * len(m)
    for i, (cat, vals) in enumerate(h["gastos_categoria"].items()):
        ax.bar(m, vals, bottom=base, color=SERIES[i], width=0.62, label=cat, edgecolor=SURF, linewidth=1)
        base = [a + b for a, b in zip(base, vals)]
    ax.plot(m, h["ingresos"], "o", ms=6, color=INK, mfc=SURF, mew=1.6, label="Ingresos", zorder=5)
    for x, v in zip(m, base):
        ax.text(x, v + 60, eur(v), ha="center", fontsize=6.5, color=INK2)
    ax.set_title("Gastos por categoría e ingresos (€)", loc="left", fontsize=9, color=INK, weight="bold")
    ax.legend(ncol=3, loc="upper left", bbox_to_anchor=(0, -0.08), handlelength=1)
    _fmt_axis(ax); ax.set_ylim(0, max(base) * 1.15)


def g_pn(ax, h, umbral):
    m = h["meses"]; v = h["patrimonio_neto"]
    ax.axhline(umbral, color=STATUS["critical"], lw=1, ls=(0, (4, 3)))
    ax.text(len(m) - 1 + 0.2, umbral + 250, f"mínimo legal {eur(umbral)} (50 % capital)", fontsize=6.5, color=INK2, ha="right")
    ax.axhline(0, color=MUTED, lw=0.8)
    ax.plot(m, v, color=SERIES[0], lw=2, marker="o", ms=5, mec=SURF, mew=1.5)
    ax.text(len(m) - 1, v[-1] - 900, eur(v[-1]), ha="center", fontsize=7.5, weight="bold", color=INK)
    ax.set_title("Patrimonio neto a fin de mes (€)", loc="left", fontsize=9, color=INK, weight="bold")
    _fmt_axis(ax); ax.set_ylim(min(v) - 2000, max(max(v), umbral) + 1500)


def g_tesoreria(ax, h):
    m = h["tesoreria_meses"]; base = [0] * len(m)
    for i, (cta, vals) in enumerate(h["tesoreria"].items()):
        ax.bar(m, vals, bottom=base, color=SERIES[i], width=0.55, label=cta, edgecolor=SURF, linewidth=1)
        base = [a + b for a, b in zip(base, vals)]
    for x, v in zip(m, base):
        ax.text(x, v + 300, eur(v), ha="center", fontsize=6.5, color=INK2)
    ax.set_title("Tesorería a fin de mes (€)", loc="left", fontsize=9, color=INK, weight="bold")
    ax.legend(ncol=2, loc="upper left", bbox_to_anchor=(0, -0.08), handlelength=1)
    _fmt_axis(ax); ax.set_ylim(0, max(base) * 1.15)


def g_mix(ax, h):
    cats = list(h["gastos_categoria"].keys())
    vals = [h["gastos_categoria"][c][-1] for c in cats]
    orden = sorted(range(len(cats)), key=lambda i: vals[i])
    ax.barh([cats[i] for i in orden], [vals[i] for i in orden], color=SERIES[0], height=0.55)
    tot = sum(vals)
    for j, i in enumerate(orden):
        ax.text(vals[i] + tot * 0.01, j, f"{eur(vals[i])}  ({vals[i] / tot * 100:.0f} %)", va="center",
                fontsize=6.8, color=INK2)
    ax.set_title(f"Gasto del mes por categoría (€)", loc="left", fontsize=9, color=INK, weight="bold")
    ax.grid(axis="y", visible=False); ax.grid(axis="x", visible=True)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: eur(v)))
    ax.tick_params(length=0); ax.set_xlim(0, max(vals) * 1.45)


def tabla(fig, rect, titulo, cab, filas, anchos, alinear_der=()):
    ax = fig.add_axes(rect); ax.axis("off")
    ax.set_title(titulo, loc="left", fontsize=9.5, color=INK, weight="bold", pad=4)
    n = len(filas) + 1; rh = 1.0 / n
    xs = [0]
    for a in anchos[:-1]:
        xs.append(xs[-1] + a)
    for j, c in enumerate(cab):
        ax.add_patch(plt.Rectangle((xs[j], 1 - rh), anchos[j], rh, fc=BRAND, ec="none", transform=ax.transAxes))
        ax.text(xs[j] + (anchos[j] - 0.01 if j in alinear_der else 0.01), 1 - rh / 2, c, color="white",
                fontsize=7.3, weight="bold", va="center", ha="right" if j in alinear_der else "left",
                transform=ax.transAxes)
    for i, f in enumerate(filas):
        y = 1 - (i + 2) * rh
        total = str(f[0]).upper().startswith(("RESULTADO", "TOTAL"))
        if i % 2 == 1 or total:
            ax.add_patch(plt.Rectangle((0, y), 1, rh, fc="#e8f6fc" if total else "#f2f4f5", ec="none",
                                       transform=ax.transAxes))
        for j, c in enumerate(f):
            ax.text(xs[j] + (anchos[j] - 0.01 if j in alinear_der else 0.01), y + rh / 2, str(c), fontsize=7.2,
                    color=INK, va="center", ha="right" if j in alinear_der else "left",
                    weight="bold" if total else "normal", transform=ax.transAxes)


CATEGORIAS = ["Personal", "Asesoría", "Software", "Viajes", "Otros"]
CUENTAS = ["Vivid (cuentas)", "Santander (IRPF)", "En tránsito", "Cartera ETF (valor)"]


def construir_historial(series, n=12):
    """series: lista de puntos {mes, etiqueta, gastos_categoria, ingresos,
    patrimonio_neto, tesoreria|null}. Devuelve el dict que usan los graficos.
    Orden de categorias y cuentas FIJO (el color sigue a la entidad, no al rango);
    lo que no encaje en la lista cae en 'Otros' / se ignora con aviso."""
    ss = sorted(series, key=lambda x: x["mes"])[-n:]
    h = {"meses": [x["etiqueta"] for x in ss], "ingresos": [x.get("ingresos") or 0 for x in ss],
         "patrimonio_neto": [x.get("patrimonio_neto") for x in ss],
         "gastos_categoria": {c: [] for c in CATEGORIAS}}
    for x in ss:
        g = x.get("gastos_categoria") or {}
        otros = sum(v for k, v in g.items() if k not in CATEGORIAS[:-1])
        for c in CATEGORIAS[:-1]:
            h["gastos_categoria"][c].append(g.get(c, 0))
        h["gastos_categoria"]["Otros"].append(otros)
    ts = [x for x in ss if x.get("tesoreria")]
    h["tesoreria_meses"] = [x["etiqueta"] for x in ts]
    h["tesoreria"] = {c: [x["tesoreria"].get(c, 0) for x in ts] for c in CUENTAS}
    h["nota"] = " ".join(x["nota"] for x in ss if x.get("nota"))
    return h


def render(d, out, series=None):
    h = construir_historial(series) if series is not None else d["historial"]
    with PdfPages(out) as pdf:
        # ── Página 1: cuadro de mando
        fig = plt.figure(figsize=(W, H))
        cabecera(fig, d, 1); alertas(fig, d); tiles(fig, d)
        axs = [fig.add_axes([0.045 + i * 0.237, 0.115, 0.195, 0.29]) for i in range(4)]
        g_gastos(axs[0], h); g_pn(axs[1], h, d["umbral_pn"]); g_tesoreria(axs[2], h); g_mix(axs[3], h)
        fig.text(0.035, 0.025, h.get("nota", ""), fontsize=6.5, color=MUTED)
        pdf.savefig(fig, facecolor=SURF); plt.close(fig)
        # ── Página 2: cuentas anuales (formato PGC PYMES abreviado)
        fig = plt.figure(figsize=(W, H))
        cabecera(fig, d, 2)
        fig.text(0.035, 0.875, "Cuentas anuales a fin de mes — formato PGC PYMES abreviado", fontsize=11, weight="bold", color=BRAND)
        b = d["balance"]
        tabla(fig, [0.035, 0.52, 0.44, 0.30], "Balance — Activo", ["Partida", "Nota", "€"], b["activo"],
              [0.62, 0.18, 0.20], alinear_der=(2,))
        tabla(fig, [0.035, 0.07, 0.44, 0.40], "Balance — Patrimonio neto y pasivo", ["Partida", "Nota", "€"], b["pasivo"],
              [0.62, 0.18, 0.20], alinear_der=(2,))
        tabla(fig, [0.525, 0.30, 0.44, 0.52], "Pérdidas y ganancias acumulada 01/01 – fin de mes", ["Partida", "€"],
              d["pyg_ytd"], [0.78, 0.22], alinear_der=(1,))
        pdf.savefig(fig, facecolor=SURF); plt.close(fig)
        # ── Página 3: detalle del mes
        fig = plt.figure(figsize=(W, H))
        cabecera(fig, d, 3)
        tabla(fig, [0.035, 0.50, 0.44, 0.36], "Cuenta de resultados del mes (devengo, sin IVA)",
              ["Cuenta", "Concepto", "€"], d["pyg_mes"], [0.33, 0.49, 0.18], alinear_der=(2,))
        tabla(fig, [0.525, 0.50, 0.44, 0.36], "Tesorería por cuenta",
              ["Cuenta", "Mes anterior", "Cierre", "Variación"], d["tesoreria_detalle"],
              [0.43, 0.19, 0.19, 0.19], alinear_der=(1, 2, 3))
        tabla(fig, [0.035, 0.24, 0.44, 0.18], "Fiscal a fin de mes",
              ["Concepto", "€", "Vence", "Nota"], d["fiscal"], [0.27, 0.15, 0.13, 0.45], alinear_der=(1,))
        for rect, titulo, items, mark in (
                ([0.525, 0.25, 0.44, 0.17], "Hechos posteriores al cierre", d.get("hechos_posteriores", []), "→  "),
                ([0.525, 0.07, 0.44, 0.14], "Pendiente para dar el mes por cerrado", d["pendientes"], "○  ")):
            ax = fig.add_axes(rect); ax.axis("off")
            ax.set_title(titulo, loc="left", fontsize=9.5, color=INK, weight="bold", pad=4)
            for i, p in enumerate(items[:5]):
                ax.text(0.0, 0.88 - i * 0.22, mark + p, fontsize=7.6, color=INK, transform=ax.transAxes, va="center")
        fig.text(0.035, 0.018, d.get("pie", ""), fontsize=6.5, color=MUTED, wrap=True)
        pdf.savefig(fig, facecolor=SURF); plt.close(fig)


if __name__ == "__main__":
    _d = json.load(open(sys.argv[1], encoding="utf-8"))
    _h = json.load(open(sys.argv[2], encoding="utf-8"))["series"]
    render(_d, sys.argv[3], _h)
