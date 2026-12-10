"""MediSphere - Sistema centralizado de inventario hospitalario.
Golva Technology Company.

Ejecutar:  python app.py         (abrir http://127.0.0.1:5000)
Con datos de ejemplo:  python app.py --demo
"""
import io
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path

import segno
from flask import (Flask, Response, flash, g, jsonify, redirect, render_template,
                   request, send_file, session, url_for)
from markupsafe import Markup

from report import build_pdf

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "golva.db"

app = Flask(__name__)
# Clave nueva en cada ejecución: así cada vez que se corre el programa se muestra el logo de inicio
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(16)

PROVINCIAS = ["Bocas del Toro", "Chiriquí", "Coclé", "Colón", "Darién", "Herrera",
              "Los Santos", "Panamá", "Panamá Oeste", "Veraguas",
              "Comarca Emberá-Wounaan", "Comarca Guna Yala", "Comarca Ngäbe-Buglé"]
DEPARTAMENTOS = ["Farmacia", "Urgencias", "Cirugía", "Pediatría", "Cardiología", "Radiología",
                 "Laboratorio Clínico", "Ginecología y Obstetricia", "Medicina Interna",
                 "Unidad de Cuidados Intensivos (UCI)"]
ROLES = {"almacen": "Personal de almacén y administración",
         "salud": "Personal de salud o trabajadores sanitarios"}
TIPOS = {"equipo": "Equipo médico", "suministro": "Suministro", "medicamento": "Medicamento"}


# Catálogo de los 4 códigos QR de la demo: (texto que contiene cada QR, cajas, unidades por caja)
QR_CATALOG = {
    "Q1": {"match": ["REGISTRO-DEMO-001"], "cajas": 4, "unidad": 100},
    "Q2": {"match": ["DEMO-2026-002"], "cajas": 5, "unidad": 400},
    "Q3": {"match": ["CONTACTO DE PRUEBA"], "cajas": 1, "unidad": 100},
    "Q4": {"match": ["TEST-004"], "cajas": 1, "unidad": 1},
}


def qr_match(raw):
    """Devuelve 'Q1'..'Q4' si el texto leído corresponde a uno de los 4 QR, si no None."""
    t = " ".join((raw or "").upper().split())
    if t in QR_CATALOG:
        return t
    for key, info in QR_CATALOG.items():
        if any(m in t for m in info["match"]):
            return key
    return None


def qr_info(key):
    return dict(QR_CATALOG[key], key=key) if key in QR_CATALOG else None


# ------------------------------------------------------------------ Base de datos
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_e):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def q(sql, args=()):
    return get_db().execute(sql, args).fetchall()


def run(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


def now_iso(delta=timedelta()):
    return (datetime.now() + delta).isoformat(timespec="seconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE, tipo TEXT, med_name TEXT, expires TEXT,
  arrival_date TEXT, to_name TEXT, to_cedula TEXT, departamento TEXT, provincia TEXT, to_username TEXT,
  description TEXT, from_user TEXT, from_name TEXT, from_cedula TEXT,
  status TEXT DEFAULT 'pendiente', received_at TEXT, received_by_name TEXT, received_by_user TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS requests(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, cedula TEXT, departamento TEXT, provincia TEXT,
  username TEXT, is_med INTEGER, med_name TEXT, description TEXT, status TEXT DEFAULT 'pendiente', created TEXT);
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY AUTOINCREMENT, to_name TEXT, to_username TEXT, provincia TEXT, departamento TEXT,
  description TEXT, from_user TEXT, from_name TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS loans(
  id INTEGER PRIMARY KEY AUTOINCREMENT, from_user TEXT, from_role TEXT, from_name TEXT, from_provincia TEXT,
  to_role TEXT, to_name TEXT, to_cedula TEXT, to_provincia TEXT, to_departamento TEXT, to_username TEXT,
  description TEXT, expected_return TEXT, status TEXT DEFAULT 'activo', created TEXT, closed TEXT);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE, nombre TEXT, role TEXT, provincia TEXT,
  departamentos TEXT, estado TEXT DEFAULT 'activo', origen TEXT DEFAULT 'registro', created TEXT, last_login TEXT);
CREATE TABLE IF NOT EXISTS sns_sync(
  id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT, usuario TEXT, registros INTEGER, folio TEXT, estado TEXT,
  latencia_ms INTEGER, request_json TEXT, response_json TEXT);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT, operacion TEXT, usuario TEXT, rol TEXT,
  provincia TEXT, departamento TEXT, detalle TEXT);
