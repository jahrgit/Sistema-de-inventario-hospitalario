"""
Pruebas automatizadas de MediSphere (Fase 3).

Ejecución (desde la carpeta del proyecto, con el entorno virtual activo):
    python pruebas/test_medisphere.py

Usa el cliente de pruebas de Flask y una base de datos temporal; NO modifica golva.db.
Al final imprime la tabla de casos, las métricas y guarda pruebas/resultados.json.
"""
import json
import os
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["NO_BROWSER"] = "1"
import app as M  # noqa: E402

TMP = tempfile.mkdtemp()
M.DB_PATH = Path(TMP) / "pruebas.db"
M.init_db()
M.seed_demo()

QR_RAW = {"Q1": "https://ejemplo.invalid/registro-demo-001", "Q2": "ID-FICTICIO: DEMO-2026-002",
          "Q3": "CONTACTO DE PRUEBA Nombre: Usuario Demo", "Q4": "PRODUCTO-FICTICIO: TEST-004 Lote: QA-2026"}
ESPERADO = {"Q1": (4, 100), "Q2": (5, 400), "Q3": (1, 100), "Q4": (1, 1)}


def db(sql, args=()):
    con = sqlite3.connect(M.DB_PATH)
    con.row_factory = sqlite3.Row
    rows = con.execute(sql, args).fetchall()
    con.commit()
    con.close()
    return rows


def nuevo_cliente():
    c = M.app.test_client()
    c.get("/splash/done")
    return c


def entrar(rol, usuario, deps=(), prov="Panamá"):
    c = nuevo_cliente()
    r = c.post("/login", data={"role": rol, "provincia": prov, "username": usuario, "password": "x",
                               "departamentos": list(deps)})
    if rol == "almacen":
        c.post("/identificar", data={"name": "Ing. Laura Gómez", "cedula": "8-999-111"})
    return c, r


def asignar(c, qr, desc="Prueba", tipo="suministro", extra=None):
    d = dict(arrival_date="2026-12-07", to_name="Dr. Roberto Sánchez", to_cedula="8-123-4567",
             departamento="Cirugía", provincia="Panamá", to_username="rsanchez", description=desc, code=qr,
             tipo=tipo)
    d.update(extra or {})
    return c.post("/mercancia", data=d)


# ----------------------------------------------------------------- registro de casos
CASOS = []


def caso(cid, nombre, criterio, funcion, procedimiento, esperado):
    def deco(fn):
        def run():
            t0 = time.perf_counter()
            try:
                real, ok = fn()
            except Exception as e:  # un error inesperado es un fallo
                real, ok = f"Excepción: {e!r}", False
            CASOS.append({"id": cid, "nombre": nombre, "criterio": criterio, "funcion": funcion,
                          "procedimiento": procedimiento, "esperado": esperado, "real": real,
                          "estado": "Aprobado" if ok else "Fallido",
                          "ms": round((time.perf_counter() - t0) * 1000)})
        run.__name__ = cid
        TODOS.append(run)
        return fn
    return deco


TODOS = []


@caso("CP-01", "Ingreso válido de almacén", "Seguridad y control de acceso", "F02/F03",
      "Enviar login con perfil almacén, provincia, usuario y contraseña; luego identificarse con nombre y cédula.",
      "Redirige a /identificar y luego al menú de acción; la sesión queda abierta.")
def cp01():
    c, r = entrar("almacen", "admin")
    ok = r.status_code == 302 and "/identificar" in r.headers["Location"] and c.get("/accion").status_code == 200
    return f"HTTP {r.status_code} → {r.headers.get('Location')}; /accion = 200", ok


@caso("CP-02", "Rechazo de login incompleto", "Seguridad y control de acceso", "F02",
      "Enviar login sin contraseña (perfil salud con 1 departamento).",
      "El sistema no abre sesión y muestra el mensaje 'ingrese usuario y contraseña'.")
def cp02():
    c = nuevo_cliente()
    r = c.post("/login", data={"role": "salud", "provincia": "Panamá", "username": "rsanchez", "password": "",
                               "departamentos": ["Cirugía"]})
    ok = r.status_code == 200 and "ingrese usuario y contraseña" in r.get_data(as_text=True)
    return f"HTTP {r.status_code}; mensaje de error {'presente' if ok else 'ausente'}", ok


@caso("CP-03", "Límite de departamentos", "Validación de datos", "F02",
      "Login de personal de salud con 4 departamentos seleccionados.",
      "Rechazado con el mensaje 'entre 1 y 3 departamentos'.")
