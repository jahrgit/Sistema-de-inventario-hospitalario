"""Generación del informe de auditoría en PDF (con gráficas) usando ReportLab."""
import io
import json
import math
from datetime import datetime
from xml.sax.saxutils import escape

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics.charts.piecharts import Pie
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

BLACK = colors.HexColor("#0b1220")
BLUE = colors.HexColor("#2563eb")
LBLUE = colors.HexColor("#eff6ff")
GREEN = colors.HexColor("#16a34a")
AMBER = colors.HexColor("#f59e0b")
RED = colors.HexColor("#dc2626")
GRAY = colors.HexColor("#64748b")
LINE = colors.HexColor("#e2e8f0")
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=ss["Heading2"], textColor=BLACK, fontName="Helvetica-Bold", fontSize=13,
                    spaceBefore=14, spaceAfter=6, keepWithNext=1)
BODY = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9, leading=12, textColor=BLACK)
CELL = ParagraphStyle("c", parent=BODY, fontSize=7.5, leading=9.5)
CELLH = ParagraphStyle("ch", parent=CELL, textColor=colors.white, fontName="Helvetica-Bold")
SMALL = ParagraphStyle("s", parent=BODY, fontSize=8, textColor=GRAY)


def fdt(iso, with_time=True):
    if not iso:
        return "—"
    d = datetime.fromisoformat(iso)
    s = f"{d.day:02d} {MESES[d.month - 1]} {d.year}"
    return s + (f" {d:%H:%M}" if with_time else "")


def P(text, style=CELL):
    return Paragraph(escape(str(text if text not in (None, "") else "—")), style)


def status_p(text, color):
    return Paragraph(f'<font color="{color.hexval().replace("0x", "#")}"><b>{escape(text)}</b></font>', CELL)


def table(headers, rows, widths):
    data = [[Paragraph(escape(h), CELLH) for h in headers]] + rows
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BLACK),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LBLUE]),
        ("GRID", (0, 0), (-1, -1), 0.4, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return t


def kpis(pairs):
    cells = []
    for label, val, col in pairs:
        cells.append([Paragraph(f'<font size="20" color="{col.hexval().replace("0x", "#")}"><b>{val}</b></font>',
                                ParagraphStyle("k", alignment=1, leading=24)),
                      Paragraph(f'<font size="7.5" color="#64748b">{escape(label)}</font>',
                                ParagraphStyle("kl", alignment=1))])
    w = 17.4 * cm / len(pairs)
    t = Table([[c[0] for c in cells], [c[1] for c in cells]], colWidths=[w] * len(pairs))
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, LINE), ("INNERGRID", (0, 0), (-1, -1), 0.6, LINE),
                           ("BACKGROUND", (0, 0), (-1, -1), colors.white), ("TOPPADDING", (0, 0), (-1, -1), 8),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 8), ("LINEABOVE", (0, 0), (-1, 0), 3, BLUE)]))
    return t


def pie(title, data, w=8.4 * cm, h=5.2 * cm):
    """data: lista de (etiqueta, valor, color)."""
    d = Drawing(w, h)
    d.add(String(0, h - 10, title, fontName="Helvetica-Bold", fontSize=9, fillColor=BLACK))
    data = [x for x in data if x[1] > 0]
    if not data:
        d.add(String(0, h / 2, "Sin datos para graficar", fontSize=8, fillColor=GRAY))
        return d
    p = Pie()
    p.x, p.y, p.width, p.height = 6, 12, 105, 105
    p.data = [x[1] for x in data]
    p.labels = None
    p.slices.strokeColor = colors.white
    p.slices.strokeWidth = 1.5
    for i, x in enumerate(data):
        p.slices[i].fillColor = x[2]
    d.add(p)
    lg = Legend()
    lg.x, lg.y = 130, h - 40
    lg.alignment = "right"
    lg.fontName, lg.fontSize = "Helvetica", 8
    lg.dy = lg.dx = 8
    lg.deltay = 13
    lg.colorNamePairs = [(x[2], f"{x[0]}: {x[1]}") for x in data]
    d.add(lg)
    return d