"""


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    # migraciones ligeras (bases creadas con versiones anteriores)
    for table, cols in {"items": ["qr_key TEXT", "cajas INTEGER", "unidad_caja INTEGER", "rec_qr TEXT",
                                  "rec_cajas INTEGER", "rec_unidad INTEGER"],
                        "reports": ["estado TEXT DEFAULT 'solicitado'", "sent_at TEXT", "sent_by TEXT",
                                    "respuesta TEXT"]}.items():
        have = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        for c in cols:
            if c.split()[0] not in have:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {c}")
    db.commit()
    db.close()


def log(op, detalle, provincia=None, departamento=None, user=None):
    u = user or session.get("user") or {}
    run("INSERT INTO audit(fecha,operacion,usuario,rol,provincia,departamento,detalle) VALUES(?,?,?,?,?,?,?)",
        (now_iso(), op, u.get("username", "sistema"), u.get("role", ""),
         provincia or u.get("provincia"), departamento or ", ".join(u.get("departamentos", [])),
         json.dumps(dict(detalle, sincronizado=session.get("online", True)), ensure_ascii=False)))


# ------------------------------------------------------------------ Sesión / permisos
def current_user():
    return session.get("user")


def login_required(role=None):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            u = current_user()
            if not u:
                return redirect(url_for("login"))
            if u["role"] == "almacen" and not u.get("name"):
                return redirect(url_for("identificar"))
            if role and u["role"] != role:
                flash("Su perfil no tiene acceso a ese módulo.")
                return redirect(url_for("dashboard"))
            return fn(*a, **kw)
        return wrapper
    return deco


def jerr(msg, code=400):
    return jsonify(ok=False, error=msg), code


def jok(redirect_to=None, message=None):
    return jsonify(ok=True, redirect=redirect_to, message=message)


def form_get(*names):
    vals = [request.form.get(n, "").strip() for n in names]
    return vals


# ------------------------------------------------------------------ Visibilidad de datos
def in_clause(values):
    return "(" + ",".join("?" * len(values)) + ")"


def visible_items(u):
    if u["role"] == "salud":
        deps = u["departamentos"]
        return q(f"SELECT * FROM items WHERE provincia=? AND departamento IN {in_clause(deps)} ORDER BY id DESC",
                 [u["provincia"], *deps])
    return q("SELECT * FROM items WHERE provincia=? OR from_user=? ORDER BY id DESC",
             [u["provincia"], u["username"]])


def visible_loans(u):
    if u["role"] == "salud":
        deps = u["departamentos"]
        return q(f"""SELECT * FROM loans WHERE from_user=? OR
                     (to_role='salud' AND to_provincia=? AND to_departamento IN {in_clause(deps)}) ORDER BY id DESC""",
                 [u["username"], u["provincia"], *deps])
    return q("""SELECT * FROM loans WHERE from_user=? OR (to_role='almacen' AND to_provincia=?)
                ORDER BY id DESC""", [u["username"], u["provincia"]])


def visible_reports(u):
    if u["role"] == "salud":
        deps = u["departamentos"]
        return q(f"SELECT * FROM reports WHERE provincia=? AND departamento IN {in_clause(deps)} ORDER BY id DESC",
                 [u["provincia"], *deps])
    return q("SELECT * FROM reports WHERE from_user=? ORDER BY id DESC", [u["username"]])


def visible_requests(u):
    if u["role"] == "almacen":
        return q("SELECT * FROM requests ORDER BY id DESC")
    return q("SELECT * FROM requests WHERE username=? ORDER BY id DESC", [u["username"]])


def visible_audit(u, limit=200):
    if u["role"] == "almacen":
        return q("SELECT * FROM audit ORDER BY id DESC LIMIT ?", [limit])
    deps = u["departamentos"]
    return q(f"""SELECT * FROM audit WHERE provincia=? AND (usuario=? OR departamento IN {in_clause(deps)})
                 ORDER BY id DESC LIMIT ?""", [u["provincia"], u["username"], *deps, limit])


def valid_date(text):
    """True si el texto es una fecha ISO válida (AAAA-MM-DD)."""
    try:
        datetime.fromisoformat(text or "")
        return True
    except ValueError:
        return False


def days_left(expires):
    return (datetime.fromisoformat(expires).date() - datetime.now().date()).days


def alert_count(u):
    if u["role"] == "salud":
        pend = sum(1 for i in visible_items(u) if i["status"] == "pendiente")
        return pend + len(visible_reports(u))
    return (len(visible_requests(u)) + sum(1 for i in visible_items(u) if i["status"] == "recibido")
            + sum(1 for r in visible_reports(u) if r["estado"] == "enviado"))


def menu_for(u):
    if u["role"] == "almacen":
        return [("mercancia", "package-plus", "blue", "Asignar<br>mercancía"),
                ("informe", "file-text", "emerald", "Solicitar<br>informe"),
                ("prestamos", "folder-sync", "purple", "Gestión de<br>préstamos"),
                ("alertas", "bell", "amber", "Alertas"),
                ("vencimientos", "clock", "red", "Alerta de<br>vencimiento"),
                ("auditoria", "clipboard-check", "emerald", "Registro de<br>auditoría"),
                ("usuarios", "users", "blue", "Administración<br>de usuarios"),
                ("sns", "globe", "purple", "Integración<br>Sistema Nacional de Salud")]
    return [("asignaciones", "inbox", "blue", "Mis equipos y<br>suministros"),
            ("solicitud", "hand-helping", "emerald", "Hacer solicitud<br>de equipos"),
            ("prestamos", "folder-sync", "purple", "Gestión de<br>préstamos"),
            ("alertas", "bell", "amber", "Alertas"),
            ("vencimientos", "clock", "red", "Alerta de<br>vencimiento"),
            ("auditoria", "clipboard-check", "emerald", "Registro de<br>auditoría")]


ACTIVE_ALIAS = {"mercancia_ok": "mercancia", "confirmar": "alertas", "prestamo_nuevo": "prestamos",
                "usuario_nuevo": "usuarios", "usuario_accion": "usuarios", "sns_sync": "sns"}


# ------------------------------------------------------------------ Plantillas
def icon(name, cls="w-5"):
    svg = _icon_cache.get(name)
    if svg is None:
        raw = (BASE_DIR / "static" / "icons" / f"{name}.svg").read_text(encoding="utf-8")
        raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S).strip()
        raw = re.sub(r"<svg[^>]*>", '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
                     'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">',
                     raw, count=1)
        svg = _icon_cache[name] = raw
    return Markup(svg.replace("<svg", f'<svg class="icon {cls}"', 1))


_icon_cache = {}
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]


def fmt_dt(iso):
    if not iso:
        return "—"
    d = datetime.fromisoformat(iso)
    return f"{d.day:02d} {MESES[d.month - 1]} {d.year}, {d:%H:%M}"


def fmt_d(iso):
    if not iso:
        return "—"
    d = datetime.fromisoformat(iso)
    return f"{d.day:02d} {MESES[d.month - 1]} {d.year}"


app.jinja_env.filters.update(fmt_dt=fmt_dt, fmt_d=fmt_d)
app.jinja_env.globals.update(icon=icon, PROVINCIAS=PROVINCIAS, DEPARTAMENTOS=DEPARTAMENTOS,
                             ROLES=ROLES, TIPOS=TIPOS, days_left=days_left,
                             QR_JS={k: dict(v) for k, v in QR_CATALOG.items()})


@app.context_processor
def inject():
    logo = "logo.png" if (BASE_DIR / "static" / "logo.png").exists() else "logo.svg"
    u = current_user()
    ready = bool(u and (u["role"] == "salud" or u.get("name")))
    return {"user": u, "is_online": session.get("online", True), "view": session.get("view", "desktop"),
            "logo_file": logo, "menu": menu_for(u) if ready else [], "alert_n": alert_count(u) if ready else 0,
            "active_ep": ACTIVE_ALIAS.get(request.endpoint, request.endpoint)}


def safe_next(url):
    return url if url and url.startswith("/") and not url.startswith("//") else "/"


# ------------------------------------------------------------------ Acceso
@app.route("/view/<mode>")
def set_view(mode):
    mode = "mobile" if mode == "mobile" else "desktop"
    session["view"] = mode
    nxt = safe_next(request.args.get("next"))
    if mode == "mobile" and not session.get("splash_mobile"):
        # primera vez en vista móvil: pantalla negra con logo dentro del marco del teléfono
        session["splash_mobile"] = True
        return redirect(url_for("splash", next=nxt))
    return redirect(nxt)


@app.route("/splash")
def splash():
    return render_template("splash.html", nxt=safe_next(request.args.get("next")) if request.args.get("next") else "")


@app.route("/splash/done")
def splash_done():
    session["splash"] = True
    nxt = request.args.get("next")
    return redirect(safe_next(nxt) if nxt else url_for("login"))


def upsert_user(username, role, prov, deps):
    if q("SELECT 1 FROM users WHERE username=?", [username]):
        run("UPDATE users SET role=?, provincia=?, departamentos=?, last_login=? WHERE username=?",
            (role, prov, ", ".join(deps), now_iso(), username))
    else:
        run("INSERT INTO users(username,nombre,role,provincia,departamentos,estado,origen,created,last_login)"
            " VALUES(?,?,?,?,?,'activo','registro',?,?)", (username, username, role, prov, ", ".join(deps),
                                                          now_iso(), now_iso()))


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user():
        return redirect(url_for("dashboard"))
    if not session.get("splash"):
        return redirect(url_for("splash"))
    error = None
    if request.method == "POST":
        role = request.form.get("role", "")
        prov = request.form.get("provincia", "")
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        deps = [d for d in request.form.getlist("departamentos") if d in DEPARTAMENTOS]
        if role not in ROLES:
            error = "Seleccione el tipo de personal."
        elif prov not in PROVINCIAS:
            error = "Seleccione la provincia o comarca."
        elif not username or not password.strip():
            error = "Por favor, ingrese usuario y contraseña."
        elif role == "salud" and not 1 <= len(deps) <= 3:
            error = "Seleccione entre 1 y 3 departamentos donde trabaja."
        elif (q("SELECT estado FROM users WHERE username=?", [username]) or [{"estado": "activo"}])[0]["estado"] == "bloqueado":
            error = "Este usuario fue bloqueado por el administrador del sistema."
        else:
            upsert_user(username, role, prov, deps if role == "salud" else [])
            session["user"] = {"role": role, "provincia": prov, "username": username,
                               "departamentos": deps if role == "salud" else [], "name": "", "cedula": ""}
            session["online"] = True
            if role == "salud":
                session["user"]["name"] = username
                log("LOGIN", {"perfil": ROLES[role]})
                return redirect(url_for("dashboard"))
            return redirect(url_for("identificar"))
    return render_template("login.html", error=error, f=request.form)


@app.route("/identificar", methods=["GET", "POST"])
def identificar():
    u = current_user()
    if not u or u["role"] != "almacen":
        return redirect(url_for("login"))
    if request.method == "POST":
        name, cedula = form_get("name", "cedula")
        if not name or not cedula:
            return render_template("identificar.html", error="Ingrese su nombre y cédula.")
        u["name"], u["cedula"] = name, cedula
        session["user"] = u
        log("LOGIN", {"perfil": ROLES["almacen"], "nombre": name, "cedula": cedula})
        return redirect(url_for("accion"))
    return render_template("identificar.html", error=None)


@app.route("/accion")
@login_required("almacen")
def accion():
    return render_template("accion.html")


@app.route("/logout")
def logout():
    keep = {k: session.get(k) for k in ("splash", "splash_mobile", "view") if session.get(k)}
    session.clear()
    session.update(keep)
    return redirect(url_for("login"))


@app.route("/toggle-connection", methods=["POST"])
@login_required()
def toggle_connection():
    session["online"] = not session.get("online", True)
    return redirect(request.referrer or url_for("dashboard"))


# ------------------------------------------------------------------ Inicio
@app.route("/")
@login_required()
def dashboard():
    u = current_user()
    items = visible_items(u)
    pend = sum(1 for i in items if i["status"] == "pendiente")
    loans = sum(1 for l in visible_loans(u) if l["status"] == "activo")
    if u["role"] == "almacen":
        stats = [("Registrados", len(items)), ("Confirmados", len(items) - pend), ("Pendientes", pend),
                 ("Préstamos", loans)]
    else:
        due = sum(1 for i in items if i["tipo"] == "medicamento" and i["expires"] and i["status"] == "recibido"
                  and days_left(i["expires"]) <= 30)
        stats = [("Asignados", len(items)), ("Por confirmar", pend), ("Préstamos", loans), ("Por vencer", due)]
    return render_template("dashboard.html", cards=menu_for(u), alerts=alert_count(u), stats=stats)


# ------------------------------------------------------------------ QR
@app.route("/qr/<code>.svg")
def qr_svg(code):
    buf = io.BytesIO()
    segno.make(code, error="m", micro=False).save(buf, kind="svg", scale=8, border=2, xmldecl=False)
    return Response(buf.getvalue(), mimetype="image/svg+xml")


# ------------------------------------------------------------------ Almacén: mercancía e informes
@app.route("/mercancia", methods=["GET", "POST"])
@login_required("almacen")
def mercancia():
    u = current_user()
    if request.method == "GET":
        return render_template("mercancia.html", hoy=datetime.now().date().isoformat())
    arrival, to_name, to_cedula, depto, prov, to_user, desc, code, tipo = form_get(
        "arrival_date", "to_name", "to_cedula", "departamento", "provincia", "to_username",
        "description", "code", "tipo")
    med_name, expires = form_get("med_name", "expires")
    if not all([arrival, to_name, to_cedula, depto, prov, to_user, desc, code]) or tipo not in TIPOS:
        return jerr("Complete todos los campos obligatorios y escanee el código QR.")
    qk = qr_match(code)
    if not qk:
        return jerr("QR no reconocido. Escanee uno de los 4 códigos autorizados (Q1, Q2, Q3 o Q4).")
    info = qr_info(qk)
    if not (valid_date(arrival) and (tipo != "medicamento" or valid_date(expires))):
        return jerr("Fecha inválida. Use el formato AAAA-MM-DD.")
    if depto not in DEPARTAMENTOS or prov not in PROVINCIAS:
        return jerr("Departamento o provincia inválidos.")
    if tipo == "medicamento" and not (med_name and expires):
        return jerr("Para medicamentos indique el nombre y la fecha de caducidad.")
    code = f"{qk}-{secrets.token_hex(3).upper()}"
    item_id = run("""INSERT INTO items(code,tipo,med_name,expires,arrival_date,to_name,to_cedula,departamento,provincia,
                     to_username,description,from_user,from_name,from_cedula,status,created,qr_key,cajas,unidad_caja)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (code, tipo, med_name or None, expires or None, arrival, to_name, to_cedula, depto, prov,
                   to_user, desc, u["username"], u["name"], u["cedula"], "pendiente", now_iso(),
                   qk, info["cajas"], info["unidad"]))
    log("ASIGNAR_MERCANCIA", {"codigo": code, "qr": qk, "cajas": info["cajas"], "unidad_por_caja": info["unidad"],
                              "unidades_totales": info["cajas"] * info["unidad"], "tipo": tipo, "descripcion": desc,
                              "destinatario": to_name, "departamento": depto, "provincia": prov}, prov, depto)
    return jok(url_for("mercancia_ok", item_id=item_id), "Mercancía asignada")