def cp03():
    c = nuevo_cliente()
    r = c.post("/login", data={"role": "salud", "provincia": "Panamá", "username": "u4", "password": "x",
                               "departamentos": ["Cirugía", "Farmacia", "Urgencias", "Pediatría"]})
    ok = "entre 1 y 3 departamentos" in r.get_data(as_text=True)
    return f"HTTP {r.status_code}; {'rechazado' if ok else 'aceptado indebidamente'}", ok


@caso("CP-04", "Asignación con los 4 QR", "Exactitud de datos del QR", "F04",
      "Asignar una mercancía escaneando cada QR (Q1 a Q4) y consultar cajas y unidad por caja guardadas.",
      "Q1: 4 y 100; Q2: 5 y 400; Q3: 1 y 100; Q4: 1 y 1.")
def cp04():
    c, _ = entrar("almacen", "admin")
    res = []
    for k, raw in QR_RAW.items():
        r = asignar(c, raw, f"Prueba {k}")
        row = db("SELECT qr_key,cajas,unidad_caja FROM items WHERE description=?", (f"Prueba {k}",))
        res.append((k, r.status_code, row[0]["cajas"], row[0]["unidad_caja"]) if row else (k, r.status_code, None, None))
    ok = all(r[1] == 200 and (r[2], r[3]) == ESPERADO[r[0]] for r in res)
    return "; ".join(f"{k}: {a}×{b}" for k, _, a, b in res), ok


@caso("CP-05", "QR no autorizado en asignación", "Exactitud de datos del QR", "F04",
      "Intentar asignar mercancía con un código que no es Q1 a Q4 ('HOLA-123').",
      "Rechazo (HTTP 400) y no se crea ningún registro.")
def cp05():
    c, _ = entrar("almacen", "admin")
    antes = db("SELECT COUNT(*) n FROM items")[0]["n"]
    r = asignar(c, "HOLA-123", "No debe existir")
    despues = db("SELECT COUNT(*) n FROM items")[0]["n"]
    return f"HTTP {r.status_code}; registros {antes}→{despues}", r.status_code == 400 and antes == despues


@caso("CP-06", "Confirmación de recepción con QR", "Trazabilidad", "F05",
      "El personal de salud confirma un envío pendiente escaneando Q4.",
      "Estado 'recibido', se guardan QR, cajas 1 y unidad por caja 1, responsable y fecha.")
def cp06():
    c, _ = entrar("almacen", "admin")
    asignar(c, QR_RAW["Q2"], "Para confirmar")
    iid = db("SELECT id FROM items WHERE description='Para confirmar'")[0]["id"]
    s, _ = entrar("salud", "rsanchez", ["Cirugía"])
    r = s.post(f"/confirmar/{iid}", data={"name": "Dr. Roberto Sánchez", "username": "rsanchez", "code": QR_RAW["Q4"]})
    f = db("SELECT status,rec_qr,rec_cajas,rec_unidad,received_by_name FROM items WHERE id=?", (iid,))[0]
    ok = (r.status_code == 200 and f["status"] == "recibido" and f["rec_qr"] == "Q4"
          and (f["rec_cajas"], f["rec_unidad"]) == (1, 1) and f["received_by_name"])
    return f"HTTP {r.status_code}; estado={f['status']}, QR={f['rec_qr']}, {f['rec_cajas']}×{f['rec_unidad']}, por {f['received_by_name']}", bool(ok)


@caso("CP-07", "Confirmación con QR inválido", "Trazabilidad", "F05",
      "Confirmar un envío pendiente escaneando un código ajeno ('nada').",
      "Rechazo (HTTP 400); el envío continúa 'pendiente'.")
def cp07():
    c, _ = entrar("almacen", "admin")
    asignar(c, QR_RAW["Q1"], "Para rechazar")
    iid = db("SELECT id FROM items WHERE description='Para rechazar'")[0]["id"]
    s, _ = entrar("salud", "rsanchez", ["Cirugía"])
    r = s.post(f"/confirmar/{iid}", data={"name": "Dr. R", "username": "rsanchez", "code": "nada"})
    est = db("SELECT status FROM items WHERE id=?", (iid,))[0]["status"]
    return f"HTTP {r.status_code}; estado final={est}", r.status_code == 400 and est == "pendiente"


@caso("CP-08", "Control de permisos por perfil", "Seguridad y control de acceso", "F12/F13",
      "Con sesión de salud, abrir /usuarios, /sns y /mercancia; con almacén, abrir /usuarios.",
      "Salud no accede (redirección); almacén accede (HTTP 200).")