def bars(title, labels, values, color=BLUE, w=8.4 * cm, h=5.2 * cm):
    d = Drawing(w, h)
    d.add(String(0, h - 10, title, fontName="Helvetica-Bold", fontSize=9, fillColor=BLACK))
    if not labels or not any(values):
        d.add(String(0, h / 2, "Sin datos para graficar", fontSize=8, fillColor=GRAY))
        return d
    c = VerticalBarChart()
    c.x, c.y, c.width, c.height = 24, 38, w - 36, h - 62
    c.data = [values]
    c.bars[0].fillColor = color
    c.bars.strokeColor = None
    c.categoryAxis.categoryNames = [(l[:11] + ".") if len(l) > 12 else l for l in labels]
    c.categoryAxis.labels.fontSize = 6.5
    c.categoryAxis.labels.angle = 25
    c.categoryAxis.labels.boxAnchor = "ne"
    c.categoryAxis.labels.dy = -2
    mx = max(values)
    step = max(1, math.ceil(mx / 4))
    c.valueAxis.valueMin, c.valueAxis.valueMax, c.valueAxis.valueStep = 0, step * math.ceil(mx / step) + step, step
    c.valueAxis.labels.fontSize = 7
    c.valueAxis.gridStrokeColor = LINE
    c.valueAxis.visibleGrid = True
    c.barLabelFormat = "%d"
    c.barLabels.fontSize = 7
    c.barLabels.nudge = 6
    d.add(c)
    return d


def count_by(rows, key):
    out = {}
    for r in rows:
        k = r.get(key) or "—"
        out[k] = out.get(k, 0) + 1
    return list(out.keys()), list(out.values())