@app.route("/mercancia/<int:item_id>")
@login_required("almacen")
def mercancia_ok(item_id):
    item = q("SELECT * FROM items WHERE id=?", [item_id])
    if not item:
        return redirect(url_for("dashboard"))
    return render_template("mercancia_ok.html", item=item[0])


@app.route("/informe", methods=["GET", "POST"])
@login_required("almacen")
def informe():
    u = current_user()
    if request.method == "GET":
        return render_template("informe.html")
    to_name, to_user, prov, depto, desc = form_get("to_name", "to_username", "provincia", "departamento",
                                                   "description")
    if not all([to_name, to_user, prov, depto, desc]):
        return jerr("Complete todos los campos.")
    if depto not in DEPARTAMENTOS or prov not in PROVINCIAS:
        return jerr("Departamento o provincia inválidos.")
    run("INSERT INTO reports(to_name,to_username,provincia,departamento,description,from_user,from_name,created)"
        " VALUES(?,?,?,?,?,?,?,?)", (to_name, to_user, prov, depto, desc, u["username"], u["name"], now_iso()))
    log("SOLICITAR_INFORME", {"dirigido_a": to_name, "descripcion": desc}, prov, depto)
    return jok(url_for("dashboard"), "Solicitud de informe enviada")


@app.route("/informe/<int:rep_id>/enviar", methods=["POST"])
@login_required("salud")
def informe_enviar(rep_id):
    u = current_user()
    rep_ = next((r for r in visible_reports(u) if r["id"] == rep_id), None)
    if not rep_ or rep_["estado"] == "enviado":
        flash("Ese informe no está disponible o ya fue enviado.")
        return redirect(url_for("alertas", tab="informes"))
    rows = []
    for i in visible_items(u):
        if i["departamento"] != rep_["departamento"]:
            continue
        rows.append({"codigo": i["code"], "descripcion": i["med_name"] or i["description"], "tipo": i["tipo"],
                     "estado": "Recibido" if i["status"] == "recibido" else "Pendiente",
                     "qr_asignado": i["qr_key"], "cajas": i["cajas"], "unidad_caja": i["unidad_caja"],
                     "qr_recibido": i["rec_qr"], "rec_cajas": i["rec_cajas"], "rec_unidad": i["rec_unidad"],
                     "recibido_por": i["received_by_name"], "recibido_en": i["received_at"]})
    run("UPDATE reports SET estado='enviado', sent_at=?, sent_by=?, respuesta=? WHERE id=?",
        (now_iso(), u["name"], json.dumps(rows, ensure_ascii=False), rep_id))
    log("ENVIAR_INFORME", {"informe": rep_["description"], "enviado_a": rep_["from_name"], "elementos": len(rows),
                           "recibidos": sum(1 for r in rows if r["estado"] == "Recibido")},
        rep_["provincia"], rep_["departamento"])
    flash("Informe enviado al personal de almacén.")
    return redirect(url_for("alertas", tab="informes"))