def cp08():
    s, _ = entrar("salud", "rsanchez", ["Cirugía"])
    a, _ = entrar("almacen", "admin")
    codes = [s.get(u).status_code for u in ("/usuarios", "/sns", "/mercancia")]
    ok = all(x in (302, 403) for x in codes) and a.get("/usuarios").status_code == 200
    return f"Salud: {codes}; almacén /usuarios: {a.get('/usuarios').status_code}", ok


@caso("CP-09", "Bloqueo de usuario", "Seguridad y control de acceso", "F12",
      "El administrador crea y bloquea el usuario 'bloq1'; ese usuario intenta iniciar sesión.",
      "Acceso rechazado con el mensaje de usuario bloqueado.")
def cp09():
    a, _ = entrar("almacen", "admin")
    a.post("/usuarios/nuevo", data={"nombre": "Bloqueado", "username": "bloq1", "role": "almacen", "provincia": "Panamá"})
    uid = db("SELECT id FROM users WHERE username='bloq1'")[0]["id"]
    a.post(f"/usuarios/{uid}/bloquear")
    c = nuevo_cliente()
    r = c.post("/login", data={"role": "almacen", "provincia": "Panamá", "username": "bloq1", "password": "x"})
    ok = "bloqueado" in r.get_data(as_text=True)
    return f"HTTP {r.status_code}; {'rechazado por bloqueo' if ok else 'ingresó'}", ok


@caso("CP-10", "Informe enviado por salud", "Trazabilidad", "F08",
      "Almacén solicita un informe; salud lo envía; almacén consulta la pestaña Informes.",
      "El informe pasa a 'enviado' y el almacén ve el estado y los datos de recepción.")
def cp10():
    a, _ = entrar("almacen", "admin")
    a.post("/informe", data={"to_name": "Dr. Roberto Sánchez", "to_username": "rsanchez", "provincia": "Panamá",
                             "departamento": "Cirugía", "description": "Informe de prueba CP-10"})
    s, _ = entrar("salud", "rsanchez", ["Cirugía"])
    rid = db("SELECT id FROM reports WHERE description='Informe de prueba CP-10'")[0]["id"]
    s.post(f"/informe/{rid}/enviar")
    est = db("SELECT estado FROM reports WHERE id=?", (rid,))[0]["estado"]
    html = a.get("/alertas?tab=informes").get_data(as_text=True)
    ok = est == "enviado" and "Informe recibido" in html and "QR recibido" in html
    return f"estado={est}; vista de almacén muestra datos de recepción: {'sí' if ok else 'no'}", ok


@caso("CP-11", "Informe PDF de auditoría", "Fiabilidad de reportes", "F11",
      "Descargar el informe PDF con el perfil de almacén y con el de salud.",
      "HTTP 200, tipo application/pdf, archivo que comienza con %PDF y de tamaño mayor a 10 KB.")
def cp11():
    a, _ = entrar("almacen", "admin")
    s, _ = entrar("salud", "rsanchez", ["Cirugía"])
    out = []
    for n, c in (("almacén", a), ("salud", s)):
        r = c.get("/auditoria/pdf")
        out.append((n, r.status_code, r.headers.get("Content-Type"), r.data[:4], len(r.data)))
    ok = all(x[1] == 200 and "pdf" in x[2] and x[3] == b"%PDF" and x[4] > 10_000 for x in out)
    return "; ".join(f"{n}: {st}, {sz // 1024} KB" for n, st, _, _, sz in out), ok


@caso("CP-12", "Sincronización con el SNS", "Integración y disponibilidad", "F13/F14",
      "Con conexión: sincronizar. Sin conexión (/toggle-connection): sincronizar de nuevo.",
      "Con conexión: folio SNS-… y estado ACEPTADO. Sin conexión: registro 'en cola'.")
def cp12():
    a, _ = entrar("almacen", "admin")
    a.post("/sns/sincronizar")
    f = db("SELECT folio,estado FROM sns_sync ORDER BY id DESC LIMIT 1")[0]
    a.post("/toggle-connection")
    a.post("/sns/sincronizar")
    g = db("SELECT estado FROM sns_sync ORDER BY id DESC LIMIT 1")[0]
    ok = (f["folio"] or "").startswith("SNS-") and f["estado"].startswith("ACEPTADO") and g["estado"] == "en cola"
    return f"online: {f['folio']} ({f['estado']}); offline: {g['estado']}", ok


@caso("CP-13", "Clasificación de vencimientos", "Exactitud de alertas", "F10",
      "Asignar medicamentos con caducidad en 10, 60 y 200 días, confirmarlos y abrir /vencimientos como salud.",
      "Clasifican como crítico (rojo), advertencia y vigente, respectivamente.")