def build_pdf(ctx):
    u, items, loans = ctx["user"], ctx["items"], ctx["loans"]
    requests, reports, events = ctx["requests"], ctx["reports"], ctx["events"]
    gen = ctx["generated"]
    is_alm = u["role"] == "almacen"
    title = "Informe de Auditoría — Almacén y Administración" if is_alm else "Informe de Auditoría — Personal de Salud"

    def on_page(c, doc):
        w, h = A4
        c.saveState()
        c.setFillColor(BLACK)
        c.rect(0, h - 1.9 * cm, w, 1.9 * cm, stroke=0, fill=1)
        c.setFillColor(BLUE)
        c.rect(0, h - 1.97 * cm, w, 0.07 * cm, stroke=0, fill=1)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 15)
        c.drawString(1.8 * cm, h - 1.2 * cm, "GOLVA")
        c.setFont("Helvetica", 7.5)
        c.setFillColor(colors.HexColor("#93c5fd"))
        c.drawString(1.8 * cm, h - 1.58 * cm, "TECHNOLOGY COMPANY")
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 10)
        c.drawRightString(w - 1.8 * cm, h - 1.15 * cm, "MediSphere · Inventario Hospitalario")
        c.setFont("Helvetica", 8)
        c.drawRightString(w - 1.8 * cm, h - 1.55 * cm, f"Generado: {fdt(gen.isoformat())}")
        c.setFillColor(GRAY)
        c.setFont("Helvetica", 7.5)
        c.drawString(1.8 * cm, 1.1 * cm, "Documento generado automáticamente por MediSphere — Golva Technology Company")
        c.drawRightString(w - 1.8 * cm, 1.1 * cm, f"Página {doc.page}")
        c.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=2.7 * cm,
                            bottomMargin=1.8 * cm, title=title, author="Golva Technology Company")
    S = []
    S.append(Paragraph(f'<font size="17"><b>{escape(title)}</b></font>', ParagraphStyle("t", leading=22, textColor=BLACK)))
    S.append(Spacer(1, 4))
    deps = ", ".join(u["departamentos"]) if u["departamentos"] else "Todos (almacén central)"
    info = [[P("Usuario", CELLH), P(f'{u["name"]} (@{u["username"]})'), P("Perfil", CELLH), P(ctx["role_label"])],
            [P("Provincia / comarca", CELLH), P(u["provincia"]), P("Departamentos", CELLH), P(deps)]]
    t = Table(info, colWidths=[3.2 * cm, 5.6 * cm, 2.8 * cm, 5.8 * cm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), BLUE), ("BACKGROUND", (2, 0), (2, -1), BLUE),
                           ("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    S += [t, Spacer(1, 10)]

    recibidos = [i for i in items if i["status"] == "recibido"]
    pend = [i for i in items if i["status"] == "pendiente"]
    act = [l for l in loans if l["status"] == "activo"]
    dev = [l for l in loans if l["status"] == "devuelto"]
    can = [l for l in loans if l["status"] == "cancelado"]
    S.append(Paragraph("1. Resumen ejecutivo", H1))
    S.append(kpis([("Elementos registrados", len(items), BLUE), ("Recepción confirmada", len(recibidos), GREEN),
                   ("Pendientes de confirmar", len(pend), AMBER), ("Préstamos activos", len(act), BLACK),
                   ("Solicitudes / informes", len(requests) + len(reports), BLUE)]))
    pct = round(100 * len(recibidos) / len(items)) if items else 0
    S.append(Spacer(1, 6))
    S.append(Paragraph(f"De {len(items)} elementos asignados, <b>{pct}%</b> cuenta con confirmación de recepción "
                       f"mediante escaneo de código QR. Se registran {len(loans)} préstamos "
                       f"({len(dev)} devueltos, {len(can)} cancelados).", BODY))

    S.append(Paragraph("2. Análisis gráfico", H1))
    dl, dv = count_by(items, "departamento")
    row1 = Table([[pie("Estado de recepción", [("Recibido", len(recibidos), GREEN), ("Pendiente", len(pend), AMBER)]),
                   bars("Elementos por departamento", dl, dv)]], colWidths=[8.7 * cm, 8.7 * cm])
    tp = {}
    for i in items:
        tp[i["tipo"]] = tp.get(i["tipo"], 0) + 1
    names = {"equipo": "Equipos", "suministro": "Suministros", "medicamento": "Medicamentos"}
    row2 = Table([[pie("Tipo de elemento", [(names[k], v, c) for (k, v), c in zip(tp.items(), [BLUE, BLACK, RED])]),
                   pie("Estado de préstamos", [("Activos", len(act), BLUE), ("Devueltos", len(dev), GREEN),
                                               ("Cancelados", len(can), RED)])]], colWidths=[8.7 * cm, 8.7 * cm])
    S += [row1, row2]

    S.append(Paragraph("3. Equipos, suministros y medicamentos", H1))
    if items:
        rows = []
        for i in items:
            ok = i["status"] == "recibido"
            asig = f'{i["qr_key"]} · Cajas: {i["cajas"]} · Unidad por caja: {i["unidad_caja"]}' if i.get("cajas") else "—"
            recib = (f'{i["received_by_name"]} · {fdt(i["received_at"])}' +
                     (f' · QR {i["rec_qr"]}: Cajas {i["rec_cajas"]} · Unidad por caja {i["rec_unidad"]}'
                      if i.get("rec_qr") else "")) if ok else "—"
            rows.append([P(i["code"]), P(i["description"] + (f' ({i["med_name"]})' if i["med_name"] else "")),
                         P(i["to_name"]), P(f'{i["departamento"]} · {i["provincia"]}'), P(asig),
                         status_p("Recibido" if ok else "Pendiente", GREEN if ok else AMBER), P(recib)])
        S.append(table(["Código", "Descripción", "Asignado a", "Departamento · Provincia", "Asignación (QR)", "Estado",
                        "Recepción confirmada"], rows,
                       [2.1 * cm, 2.9 * cm, 2.0 * cm, 2.5 * cm, 2.6 * cm, 1.9 * cm, 3.4 * cm]))
    else:
        S.append(Paragraph("Sin registros.", SMALL))

    meds = [i for i in items if i["tipo"] == "medicamento" and i["expires"]]
    if meds:
        S.append(Paragraph("4. Control de vencimientos de medicamentos", H1))
        rows = []
        for m in sorted(meds, key=lambda x: x["expires"]):
            dl_ = (datetime.fromisoformat(m["expires"]).date() - gen.date()).days
            col, txt = (RED, "VENCIDO") if dl_ < 0 else (RED, f"{dl_} días") if dl_ <= 30 else (
                (AMBER, f"{dl_} días") if dl_ <= 90 else (GREEN, f"{dl_} días"))
            rows.append([P(m["med_name"]), P(m["code"]), P(m["departamento"]), P(fdt(m["expires"], False)),
                         status_p(txt, col)])
        S.append(table(["Medicamento", "Código", "Departamento", "Caducidad", "Días restantes"], rows,
                       [5.2 * cm, 3 * cm, 4.2 * cm, 2.6 * cm, 2.4 * cm]))

    S.append(Paragraph("5. Préstamos de equipos", H1))
    if loans:
        scol = {"activo": BLUE, "devuelto": GREEN, "cancelado": RED}
        rows = [[P(l["description"]), P(f'{l["from_name"]} (@{l["from_user"]})'),
                 P(f'{l["to_name"]} · {l["to_departamento"] or "Almacén"} · {l["to_provincia"]}'),
                 P(fdt(l["created"])), P(fdt(l["expected_return"])),
                 status_p(l["status"].capitalize(), scol[l["status"]])] for l in loans]
        S.append(table(["Equipo", "Presta", "Destinatario", "Registrado", "Devolución est.", "Estado"], rows,
                       [3.3 * cm, 3 * cm, 4.2 * cm, 2.4 * cm, 2.4 * cm, 2.1 * cm]))
    else:
        S.append(Paragraph("No se registran préstamos.", SMALL))

    S.append(Paragraph("6. Solicitudes de equipos o suministros" if requests else "6. Solicitudes", H1))
    if requests:
        rows = [[P(r["name"]), P(f'{r["departamento"]} · {r["provincia"]}'),
                 P(("Medicamento: " + r["med_name"]) if r["is_med"] else ("Equipo: " + r["description"])),
                 P(fdt(r["created"])), status_p(r["status"].capitalize(), AMBER)] for r in requests]
        S.append(table(["Solicitante", "Departamento · Provincia", "Detalle", "Fecha", "Estado"], rows,
                       [3.4 * cm, 4.2 * cm, 5.2 * cm, 2.8 * cm, 1.8 * cm]))
    else:
        S.append(Paragraph("Sin solicitudes.", SMALL))

    if reports:
        S.append(Paragraph("7. Informes solicitados", H1))
        rows = [[P(r["to_name"]), P(f'{r["departamento"]} · {r["provincia"]}'), P(r["description"]),
                 P(r["from_name"]), P(fdt(r["created"])),
                 status_p("Enviado" if r.get("estado") == "enviado" else "Solicitado",
                          GREEN if r.get("estado") == "enviado" else AMBER)] for r in reports]
        S.append(table(["Dirigido a", "Departamento · Provincia", "Descripción", "Solicitó", "Fecha", "Estado"], rows,
                       [2.8 * cm, 3.5 * cm, 4.4 * cm, 2.6 * cm, 2.2 * cm, 1.9 * cm]))
        for r in reports:
            if r.get("estado") == "enviado" and r.get("respuesta"):
                det = json.loads(r["respuesta"])
                S.append(Spacer(1, 6))
                S.append(Paragraph(f'<b>Informe enviado:</b> {escape(r["description"])} — {escape(r["departamento"])} '
                                   f'({escape(fdt(r["sent_at"]))})', BODY))
                S.append(Spacer(1, 3))
                drows = [[P(x["descripcion"]), status_p(x["estado"], GREEN if x["estado"] == "Recibido" else AMBER),
                          P(f'{x["qr_asignado"]} · Cajas {x["cajas"]} · Unidad por caja {x["unidad_caja"]}' if x.get("cajas") else "—"),
                          P(f'{x["qr_recibido"]} · Cajas {x["rec_cajas"]} · Unidad por caja {x["rec_unidad"]}' if x.get("qr_recibido") else "—"),
                          P(x.get("recibido_por"))] for x in det]
                S.append(table(["Elemento", "Estado", "Asignado", "QR recibido", "Recibió"], drows,
                               [4.4 * cm, 2 * cm, 4 * cm, 4 * cm, 3 * cm]))

    if events:
        S.append(Paragraph("8. Bitácora de eventos recientes (trazabilidad)", H1))
        rows = []
        for e in events:
            det = json.loads(e["detalle"])
            det.pop("sincronizado", None)
            rows.append([P(fdt(e["fecha"])), P(e["operacion"]), P(f'@{e["usuario"]}'),
                         P(", ".join(f"{k}: {v}" for k, v in det.items() if v not in (None, ""))[:110])])
        S.append(table(["Fecha", "Operación", "Usuario", "Detalle"], rows, [3 * cm, 5 * cm, 2.2 * cm, 7.2 * cm]))

    doc.build(S, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()