# ------------------------------------------------------------------ Salud: asignaciones, solicitudes, confirmación
@app.route("/asignaciones")
@login_required("salud")
def asignaciones():
    return render_template("asignaciones.html", items=visible_items(current_user()))


@app.route("/confirmar/<int:item_id>", methods=["GET", "POST"])
@login_required("salud")
def confirmar(item_id):
    u = current_user()
    item = next((i for i in visible_items(u) if i["id"] == item_id), None)
    if not item:
        flash("Ese elemento no está asignado a su provincia y departamento.")
        return redirect(url_for("alertas"))
    if request.method == "GET":
        return render_template("confirmar.html", item=item)
    if item["status"] == "recibido":
        return jerr("Este elemento ya fue confirmado.")
    name, username, code = form_get("name", "username", "code")
    if not (name and username and code):
        return jerr("Ingrese su nombre, usuario y escanee el código QR.")
    qk = qr_match(code)
    if not qk:
        return jerr("QR no reconocido. Escanee uno de los 4 códigos autorizados (Q1, Q2, Q3 o Q4).")
    info = qr_info(qk)
    run("""UPDATE items SET status='recibido', received_at=?, received_by_name=?, received_by_user=?,
           rec_qr=?, rec_cajas=?, rec_unidad=? WHERE id=?""",
        (now_iso(), name, username, qk, info["cajas"], info["unidad"], item_id))
    log("CONFIRMAR_RECEPCION", {"codigo": item["code"], "descripcion": item["description"], "recibido_por": name,
                                "qr_recibido": qk, "cajas": info["cajas"], "unidad_por_caja": info["unidad"],
                                "unidades_totales": info["cajas"] * info["unidad"],
                                "coincide_con_asignado": (item["qr_key"] == qk) if item["qr_key"] else None},
        item["provincia"], item["departamento"])
    return jok(url_for("alertas"), "Recepción enviada")