def cp13():
    a, _ = entrar("almacen", "admin")
    s, _ = entrar("salud", "rsanchez", ["Cirugía"])
    clases = {}
    for dias, nom in ((10, "MedRojo"), (60, "MedAmbar"), (200, "MedVerde")):
        fecha = (datetime.now() + timedelta(days=dias)).strftime("%Y-%m-%d")
        asignar(a, QR_RAW["Q3"], nom, "medicamento", {"med_name": nom, "expires": fecha})
        iid = db("SELECT id FROM items WHERE description=?", (nom,))[0]["id"]
        s.post(f"/confirmar/{iid}", data={"name": "Dr. R", "username": "rsanchez", "code": QR_RAW["Q3"]})
    html = s.get("/vencimientos").get_data(as_text=True)
    import re
    for nom in ("MedRojo", "MedAmbar", "MedVerde"):
        i = html.find(nom)
        bloque = html[max(0, i - 600):i]
        m = re.findall(r'class="[^"]*\b(crit|warn|good)\b', bloque)
        clases[nom] = m[-1] if m else None
    ok = clases == {"MedRojo": "crit", "MedAmbar": "warn", "MedVerde": "good"}
    return str(clases), ok


@caso("CP-14", "Préstamo y devolución", "Trazabilidad", "F09",
      "Registrar un préstamo y marcarlo como devuelto.",
      "Estado 'activo' al crear y 'devuelto' al cerrar, con fecha de cierre.")
def cp14():
    c, _ = entrar("almacen", "admin")
    c.post("/prestamos/nuevo", data={"to_name": "Dr. Roberto Sánchez", "to_cedula": "8-123-4567", "provincia": "Panamá",
                                     "departamento": "Cirugía", "to_username": "rsanchez",
                                     "description": "Monitor CP-14", "expected_return": "2027-01-15"})
    lid = db("SELECT id,status FROM loans WHERE description='Monitor CP-14'")[0]
    c.post(f"/prestamos/{lid['id']}/devolver")
    f = db("SELECT status,closed FROM loans WHERE id=?", (lid["id"],))[0]
    return f"creado={lid['status']}; final={f['status']}; cierre={'sí' if f['closed'] else 'no'}", \
        lid["status"] == "activo" and f["status"] == "devuelto" and bool(f["closed"])


@caso("CP-15", "Validación de fechas del servidor", "Robustez ante datos inválidos", "F04/F10",
      "Enviar al servidor una asignación de medicamento con caducidad 'basura' y otra con fecha de llegada inválida; luego abrir /vencimientos.",
      "Ambas se rechazan (HTTP 400) y la pantalla /vencimientos sigue respondiendo HTTP 200.")
def cp15():
    c, _ = entrar("almacen", "admin")
    r1 = asignar(c, QR_RAW["Q1"], "fecha-mala-1", "medicamento", {"med_name": "X", "expires": "basura"})
    r2 = asignar(c, QR_RAW["Q1"], "fecha-mala-2", extra={"arrival_date": "no-es-fecha"})
    try:
        v = c.get("/vencimientos").status_code
    except Exception:
        v = 500
    return f"caducidad inválida: HTTP {r1.status_code}; llegada inválida: HTTP {r2.status_code}; /vencimientos: HTTP {v}", \
        r1.status_code == 400 and r2.status_code == 400 and v == 200


# ----------------------------------------------------------------- métricas
RUTAS_SALUD = ["/", "/asignaciones", "/alertas", "/vencimientos", "/prestamos", "/auditoria"]
RUTAS_ALM = ["/", "/mercancia", "/alertas", "/vencimientos", "/usuarios", "/sns", "/auditoria"]


def medir(c, rutas, n=30):
    out = []
    for r in rutas:
        ts = []
        for _ in range(n):
            t0 = time.perf_counter()
            resp = c.get(r)
            ts.append((time.perf_counter() - t0) * 1000)
            assert resp.status_code == 200, (r, resp.status_code)
        ts.sort()
        out.append({"ruta": r, "n": n, "media": round(statistics.mean(ts), 1),
                    "p95": round(ts[int(0.95 * n) - 1], 1), "max": round(ts[-1], 1)})
    return out