@app.route("/solicitud", methods=["GET", "POST"])
@login_required("salud")
def solicitud():
    u = current_user()
    if request.method == "GET":
        return render_template("solicitud.html")
    name, cedula, depto, username, is_med, med_name, desc = form_get(
        "name", "cedula", "departamento", "username", "is_med", "med_name", "description")
    if not all([name, cedula, depto, username]) or is_med not in ("si", "no"):
        return jerr("Complete todos los campos.")
    if depto not in u["departamentos"]:
        return jerr("Seleccione uno de sus departamentos.")
    if is_med == "si" and not med_name:
        return jerr("Indique el nombre del medicamento.")
    if is_med == "no" and not desc:
        return jerr("Describa el equipo que solicita.")
    run("""INSERT INTO requests(name,cedula,departamento,provincia,username,is_med,med_name,description,created)
           VALUES(?,?,?,?,?,?,?,?,?)""",
        (name, cedula, depto, u["provincia"], username, 1 if is_med == "si" else 0, med_name, desc, now_iso()))
    log("SOLICITUD_EQUIPOS", {"medicamento": med_name if is_med == "si" else None, "descripcion": desc,
                              "solicitante": name}, u["provincia"], depto)
    return jok(url_for("dashboard"), "Solicitud enviada")


# ------------------------------------------------------------------ Alertas
@app.route("/alertas")
@login_required()
def alertas():
    u = current_user()
    items = visible_items(u)
    if u["role"] == "salud":
        tab = "informes" if request.args.get("tab") == "informes" else "confirmar"
        data = {"pendientes": [i for i in items if i["status"] == "pendiente"],
                "informes": visible_reports(u)}
    else:
        tab = request.args.get("tab") if request.args.get("tab") in ("pendientes", "solicitudes", "informes") else "recibidos"
        infs = []
        for r in visible_reports(u):
            r = dict(r)
            r["rows"] = json.loads(r["respuesta"]) if r.get("respuesta") else []
            infs.append(r)
        data = {"informes": infs,
                "recibidos": [i for i in items if i["status"] == "recibido"],
                "pendientes": [i for i in items if i["status"] == "pendiente"],
                "solicitudes": visible_requests(u)}
    return render_template("alertas.html", tab=tab, d=data)


@app.route("/vencimientos")
@login_required()
def vencimientos():
    u = current_user()
    meds = [i for i in visible_items(u) if i["tipo"] == "medicamento" and i["expires"]
            and (u["role"] == "almacen" or i["status"] == "recibido")]
    rows = sorted(({**dict(m), "days": days_left(m["expires"])} for m in meds), key=lambda r: r["days"])
    return render_template("vencimientos.html", rows=rows)


# ------------------------------------------------------------------ Préstamos
@app.route("/prestamos")
@login_required()
def prestamos():
    u = current_user()
    tab = request.args.get("tab", "registrar")
    if tab not in ("registrar", "activos", "historial"):
        tab = "registrar"
    loans = [dict(l, overdue=bool(l["expected_return"]) and l["status"] == "activo"
                  and datetime.fromisoformat(l["expected_return"]) < datetime.now(),
                  mine=l["from_user"] == u["username"]) for l in visible_loans(u)]
    activos = [l for l in loans if l["status"] == "activo"]
    return render_template("prestamos.html", tab=tab, activos=activos,
                           historial=[l for l in loans if l["status"] != "activo"],
                           overdue=sum(1 for l in activos if l["overdue"]))


@app.route("/prestamos/nuevo", methods=["POST"])
@login_required()
def prestamo_nuevo():
    u = current_user()
    to_role = request.form.get("to_role", "salud") if u["role"] == "salud" else "salud"
    to_role = to_role if to_role in ("salud", "almacen") else "salud"
    to_name, to_cedula, prov, depto, to_user, desc, ret = form_get(
        "to_name", "to_cedula", "provincia", "departamento", "to_username", "description", "expected_return")
    if not all([to_name, to_cedula, prov, to_user, desc]) or prov not in PROVINCIAS:
        return jerr("Complete todos los campos.")
    if to_role == "salud" and depto not in DEPARTAMENTOS:
        return jerr("Seleccione el departamento de destino.")
    if to_role == "almacen":
        depto = ""
    if ret:
        try:
            datetime.fromisoformat(ret)
        except ValueError:
            return jerr("Fecha de devolución inválida.")
    run("""INSERT INTO loans(from_user,from_role,from_name,from_provincia,to_role,to_name,to_cedula,to_provincia,
           to_departamento,to_username,description,expected_return,status,created)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (u["username"], u["role"], u["name"], u["provincia"], to_role, to_name, to_cedula, prov, depto, to_user,
         desc, ret or None, "activo", now_iso()))
    log("PRESTAMO_REGISTRAR", {"para": to_name, "descripcion": desc, "destino": ROLES[to_role]}, prov, depto)
    return jok(url_for("prestamos", tab="activos"), "Préstamo enviado")


@app.route("/prestamos/<int:loan_id>/<accion>", methods=["POST"])
@login_required()
def prestamo_accion(loan_id, accion):
    u = current_user()
    rows = q("SELECT * FROM loans WHERE id=? AND from_user=? AND status='activo'", [loan_id, u["username"]])
    if rows and accion in ("devolver", "cancelar"):
        status = "devuelto" if accion == "devolver" else "cancelado"
        run("UPDATE loans SET status=?, closed=? WHERE id=?", (status, now_iso(), loan_id))
        log("PRESTAMO_" + status.upper(), {"id": loan_id, "descripcion": rows[0]["description"]},
            rows[0]["to_provincia"], rows[0]["to_departamento"])
    return redirect(url_for("prestamos", tab="activos" if accion == "devolver" else "historial"))


# ------------------------------------------------------------------ Administración de usuarios (solo almacén)
PERMISOS = [("Asignar mercancía y solicitar informes", True, False),
            ("Confirmar recepción con QR", False, True),
            ("Hacer solicitudes de equipos", False, True),
            ("Gestión de préstamos", True, True),
            ("Alertas, vencimientos y auditoría PDF", True, True),
            ("Administración de usuarios", True, False),
            ("Integración con el Sistema Nacional de Salud", True, False)]


@app.route("/usuarios")
@login_required("almacen")
def usuarios():
    rows = q("SELECT * FROM users ORDER BY id DESC")
    return render_template("usuarios.html", rows=rows, permisos=PERMISOS,
                           total=len(rows), activos=sum(1 for r in rows if r["estado"] == "activo"))


@app.route("/usuarios/nuevo", methods=["POST"])
@login_required("almacen")
def usuario_nuevo():
    username, nombre, role, prov = form_get("username", "nombre", "role", "provincia")
    deps = [d for d in request.form.getlist("departamentos") if d in DEPARTAMENTOS]
    if not username or not nombre:
        return jerr("Ingrese el usuario y el nombre.")
    if role not in ROLES or prov not in PROVINCIAS:
        return jerr("Seleccione el perfil y la provincia.")
    if role == "salud" and not 1 <= len(deps) <= 3:
        return jerr("Seleccione entre 1 y 3 departamentos.")
    if q("SELECT 1 FROM users WHERE username=?", [username]):
        return jerr("Ese nombre de usuario ya existe.")
    run("INSERT INTO users(username,nombre,role,provincia,departamentos,estado,origen,created)"
        " VALUES(?,?,?,?,?,'activo','administrador',?)",
        (username, nombre, role, prov, ", ".join(deps) if role == "salud" else "", now_iso()))
    log("USUARIO_CREAR", {"usuario": username, "perfil": ROLES[role], "provincia": prov,
                          "departamentos": deps})
    return jok(url_for("usuarios"), "Usuario creado")


@app.route("/usuarios/<int:uid>/<accion>", methods=["POST"])
@login_required("almacen")
def usuario_accion(uid, accion):
    row = q("SELECT * FROM users WHERE id=?", [uid])
    if not row or accion not in ("bloquear", "activar", "eliminar"):
        return redirect(url_for("usuarios"))
    row = row[0]
    if row["username"] == current_user()["username"]:
        flash("No puede modificar su propio usuario.")
        return redirect(url_for("usuarios"))
    if accion == "eliminar":
        run("DELETE FROM users WHERE id=?", [uid])
    else:
        run("UPDATE users SET estado=? WHERE id=?", ("bloqueado" if accion == "bloquear" else "activo", uid))
    log("USUARIO_" + accion.upper(), {"usuario": row["username"], "perfil": ROLES.get(row["role"], row["role"])})
    flash({"bloquear": "Usuario bloqueado.", "activar": "Usuario activado.", "eliminar": "Usuario eliminado."}[accion])
    return redirect(url_for("usuarios"))


# ------------------------------------------------------------------ Integración simulada con el Sistema Nacional de Salud
SNS_URL = "https://api.sns.gob.pa/v1/inventario"   # dirección ficticia (simulación académica)


def sns_mock_receive(payload):
    """Simula el servicio web del sistema nacional: valida, 'acepta' y devuelve un folio."""
    time.sleep(0.35)
    inv = payload.get("inventario", [])
    obs = [r["codigo"] for r in inv if not r.get("qr")]
    return {"estado": "ACEPTADO" if not obs else "ACEPTADO_CON_OBSERVACIONES",
            "folio": f"SNS-{datetime.now():%Y%m%d}-{secrets.token_hex(3).upper()}",
            "recibidos": len(inv), "observados": obs,
            "mensaje": "Inventario registrado en el Sistema Nacional de Salud (simulación)",
            "timestamp": now_iso()}


@app.route("/api/sns/v1/estado")
def sns_api_estado():
    return jsonify(servicio="Sistema Nacional de Salud (simulado)", version="v1", estado="operativo",
                   timestamp=now_iso())


@app.route("/api/sns/v1/inventario", methods=["POST"])
def sns_api_inventario():
    if request.headers.get("X-API-Key") != "GOLVA-DEMO-KEY":
        return jsonify(error="API key inválida"), 401
    return jsonify(sns_mock_receive(request.get_json(silent=True) or {}))


@app.route("/sns")
@login_required("almacen")
def sns():
    hist = q("SELECT * FROM sns_sync ORDER BY id DESC LIMIT 15")
    last = next((h for h in hist if h["response_json"]), None)
    return render_template("sns.html", hist=hist, last=last, url=SNS_URL, n_items=len(visible_items(current_user())),
                           queued=sum(1 for h in hist if h["estado"] == "en cola"))


@app.route("/sns/sincronizar", methods=["POST"])
@login_required("almacen")
def sns_sync():
    u = current_user()
    inv = [{"codigo": i["code"], "descripcion": i["med_name"] or i["description"], "tipo": i["tipo"],
            "departamento": i["departamento"], "provincia": i["provincia"], "qr": i["rec_qr"] or i["qr_key"],
            "cajas": i["cajas"], "unidad_por_caja": i["unidad_caja"],
            "unidades_totales": (i["cajas"] or 0) * (i["unidad_caja"] or 0),
            "estado": i["status"], "caducidad": i["expires"]} for i in visible_items(u)]
    payload = {"sistema_origen": "MediSphere - Golva Technology Company", "usuario": u["username"],
               "responsable": u["name"], "provincia": u["provincia"], "fecha": now_iso(), "inventario": inv}
    if not session.get("online", True):
        run("INSERT INTO sns_sync(fecha,usuario,registros,folio,estado,latencia_ms,request_json,response_json)"
            " VALUES(?,?,?,?,?,?,?,?)", (now_iso(), u["username"], len(inv), None, "en cola", 0,
                                         json.dumps(payload, ensure_ascii=False, indent=2), None))
        log("SNS_EN_COLA", {"registros": len(inv)})
        flash("Sin conexión: la sincronización quedó en cola y se enviará al reconectar.")
        return redirect(url_for("sns"))
    t0 = time.time()
    resp = sns_mock_receive(payload)
    ms = int((time.time() - t0) * 1000)
    run("UPDATE sns_sync SET estado='sincronizado (cola)' WHERE estado='en cola'")
    run("INSERT INTO sns_sync(fecha,usuario,registros,folio,estado,latencia_ms,request_json,response_json)"
        " VALUES(?,?,?,?,?,?,?,?)", (now_iso(), u["username"], len(inv), resp["folio"], resp["estado"], ms,
                                     json.dumps(payload, ensure_ascii=False, indent=2),
                                     json.dumps(resp, ensure_ascii=False, indent=2)))
    log("SNS_SINCRONIZAR", {"registros": len(inv), "folio": resp["folio"], "estado": resp["estado"]})
    flash(f"Inventario enviado al Sistema Nacional de Salud. Folio {resp['folio']}.")
    return redirect(url_for("sns"))


# ------------------------------------------------------------------ Auditoría
def scope(u):
    return {"items": [dict(i) for i in visible_items(u)], "loans": [dict(l) for l in visible_loans(u)],
            "requests": [dict(r) for r in visible_requests(u)], "reports": [dict(r) for r in visible_reports(u)],
            "events": [dict(e) for e in visible_audit(u, 25)]}


@app.route("/auditoria")
@login_required()
def auditoria():
    u = current_user()
    s = scope(u)
    stats = [("Elementos", len(s["items"])),
             ("Recibidos", sum(1 for i in s["items"] if i["status"] == "recibido")),
             ("Pendientes", sum(1 for i in s["items"] if i["status"] == "pendiente")),
             ("Préstamos", len(s["loans"]))]
    logs = []
    for e in visible_audit(u, 60):
        d = dict(e)
        d["detalle_txt"] = json.dumps(json.loads(e["detalle"]), indent=2, ensure_ascii=False)
        logs.append(d)
    return render_template("auditoria.html", stats=stats, logs=logs)


@app.route("/auditoria/pdf")
@login_required()
def auditoria_pdf():
    u = current_user()
    s = scope(u)
    log("DESCARGAR_INFORME_PDF", {"elementos": len(s["items"]), "prestamos": len(s["loans"])})
    pdf = build_pdf({"user": u, "role_label": ROLES[u["role"]], "generated": datetime.now(), **s})
    return send_file(io.BytesIO(pdf), mimetype="application/pdf", as_attachment=True,
                     download_name=f"Informe_Auditoria_{datetime.now():%Y%m%d_%H%M}.pdf")


# ------------------------------------------------------------------ Datos de ejemplo
def seed_demo():
    init_db()
    db = sqlite3.connect(DB_PATH)
    if db.execute("SELECT COUNT(*) FROM items").fetchone()[0]:
        db.close()
        return
    now = datetime.now()
    d = lambda days: (now + timedelta(days=days)).date().isoformat()
    t = lambda days, h=0: (now + timedelta(days=days, hours=h)).isoformat(timespec="seconds")
    items = [
        ("GV-BOMBA-001", "equipo", None, None, d(-6), "Dr. Roberto Sánchez", "8-123-4567", "Cirugía", "Panamá", "rsanchez",
         "Bomba de infusión volumétrica", "recibido", t(-5), "Dr. Roberto Sánchez", "rsanchez"),
        ("GV-MON-002", "equipo", None, None, d(-4), "Lic. Ana Martínez", "4-765-1234", "Unidad de Cuidados Intensivos (UCI)", "Panamá",
         "amartinez", "Monitor multiparámetro", "pendiente", None, None, None),
        ("GV-EPI-003", "medicamento", "Epinefrina 1 mg/ml", d(12), d(-3), "Farm. Carlos Ruiz", "2-456-789", "Farmacia", "Panamá",
         "cruiz", "Epinefrina inyectable, caja x50", "recibido", t(-2), "Farm. Carlos Ruiz", "cruiz"),
        ("GV-AMX-004", "medicamento", "Amoxicilina 500 mg", d(85), d(-3), "Farm. Carlos Ruiz", "2-456-789", "Farmacia", "Panamá",
         "cruiz", "Amoxicilina cápsulas, frasco x100", "recibido", t(-2), "Farm. Carlos Ruiz", "cruiz"),
        ("GV-SUE-005", "suministro", None, None, d(-1), "Lic. Ana Martínez", "4-765-1234", "Urgencias", "Panamá", "amartinez",
         "Suero fisiológico 500 ml (caja x24)", "pendiente", None, None, None),
        ("GV-GAS-006", "suministro", None, None, d(-2), "Dra. Lucía Vega", "6-222-333", "Pediatría", "Chiriquí", "lvega",
         "Gasas estériles (paquete x200)", "recibido", t(-1), "Dra. Lucía Vega", "lvega"),
    ]
    for it in items:
        db.execute("""INSERT INTO items(code,tipo,med_name,expires,arrival_date,to_name,to_cedula,departamento,provincia,
                      to_username,description,from_user,from_name,from_cedula,status,received_at,received_by_name,
                      received_by_user,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,'admin','Ing. Laura Gómez','8-999-111',?,?,?,?,?)""",
                   (*it[:11], *it[11:], t(-7)))
    qrs = {"GV-BOMBA-001": "Q1", "GV-MON-002": "Q2", "GV-EPI-003": "Q3", "GV-AMX-004": "Q4", "GV-SUE-005": "Q1",
           "GV-GAS-006": "Q3"}
    for code, k in qrs.items():
        c = QR_CATALOG[k]
        db.execute("UPDATE items SET qr_key=?, cajas=?, unidad_caja=? WHERE code=?", (k, c["cajas"], c["unidad"], code))
        db.execute("UPDATE items SET rec_qr=?, rec_cajas=?, rec_unidad=? WHERE code=? AND status='recibido'",
                   (k, c["cajas"], c["unidad"], code))
    for un, nm, rl, pv, dp in [("admin", "Ing. Laura Gómez", "almacen", "Panamá", ""),
                               ("rsanchez", "Dr. Roberto Sánchez", "salud", "Panamá", "Cirugía"),
                               ("amartinez", "Lic. Ana Martínez", "salud", "Panamá", "Urgencias, Unidad de Cuidados Intensivos (UCI)"),
                               ("cruiz", "Farm. Carlos Ruiz", "salud", "Panamá", "Farmacia"),
                               ("lvega", "Dra. Lucía Vega", "salud", "Chiriquí", "Pediatría")]:
        db.execute("INSERT OR IGNORE INTO users(username,nombre,role,provincia,departamentos,estado,origen,created)"
                   " VALUES(?,?,?,?,?,'activo','registro',?)", (un, nm, rl, pv, dp, t(-7)))
    db.execute("""INSERT INTO requests(name,cedula,departamento,provincia,username,is_med,med_name,description,created)
                  VALUES('Dr. Roberto Sánchez','8-123-4567','Cirugía','Panamá','rsanchez',0,'','Electrobisturí portátil',?),
                  ('Dra. Lucía Vega','6-222-333','Pediatría','Chiriquí','lvega',1,'Paracetamol jarabe 120 mg/5 ml','',?)""",
               (t(-1), t(-2)))
    db.execute("""INSERT INTO reports(to_name,to_username,provincia,departamento,description,from_user,from_name,created)
                  VALUES('Dr. Roberto Sánchez','rsanchez','Panamá','Cirugía','Consumo mensual de material quirúrgico','admin','Ing. Laura Gómez',?)""",
               (t(-1),))
    db.execute("""INSERT INTO loans(from_user,from_role,from_name,from_provincia,to_role,to_name,to_cedula,to_provincia,
                  to_departamento,to_username,description,expected_return,status,created,closed) VALUES
                  ('admin','almacen','Ing. Laura Gómez','Panamá','salud','Dr. Roberto Sánchez','8-123-4567','Panamá','Cirugía','rsanchez','Desfibrilador portátil',?, 'activo',?,NULL),
                  ('admin','almacen','Ing. Laura Gómez','Panamá','salud','Lic. Ana Martínez','4-765-1234','Panamá','Urgencias','amartinez','Ventilador mecánico',?, 'activo',?,NULL),
                  ('admin','almacen','Ing. Laura Gómez','Panamá','salud','Dra. Lucía Vega','6-222-333','Chiriquí','Pediatría','lvega','Oxímetro de pulso',?, 'devuelto',?,?),
                  ('admin','almacen','Ing. Laura Gómez','Panamá','salud','Farm. Carlos Ruiz','2-456-789','Panamá','Farmacia','cruiz','Refrigerador portátil',?, 'cancelado',?,?)""",
               (t(0, -2), t(-3), t(2), t(-2), t(-5), t(-6), t(-4), t(-3), t(-5), t(-4)))
    for op, usr, rol, prov, dep, det in [
        ("ASIGNAR_MERCANCIA", "admin", "almacen", "Panamá", "Cirugía", {"codigo": "GV-BOMBA-001"}),
        ("CONFIRMAR_RECEPCION", "rsanchez", "salud", "Panamá", "Cirugía", {"codigo": "GV-BOMBA-001"}),
        ("PRESTAMO_REGISTRAR", "admin", "almacen", "Panamá", "Cirugía", {"descripcion": "Desfibrilador portátil"}),
    ]:
        db.execute("INSERT INTO audit(fecha,operacion,usuario,rol,provincia,departamento,detalle) VALUES(?,?,?,?,?,?,?)",
                   (t(-3), op, usr, rol, prov, dep, json.dumps(dict(det, sincronizado=True))))
    db.commit()
    db.close()
    print("  Datos de ejemplo cargados.")


init_db()

def open_edge(url):
    """Abre la dirección en Microsoft Edge (con respaldo al navegador predeterminado)."""
    import shutil
    import subprocess
    import webbrowser
    try:
        if sys.platform.startswith("win"):
            for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                         os.environ.get("LOCALAPPDATA")):
                exe = os.path.join(base or "", "Microsoft", "Edge", "Application", "msedge.exe")
                if base and os.path.exists(exe):
                    subprocess.Popen([exe, url])
                    return
            subprocess.Popen(["cmd", "/c", "start", "", "msedge", url])
            return
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-a", "Microsoft Edge", url])
            return
        for exe in ("microsoft-edge", "microsoft-edge-stable", "msedge"):
            if shutil.which(exe):
                subprocess.Popen([exe, url])
                return
    except Exception:
        pass
    webbrowser.open(url)


if __name__ == "__main__":
    import threading
    if "--demo" in sys.argv:
        seed_demo()
    url = "http://127.0.0.1:5000"
    print(f"\n  MediSphere - Golva Technology Company\n  Abriendo {url} en Microsoft Edge...\n"
          "  (Ctrl + C para detener)\n")
    if "--no-browser" not in sys.argv and not os.environ.get("NO_BROWSER"):
        threading.Timer(1.2, open_edge, [url]).start()
    app.run(host="127.0.0.1", port=5000, debug=False)