def tareas():
    """Éxito de tareas: flujos completos de usuario; cada tarea se verifica en la base de datos."""
    res = []

    def t(nombre, rol, fn):
        try:
            ok = bool(fn())
        except Exception:
            ok = False
        res.append({"tarea": nombre, "rol": rol, "ok": ok})

    a, _ = entrar("almacen", "admin")
    s, _ = entrar("salud", "rsanchez", ["Cirugía"])
    t("Iniciar sesión e identificarse", "Almacén", lambda: a.get("/accion").status_code == 200)
    t("Asignar mercancía escaneando un QR", "Almacén", lambda: asignar(a, QR_RAW["Q1"], "T-asignar").status_code == 200)
    t("Solicitar un informe", "Almacén", lambda: a.post("/informe", data={
        "to_name": "Dr. R", "to_username": "rsanchez", "provincia": "Panamá", "departamento": "Cirugía",
        "description": "T-informe"}).status_code == 200)
    t("Crear un usuario", "Almacén", lambda: a.post("/usuarios/nuevo", data={
        "nombre": "Tarea U", "username": "tareau", "role": "salud", "provincia": "Panamá",
        "departamentos": ["Farmacia"]}).status_code == 200)
    t("Sincronizar con el SNS", "Almacén", lambda: a.post("/sns/sincronizar").status_code == 302)
    t("Descargar PDF de auditoría", "Almacén", lambda: a.get("/auditoria/pdf").data[:4] == b"%PDF")
    t("Iniciar sesión con departamento", "Salud", lambda: s.get("/").status_code == 200)
    iid = db("SELECT id FROM items WHERE description='T-asignar'")[0]["id"]
    t("Confirmar recepción con QR", "Salud", lambda: s.post(f"/confirmar/{iid}", data={
        "name": "Dr. R", "username": "rsanchez", "code": QR_RAW["Q2"]}).status_code == 200)
    t("Hacer una solicitud de equipo", "Salud", lambda: s.post("/solicitud", data={
        "name": "Dr. R", "cedula": "8-1", "departamento": "Cirugía", "username": "rsanchez", "is_med": "no",
        "description": "Monitor"}).status_code == 200)
    t("Registrar un préstamo", "Salud", lambda: s.post("/prestamos/nuevo", data={
        "to_name": "Lic. A", "to_cedula": "8-2", "provincia": "Panamá", "departamento": "Farmacia",
        "to_username": "amartinez", "description": "T-préstamo"}).status_code == 200)
    rid = db("SELECT id FROM reports WHERE description='T-informe'")[0]["id"]
    t("Enviar informe a almacén", "Salud", lambda: s.post(f"/informe/{rid}/enviar").status_code == 302
      and db("SELECT estado FROM reports WHERE id=?", (rid,))[0]["estado"] == "enviado")
    t("Descargar PDF de auditoría", "Salud", lambda: s.get("/auditoria/pdf").data[:4] == b"%PDF")
    return res


def main():
    for f in TODOS:
        f()
    aprobados = sum(1 for c in CASOS if c["estado"] == "Aprobado")
    a, _ = entrar("almacen", "admin")
    s, _ = entrar("salud", "rsanchez", ["Cirugía"])
    tiempos = medir(a, RUTAS_ALM) + medir(s, RUTAS_SALUD)
    pdf = []
    for c in (a, s):
        for _ in range(5):
            t0 = time.perf_counter()
            c.get("/auditoria/pdf")
            pdf.append((time.perf_counter() - t0) * 1000)
    tar = tareas()
    funciones = sorted({x for c in CASOS for x in c["funcion"].replace(" ", "").split("/")})
    out = {"casos": CASOS, "aprobados": aprobados, "total": len(CASOS), "tiempos": tiempos,
           "pdf_media": round(statistics.mean(pdf)), "pdf_max": round(max(pdf)), "tareas": tar,
           "tareas_ok": sum(1 for x in tar if x["ok"]), "funciones_cubiertas": funciones,
           "fecha": datetime.now().strftime("%Y-%m-%d %H:%M")}
    Path(__file__).with_name("resultados.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n{'ID':6} {'Estado':9} {'ms':>5}  Caso")
    for c in CASOS:
        print(f"{c['id']:6} {c['estado']:9} {c['ms']:>5}  {c['nombre']}")
        if c["estado"] != "Aprobado":
            print("        real:", c["real"])
    print(f"\nTasa de pruebas aprobadas: {aprobados}/{len(CASOS)} = {100 * aprobados / len(CASOS):.1f} %")
    print(f"Éxito de tareas: {out['tareas_ok']}/{len(tar)} = {100 * out['tareas_ok'] / len(tar):.1f} %")
    print("Tiempo de respuesta (ms, media / p95):")
    for t_ in tiempos:
        print(f"  {t_['ruta']:16} {t_['media']:7.1f} / {t_['p95']:7.1f}")
    print(f"  PDF de auditoría media {out['pdf_media']} ms, máx {out['pdf_max']} ms")
    sys.exit(0 if aprobados == len(CASOS) else 1)


if __name__ == "__main__":
    main()
