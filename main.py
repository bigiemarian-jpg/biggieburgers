import os
import io
import sqlite3
import secrets
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import FastAPI, Request, Form, UploadFile, File, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel
from PIL import Image
import pillow_heif

pillow_heif.register_heif_opener()

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
TEMPLATES_DIR = BASE_DIR / "templates"
DB_PATH = BASE_DIR / "biggie.db"

ASSETS_DIR.mkdir(exist_ok=True)
TEMPLATES_DIR.mkdir(exist_ok=True)

ADMIN_PASSWORD = os.getenv("BIGGIE_ADMIN_PASS", "biggie2026")
SESSION_TOKEN = secrets.token_hex(24)

TZ_AR = ZoneInfo("America/Argentina/Buenos_Aires")


def ahora_ar() -> datetime:
    try:
        return datetime.now(TZ_AR)
    except Exception:
        return datetime.now(timezone(timedelta(hours=-3)))


app = FastAPI(title="Biggie Burgers CMS")
app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="assets")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


class PedidoIn(BaseModel):
    cliente: str
    modalidad: str
    zona: str = ""
    direccion: str = ""
    pago: str
    aclaraciones: str = ""
    detalle: str
    subtotal: int = 0
    envio: int = 0
    total: int = 0


class ItemLocalIn(BaseModel):
    producto_id: int
    cantidad: int = 1
    adicionales_ids: list[int] = []


class PedidoLocalIn(BaseModel):
    cliente: str = "Mostrador"
    pago: str = "EFECTIVO"
    aclaraciones: str = ""
    items: list[ItemLocalIn]


def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS config (
            clave TEXT PRIMARY KEY,
            valor TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS secciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slug TEXT UNIQUE NOT NULL,
            titulo TEXT NOT NULL,
            banner_img TEXT DEFAULT '',
            banner_pos TEXT DEFAULT '50% 50%',
            orden INTEGER DEFAULT 0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS productos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            seccion_id INTEGER NOT NULL,
            nombre TEXT NOT NULL,
            descripcion TEXT NOT NULL,
            precio TEXT NOT NULL,
            sticker TEXT DEFAULT '',
            activo INTEGER DEFAULT 1,
            orden INTEGER DEFAULT 0,
            FOREIGN KEY (seccion_id) REFERENCES secciones(id) ON DELETE CASCADE
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS zonas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT NOT NULL,
            costo INTEGER NOT NULL DEFAULT 0,
            orden INTEGER DEFAULT 0
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS pedidos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fecha TEXT NOT NULL,
            hora TEXT NOT NULL,
            cliente TEXT NOT NULL,
            modalidad TEXT NOT NULL,
            zona TEXT DEFAULT '',
            direccion TEXT DEFAULT '',
            pago TEXT NOT NULL,
            aclaraciones TEXT DEFAULT '',
            detalle TEXT NOT NULL,
            subtotal INTEGER DEFAULT 0,
            envio INTEGER DEFAULT 0,
            total INTEGER DEFAULT 0,
            estado TEXT DEFAULT 'PENDIENTE'
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS adicionales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nombre TEXT NOT NULL,
            precio INTEGER NOT NULL DEFAULT 0,
            tipo TEXT NOT NULL DEFAULT 'EXTRA',
            secciones_ids TEXT DEFAULT '',
            activo INTEGER DEFAULT 1,
            orden INTEGER DEFAULT 0
        )
    """)

    defaults = [
        ("cocina_abierta", "1"),
        ("texto_cerrado", "COCINA CERRADA · VOLVEMOS A LAS 20 HS"),
        ("marquee_texto", "ABIERTO HASTA TARDE · SMASH DESDE LAS 20 ·"),
        ("hero_titulo", "SMASH BURGERS DESDE LAS 20"),
        ("hero_horario", "HOY ABIERTO · 20:00 A 01:30 HS"),
        ("hero_img", "assets/hero.jpg"),
        ("hero_pos", "50% 55%"),
        ("ticket_zona", "RAFAEL CASTILLO · ZONA OESTE · LA MATANZA"),
        ("ticket_apertura", "20:00 HS"),
        ("ticket_cierre", "01:30 HS"),
        ("ticket_modalidad", "TAKE AWAY / DELIVERY"),
        ("ticket_sello", "REBOBINAR ANTES DE DEVOLVER"),
        ("cocina_img", "assets/cocina.jpg"),
        ("cocina_pos", "50% 65%"),
        ("direccion_texto", "Rafael Castillo, Zona Oeste · La Matanza"),
        ("direccion_url", ""),
        ("whatsapp_numero", "11 3852-8286"),
        ("whatsapp_mensaje", "Hola Biggie Burgers, quiero hacer un pedido:"),
        ("instagram_usuario", "@biggiebugers"),
        ("tiktok_usuario", ""),
        ("agencia_texto", "S.A.R.A. DIGITAL"),
        ("agencia_url", "https://wa.me/5491138602802?text=Hola%20S.A.R.A.%20Digital%2C%20vi%20el%20men%C3%BA%20de%20Biggie%20Burgers%20y%20quiero%20uno%20para%20mi%20local"),
    ]
    cur.executemany("INSERT OR IGNORE INTO config (clave, valor) VALUES (?, ?)", defaults)

    cur.execute("SELECT COUNT(*) FROM zonas")
    if cur.fetchone()[0] == 0:
        zonas_seed = [
            ("Rafael Castillo Centro", 1500, 1),
            ("Rafael Castillo (Alrededores)", 2000, 2),
            ("Isidro Casanova", 2500, 3),
            ("Gregorio de Laferrere", 3000, 4),
        ]
        cur.executemany("INSERT INTO zonas (nombre, costo, orden) VALUES (?, ?, ?)", zonas_seed)

    cur.execute("SELECT COUNT(*) FROM secciones")
    if cur.fetchone()[0] == 0:
        secciones_seed = [
            ("hamburguesas", "HAMBURGUESAS", "assets/novedades.jpg", "50% 55%", 1),
            ("sandwiches", "SÁNDWICHES", "", "50% 50%", 2),
            ("papas", "PORCIONES DE PAPAS", "", "50% 50%", 3),
        ]
        cur.executemany(
            "INSERT INTO secciones (slug, titulo, banner_img, banner_pos, orden) VALUES (?, ?, ?, ?, ?)",
            secciones_seed
        )

        cur.execute("SELECT id, slug FROM secciones")
        sec_map = {row["slug"]: row["id"] for row in cur.fetchall()}

        productos_seed = [
            (sec_map["hamburguesas"], "La Big Mack", "Doble carne, salsa Big, cheddar, lechuga, pepinillo.", "$11.000", "", 1, 1),
            (sec_map["hamburguesas"], "Burger Doble", "Doble carne, doble cheddar, doble bacon.", "$9.500", "", 1, 2),
            (sec_map["hamburguesas"], "Biggie Especial", "Doble carne, cheddar, panceta, cebolla crispy, barbacoa, huevo.", "$10.500", "", 1, 3),
            (sec_map["hamburguesas"], "Cuarto de Libra Simple", "Medallón smash, cheddar, salsa de libra.", "$8.500", "SIMPLE", 1, 4),
            (sec_map["hamburguesas"], "Cuarto de Libra Doble", "Doble carne, cheddar, salsa de libra.", "$9.500", "DOBLE", 1, 5),
            (sec_map["hamburguesas"], "Stacker Doble", "Doble carne, cheddar, bacon, salsa Stacker.", "$10.000", "DOBLE", 1, 6),
            (sec_map["hamburguesas"], "Stacker Triple", "Triple carne, cheddar, bacon, salsa Stacker.", "$12.000", "TRIPLE", 1, 7),
            (sec_map["hamburguesas"], "Biggie Tasty", "Doble carne, cheddar, panceta, lechuga, tomate, cebolla, salsa Tasty.", "$10.500", "", 1, 8),
            (sec_map["hamburguesas"], "Cheese Burger Simple", "Carne smash, doble cheddar.", "$8.500", "SIMPLE", 1, 9),
            (sec_map["hamburguesas"], "Cheese Burger Doble", "Doble carne, doble cheddar.", "$9.500", "DOBLE", 1, 10),
            (sec_map["sandwiches"], "Sándwich de Tapa de Asado a la Cacerola", "Para compartir. Con provolone y cebolla caramelizada o cheddar · bañado en su caldito de cocción · incluye guarnición de papas.", "$15.000", "NUEVO", 1, 1),
            (sec_map["sandwiches"], "Sándwich de Milanesa", "Lechuga y tomate.", "$9.500", "", 1, 2),
            (sec_map["sandwiches"], "Sándwich de Milanesa Especial", "Jamón, queso, lechuga, tomate y huevo.", "$11.000", "", 1, 3),
            (sec_map["papas"], "Papas Clásicas", "Porción de papas fritas crocantes.", "$5.000", "", 1, 1),
            (sec_map["papas"], "Papas con Cheddar", "Porción de papas fritas bañadas en salsa cheddar.", "$6.500", "", 1, 2),
            (sec_map["papas"], "Papas con Cheddar y Bacon", "Porción de papas fritas con cheddar fundido y bacon crocante.", "$7.500", "", 1, 3),
        ]
        cur.executemany(
            "INSERT INTO productos (seccion_id, nombre, descripcion, precio, sticker, activo, orden) VALUES (?, ?, ?, ?, ?, ?, ?)",
            productos_seed
        )

    cur.execute("SELECT COUNT(*) FROM adicionales")
    if cur.fetchone()[0] == 0:
        burger_secs = cur.execute(
            "SELECT id FROM secciones WHERE slug IN ('hamburguesas')"
        ).fetchall()
        burger_ids_str = ",".join(str(r["id"]) for r in burger_secs)

        adicionales_seed = [
            ("Medallón smash extra", 2000, "EXTRA", burger_ids_str, 1, 1),
            ("Extra cheddar", 1000, "EXTRA", burger_ids_str, 1, 2),
            ("Panceta crocante", 1200, "EXTRA", burger_ids_str, 1, 3),
            ("Cebolla crispy", 800, "EXTRA", burger_ids_str, 1, 4),
            ("Sin cebolla", 0, "QUITAR", burger_ids_str, 1, 5),
            ("Sin pepinillos", 0, "QUITAR", burger_ids_str, 1, 6),
            ("Sin salsa", 0, "QUITAR", burger_ids_str, 1, 7),
        ]
        cur.executemany(
            "INSERT INTO adicionales (nombre, precio, tipo, secciones_ids, activo, orden) VALUES (?, ?, ?, ?, ?, ?)",
            adicionales_seed
        )

    conn.commit()
    conn.close()


init_db()


def _parse_precio_ars(precio_str: str) -> int:
    digits = "".join(c for c in str(precio_str or "") if c.isdigit())
    return int(digits) if digits else 0


def build_social_links(cfg: dict) -> dict:
    raw_wsp = "".join(c for c in cfg.get("whatsapp_numero", "") if c.isdigit())
    if raw_wsp.startswith("0"):
        raw_wsp = raw_wsp[1:]
    if raw_wsp and not raw_wsp.startswith("54"):
        raw_wsp = "549" + raw_wsp
    msg_encoded = urllib.parse.quote(cfg.get("whatsapp_mensaje", "Hola Biggie Burgers, quiero hacer un pedido:"))
    cfg["wsp_href"] = f"https://wa.me/{raw_wsp}?text={msg_encoded}" if raw_wsp else ""

    ig_raw = cfg.get("instagram_usuario") or cfg.get("instagram_texto", "")
    ig_clean = ig_raw.strip().lstrip("@")
    cfg["ig_display"] = f"@{ig_clean}" if ig_clean else ""
    cfg["ig_href"] = f"https://instagram.com/{ig_clean}" if ig_clean else ""

    tt_clean = cfg.get("tiktok_usuario", "").strip().lstrip("@")
    cfg["tt_display"] = f"@{tt_clean}" if tt_clean else ""
    cfg["tt_href"] = f"https://www.tiktok.com/@{tt_clean}" if tt_clean else ""

    dir_txt = cfg.get("direccion_texto", "").strip()
    dir_url = cfg.get("direccion_url", "").strip()
    if dir_txt and not dir_url:
        cfg["maps_href"] = f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote(dir_txt)}"
    else:
        cfg["maps_href"] = dir_url

    return cfg


def save_uploaded_image(upload: UploadFile, target_filename: str) -> str:
    raw_bytes = upload.file.read()
    if not raw_bytes:
        return ""
    img = Image.open(io.BytesIO(raw_bytes))
    if img.mode in ("RGBA", "P") and target_filename.lower().endswith(".jpg"):
        img = img.convert("RGB")
    elif not target_filename.lower().endswith(".png"):
        img = img.convert("RGB")

    dest_path = ASSETS_DIR / target_filename
    if target_filename.lower().endswith(".png"):
        img.save(dest_path, "PNG")
    else:
        img.save(dest_path, "JPEG", quality=92)
    return f"assets/{target_filename}"


def check_auth(request: Request):
    token = request.cookies.get("biggie_session")
    if token != SESSION_TOKEN:
        raise HTTPException(status_code=303, headers={"Location": "/admin/login"})


# --- RUTAS PÚBLICAS ---

@app.get("/", response_class=HTMLResponse)
def public_menu(request: Request):
    conn = get_db()
    cfg = {row["clave"]: row["valor"] for row in conn.execute("SELECT clave, valor FROM config").fetchall()}
    cfg = build_social_links(cfg)
    secciones_rows = conn.execute("SELECT * FROM secciones ORDER BY orden ASC, id ASC").fetchall()
    zonas_rows = conn.execute("SELECT * FROM zonas ORDER BY orden ASC, id ASC").fetchall()
    adicionales_rows = conn.execute("SELECT * FROM adicionales WHERE activo = 1 ORDER BY orden ASC, id ASC").fetchall()

    secciones = []
    for s in secciones_rows:
        prods = conn.execute(
            "SELECT * FROM productos WHERE seccion_id = ? AND activo = 1 ORDER BY orden ASC, id ASC",
            (s["id"],)
        ).fetchall()
        secciones.append({
            "id": s["id"],
            "slug": s["slug"],
            "titulo": s["titulo"],
            "banner_img": s["banner_img"],
            "banner_pos": s["banner_pos"],
            "productos": [dict(p) for p in prods]
        })

    adicionales = []
    for a in adicionales_rows:
        sec_list = [int(x) for x in a["secciones_ids"].split(",") if x.strip().isdigit()]
        adicionales.append({
            "id": a["id"],
            "nombre": a["nombre"],
            "precio": a["precio"],
            "tipo": a["tipo"],
            "secciones": sec_list
        })

    zonas = [dict(z) for z in zonas_rows]
    conn.close()

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "cfg": cfg,
            "secciones": secciones,
            "zonas": zonas,
            "adicionales": adicionales
        }
    )


@app.post("/api/pedidos")
def registrar_pedido(pedido: PedidoIn):
    ahora = ahora_ar()
    fecha_str = ahora.strftime("%Y-%m-%d")
    hora_str = ahora.strftime("%H:%M")

    conn = get_db()
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO pedidos
           (fecha, hora, cliente, modalidad, zona, direccion, pago, aclaraciones, detalle, subtotal, envio, total, estado)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDIENTE')""",
        (
            fecha_str,
            hora_str,
            pedido.cliente.strip(),
            pedido.modalidad.strip(),
            pedido.zona.strip(),
            pedido.direccion.strip(),
            pedido.pago.strip(),
            pedido.aclaraciones.strip(),
            pedido.detalle.strip(),
            pedido.subtotal,
            pedido.envio,
            pedido.total,
        )
    )
    pedido_id = cur.lastrowid
    conn.commit()
    conn.close()
    return JSONResponse({"ok": True, "id": pedido_id})


@app.get("/api/pedidos/check", dependencies=[Depends(check_auth)])
def check_nuevos_pedidos(desde_id: int = 0, fecha: Optional[str] = None):
    conn = get_db()
    fecha_filtro = fecha.strip() if fecha else ahora_ar().strftime("%Y-%m-%d")

    rows = conn.execute(
        "SELECT * FROM pedidos WHERE id > ? ORDER BY id ASC",
        (desde_id,)
    ).fetchall()
    nuevos = [dict(r) for r in rows]

    if fecha_filtro == "TODOS":
        validos = conn.execute("SELECT * FROM pedidos WHERE estado != 'CANCELADO'").fetchall()
    else:
        validos = conn.execute(
            "SELECT * FROM pedidos WHERE fecha = ? AND estado != 'CANCELADO'",
            (fecha_filtro,)
        ).fetchall()

    validos_list = [dict(p) for p in validos]
    caja = {
        "cantidad": len(validos_list),
        "total": sum(p["total"] for p in validos_list),
        "efectivo": sum(p["total"] for p in validos_list if "EFECTIVO" in p["pago"].upper()),
        "transferencia": sum(p["total"] for p in validos_list if "TRANSFERENCIA" in p["pago"].upper()),
        "envios": sum(p["envio"] for p in validos_list),
    }

    conn.close()
    return JSONResponse({"ok": True, "pedidos": nuevos, "caja": caja})


# --- AUTENTICACIÓN ADMIN ---

@app.get("/admin/login", response_class=HTMLResponse)
def login_page(request: Request, error: Optional[str] = None):
    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={
            "mode": "login",
            "error": error
        }
    )


@app.post("/admin/login")
def login_submit(password: str = Form(...)):
    if password == ADMIN_PASSWORD:
        resp = RedirectResponse(url="/admin", status_code=303)
        resp.set_cookie(key="biggie_session", value=SESSION_TOKEN, httponly=True, max_age=86400 * 7)
        return resp
    return RedirectResponse(url="/admin/login?error=Clave+incorrecta", status_code=303)


@app.get("/admin/logout")
def logout():
    resp = RedirectResponse(url="/admin/login", status_code=303)
    resp.delete_cookie("biggie_session")
    return resp


# --- PANEL ADMIN ---

@app.get("/admin", response_class=HTMLResponse, dependencies=[Depends(check_auth)])
def admin_dashboard(request: Request, ok: Optional[str] = None, fecha: Optional[str] = None):
    conn = get_db()
    cfg = {row["clave"]: row["valor"] for row in conn.execute("SELECT clave, valor FROM config").fetchall()}
    secciones_rows = conn.execute("SELECT * FROM secciones ORDER BY orden ASC, id ASC").fetchall()
    zonas_rows = conn.execute("SELECT * FROM zonas ORDER BY orden ASC, id ASC").fetchall()
    adicionales_rows = conn.execute("SELECT * FROM adicionales ORDER BY orden ASC, id ASC").fetchall()

    fecha_filtro = fecha.strip() if fecha else ahora_ar().strftime("%Y-%m-%d")
    if fecha_filtro == "TODOS":
        pedidos_rows = conn.execute("SELECT * FROM pedidos ORDER BY id DESC LIMIT 150").fetchall()
    else:
        pedidos_rows = conn.execute(
            "SELECT * FROM pedidos WHERE fecha = ? ORDER BY id DESC",
            (fecha_filtro,)
        ).fetchall()

    pedidos = [dict(p) for p in pedidos_rows]

    validos = [p for p in pedidos if p["estado"] != "CANCELADO"]
    caja = {
        "cantidad": len(validos),
        "total": sum(p["total"] for p in validos),
        "efectivo": sum(p["total"] for p in validos if "EFECTIVO" in p["pago"].upper()),
        "transferencia": sum(p["total"] for p in validos if "TRANSFERENCIA" in p["pago"].upper()),
        "envios": sum(p["envio"] for p in validos),
    }

    secciones = []
    todos_productos = []
    for s in secciones_rows:
        prods = conn.execute(
            "SELECT * FROM productos WHERE seccion_id = ? ORDER BY orden ASC, id ASC",
            (s["id"],)
        ).fetchall()
        prods_list = [dict(p) for p in prods]
        for p in prods_list:
            todos_productos.append({
                "id": p["id"],
                "nombre": p["nombre"],
                "descripcion": p["descripcion"],
                "precio": p["precio"],
                "sticker": p["sticker"],
                "seccion": s["titulo"],
                "banner_img": s["banner_img"]
            })
        secciones.append({
            "id": s["id"],
            "slug": s["slug"],
            "titulo": s["titulo"],
            "banner_img": s["banner_img"],
            "banner_pos": s["banner_pos"],
            "orden": s["orden"],
            "productos": prods_list
        })

    adicionales = []
    for a in adicionales_rows:
        d = dict(a)
        d["sec_ids_list"] = [int(x) for x in d["secciones_ids"].split(",") if x.strip().isdigit()]
        adicionales.append(d)

    zonas = [dict(z) for z in zonas_rows]
    conn.close()

    return templates.TemplateResponse(
        request=request,
        name="admin.html",
        context={
            "mode": "dashboard",
            "cfg": cfg,
            "secciones": secciones,
            "todos_productos": todos_productos,
            "zonas": zonas,
            "adicionales": adicionales,
            "pedidos": pedidos,
            "caja": caja,
            "fecha_filtro": fecha_filtro,
            "ok": ok
        }
    )


@app.post("/admin/pedido-local", dependencies=[Depends(check_auth)])
def crear_pedido_local(payload: PedidoLocalIn, fecha: Optional[str] = None):
    if not payload.items:
        return JSONResponse({"ok": False, "error": "Agregá al menos un ítem."}, status_code=400)

    conn = get_db()
    cur = conn.cursor()

    adic_rows = cur.execute("SELECT id, nombre, precio, tipo FROM adicionales").fetchall()
    adic_map = {r["id"]: dict(r) for r in adic_rows}

    lineas_detalle = []
    subtotal = 0

    for item in payload.items:
        cant = max(1, int(item.cantidad or 1))
        prod = cur.execute(
            "SELECT id, nombre, precio FROM productos WHERE id = ?",
            (item.producto_id,)
        ).fetchone()
        if not prod:
            conn.close()
            return JSONResponse({"ok": False, "error": f"Producto {item.producto_id} no encontrado."}, status_code=404)

        precio_base = _parse_precio_ars(prod["precio"])
        extras_txt = []
        extras_unit = 0

        for aid in (item.adicionales_ids or []):
            ad = adic_map.get(aid)
            if not ad:
                continue
            if ad["tipo"] == "QUITAR":
                extras_txt.append(f"- {ad['nombre']}")
            else:
                p_ad = int(ad["precio"] or 0)
                extras_unit += p_ad
                extras_txt.append(f"+ {ad['nombre']}")

        precio_item_total = (precio_base + extras_unit) * cant
        subtotal += precio_item_total

        mods_part = f" [{', '.join(extras_txt)}]" if extras_txt else ""
        precio_fmt = f"${precio_item_total:,}".replace(",", ".")
        lineas_detalle.append(f"- {cant}x {prod['nombre']}{mods_part} ({precio_fmt})")

    ahora = ahora_ar()
    fecha_str = ahora.strftime("%Y-%m-%d")
    hora_str = ahora.strftime("%H:%M")
    cliente_txt = (payload.cliente or "").strip() or "Mostrador"
    pago_txt = (payload.pago or "EFECTIVO").strip().upper()
    detalle_txt = "\n".join(lineas_detalle)

    cur.execute(
        """INSERT INTO pedidos
           (fecha, hora, cliente, modalidad, zona, direccion, pago, aclaraciones, detalle, subtotal, envio, total, estado)
           VALUES (?, ?, ?, 'LOCAL / RETIRO', '', '', ?, ?, ?, ?, 0, ?, 'PENDIENTE')""",
        (
            fecha_str,
            hora_str,
            cliente_txt,
            pago_txt,
            (payload.aclaraciones or "").strip(),
            detalle_txt,
            subtotal,
            subtotal,
        )
    )
    pedido_id = cur.lastrowid
    conn.commit()

    row = cur.execute("SELECT * FROM pedidos WHERE id = ?", (pedido_id,)).fetchone()
    pedido_dict = dict(row) if row else {}

    fecha_filtro = fecha.strip() if fecha else fecha_str
    if fecha_filtro == "TODOS":
        validos = conn.execute("SELECT * FROM pedidos WHERE estado != 'CANCELADO'").fetchall()
    else:
        validos = conn.execute(
            "SELECT * FROM pedidos WHERE fecha = ? AND estado != 'CANCELADO'",
            (fecha_filtro,)
        ).fetchall()

    validos_list = [dict(p) for p in validos]
    caja = {
        "cantidad": len(validos_list),
        "total": sum(p["total"] for p in validos_list),
        "efectivo": sum(p["total"] for p in validos_list if "EFECTIVO" in p["pago"].upper()),
        "transferencia": sum(p["total"] for p in validos_list if "TRANSFERENCIA" in p["pago"].upper()),
        "envios": sum(p["envio"] for p in validos_list),
    }
    conn.close()

    return JSONResponse({"ok": True, "pedido": pedido_dict, "caja": caja})


@app.post("/admin/pedidos/{pedido_id}/estado", dependencies=[Depends(check_auth)])
def update_pedido_estado(pedido_id: int, estado: str = Form(...), fecha_actual: str = Form("")):
    conn = get_db()
    conn.execute("UPDATE pedidos SET estado = ? WHERE id = ?", (estado.strip().upper(), pedido_id))
    conn.commit()
    conn.close()
    redir = f"/admin?fecha={fecha_actual}&ok=Pedido+%23{pedido_id}+marcado+como+{estado}" if fecha_actual else f"/admin?ok=Pedido+%23{pedido_id}+actualizado"
    return RedirectResponse(url=redir, status_code=303)


@app.post("/admin/pedidos/{pedido_id}/eliminar", dependencies=[Depends(check_auth)])
def delete_pedido(pedido_id: int, fecha_actual: str = Form("")):
    conn = get_db()
    conn.execute("DELETE FROM pedidos WHERE id = ?", (pedido_id,))
    conn.commit()
    conn.close()
    redir = f"/admin?fecha={fecha_actual}&ok=Pedido+eliminado" if fecha_actual else "/admin?ok=Pedido+eliminado"
    return RedirectResponse(url=redir, status_code=303)


@app.post("/admin/adicionales/nuevo", dependencies=[Depends(check_auth)])
async def add_adicional(request: Request):
    form = await request.form()
    nombre = str(form.get("nombre", "")).strip()
    precio = int(form.get("precio") or 0)
    tipo = str(form.get("tipo", "EXTRA")).strip().upper()
    orden = int(form.get("orden") or 10)
    sec_ids = ",".join(str(x) for x in form.getlist("secciones_ids"))

    conn = get_db()
    conn.execute(
        "INSERT INTO adicionales (nombre, precio, tipo, secciones_ids, activo, orden) VALUES (?, ?, ?, ?, 1, ?)",
        (nombre, precio, tipo, sec_ids, orden)
    )
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Adicional+agregado", status_code=303)


@app.post("/admin/adicionales/{adic_id}/editar", dependencies=[Depends(check_auth)])
async def edit_adicional(adic_id: int, request: Request):
    form = await request.form()
    nombre = str(form.get("nombre", "")).strip()
    precio = int(form.get("precio") or 0)
    tipo = str(form.get("tipo", "EXTRA")).strip().upper()
    orden = int(form.get("orden") or 0)
    activo = 1 if form.get("activo") == "1" else 0
    sec_ids = ",".join(str(x) for x in form.getlist("secciones_ids"))

    conn = get_db()
    conn.execute(
        """UPDATE adicionales
           SET nombre = ?, precio = ?, tipo = ?, secciones_ids = ?, activo = ?, orden = ?
           WHERE id = ?""",
        (nombre, precio, tipo, sec_ids, activo, orden, adic_id)
    )
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Adicional+guardado", status_code=303)


@app.post("/admin/adicionales/{adic_id}/eliminar", dependencies=[Depends(check_auth)])
def delete_adicional(adic_id: int):
    conn = get_db()
    conn.execute("DELETE FROM adicionales WHERE id = ?", (adic_id,))
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Adicional+eliminado", status_code=303)


@app.post("/admin/toggle-cocina", dependencies=[Depends(check_auth)])
def toggle_cocina():
    conn = get_db()
    row = conn.execute("SELECT valor FROM config WHERE clave = 'cocina_abierta'").fetchone()
    actual = row["valor"] if row else "1"
    nuevo = "0" if actual == "1" else "1"
    conn.execute("INSERT OR REPLACE INTO config (clave, valor) VALUES ('cocina_abierta', ?)", (nuevo,))
    conn.commit()
    conn.close()
    msg = "Cocina+ABIERTA+para+pedidos" if nuevo == "1" else "Cocina+PAUSADA+(Cerrada)"
    return RedirectResponse(url=f"/admin?ok={msg}", status_code=303)


@app.post("/admin/zonas/nueva", dependencies=[Depends(check_auth)])
def add_zona(nombre: str = Form(...), costo: int = Form(0), orden: int = Form(10)):
    conn = get_db()
    conn.execute("INSERT INTO zonas (nombre, costo, orden) VALUES (?, ?, ?)", (nombre.strip(), costo, orden))
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Zona+agregada", status_code=303)


@app.post("/admin/zonas/{zona_id}/editar", dependencies=[Depends(check_auth)])
def edit_zona(zona_id: int, nombre: str = Form(...), costo: int = Form(0), orden: int = Form(0)):
    conn = get_db()
    conn.execute("UPDATE zonas SET nombre = ?, costo = ?, orden = ? WHERE id = ?", (nombre.strip(), costo, orden, zona_id))
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Zona+actualizada", status_code=303)


@app.post("/admin/zonas/{zona_id}/eliminar", dependencies=[Depends(check_auth)])
def delete_zona(zona_id: int):
    conn = get_db()
    conn.execute("DELETE FROM zonas WHERE id = ?", (zona_id,))
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Zona+eliminada", status_code=303)


@app.post("/admin/config", dependencies=[Depends(check_auth)])
async def update_config(
    request: Request,
    hero_file: Optional[UploadFile] = File(None),
    cocina_file: Optional[UploadFile] = File(None),
    logo_negro_file: Optional[UploadFile] = File(None),
    logo_blanco_file: Optional[UploadFile] = File(None),
):
    form = await request.form()
    conn = get_db()
    cur = conn.cursor()

    text_keys = [
        "texto_cerrado", "marquee_texto", "hero_titulo", "hero_horario", "hero_pos",
        "ticket_zona", "ticket_apertura", "ticket_cierre", "ticket_modalidad", "ticket_sello",
        "cocina_pos", "direccion_texto", "direccion_url",
        "whatsapp_numero", "whatsapp_mensaje", "instagram_usuario", "tiktok_usuario",
        "agencia_texto", "agencia_url"
    ]
    for k in text_keys:
        if k in form:
            cur.execute("INSERT OR REPLACE INTO config (clave, valor) VALUES (?, ?)", (k, str(form[k])))

    if hero_file and hero_file.filename:
        path = save_uploaded_image(hero_file, "hero.jpg")
        if path:
            cur.execute("INSERT OR REPLACE INTO config (clave, valor) VALUES ('hero_img', ?)", (path,))

    if cocina_file and cocina_file.filename:
        path = save_uploaded_image(cocina_file, "cocina.jpg")
        if path:
            cur.execute("INSERT OR REPLACE INTO config (clave, valor) VALUES ('cocina_img', ?)", (path,))

    if logo_negro_file and logo_negro_file.filename:
        save_uploaded_image(logo_negro_file, "logo-negro.png")

    if logo_blanco_file and logo_blanco_file.filename:
        save_uploaded_image(logo_blanco_file, "logo-blanco.png")

    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Configuracion+guardada", status_code=303)


@app.post("/admin/secciones/nueva", dependencies=[Depends(check_auth)])
def add_seccion(
    titulo: str = Form(...),
    orden: int = Form(10),
    banner_pos: str = Form("50% 50%"),
    banner_file: Optional[UploadFile] = File(None)
):
    slug = "".join(c.lower() if c.isalnum() else "-" for c in titulo).strip("-")
    if not slug:
        slug = f"sec-{secrets.token_hex(3)}"

    banner_img = ""
    if banner_file and banner_file.filename:
        banner_img = save_uploaded_image(banner_file, f"banner-{slug}.jpg")

    conn = get_db()
    conn.execute(
        "INSERT INTO secciones (slug, titulo, banner_img, banner_pos, orden) VALUES (?, ?, ?, ?, ?)",
        (slug, titulo.strip().upper(), banner_img, banner_pos, orden)
    )
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Seccion+creada", status_code=303)


@app.post("/admin/secciones/{sec_id}/editar", dependencies=[Depends(check_auth)])
def edit_seccion(
    sec_id: int,
    titulo: str = Form(...),
    orden: int = Form(0),
    banner_pos: str = Form("50% 50%"),
    quitar_banner: Optional[str] = Form(None),
    banner_file: Optional[UploadFile] = File(None)
):
    conn = get_db()
    row = conn.execute("SELECT slug, banner_img FROM secciones WHERE id = ?", (sec_id,)).fetchone()
    if not row:
        conn.close()
        return RedirectResponse(url="/admin", status_code=303)

    banner_img = row["banner_img"]
    if quitar_banner == "1":
        banner_img = ""
    elif banner_file and banner_file.filename:
        banner_img = save_uploaded_image(banner_file, f"banner-{row['slug']}.jpg")

    conn.execute(
        "UPDATE secciones SET titulo = ?, orden = ?, banner_img = ?, banner_pos = ? WHERE id = ?",
        (titulo.strip().upper(), orden, banner_img, banner_pos, sec_id)
    )
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Seccion+actualizada", status_code=303)


@app.post("/admin/secciones/{sec_id}/eliminar", dependencies=[Depends(check_auth)])
def delete_seccion(sec_id: int):
    conn = get_db()
    conn.execute("DELETE FROM productos WHERE seccion_id = ?", (sec_id,))
    conn.execute("DELETE FROM secciones WHERE id = ?", (sec_id,))
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Seccion+eliminada", status_code=303)


@app.post("/admin/productos/nuevo", dependencies=[Depends(check_auth)])
def add_producto(
    seccion_id: int = Form(...),
    nombre: str = Form(...),
    descripcion: str = Form(...),
    precio: str = Form(...),
    sticker: str = Form(""),
    orden: int = Form(10)
):
    conn = get_db()
    conn.execute(
        "INSERT INTO productos (seccion_id, nombre, descripcion, precio, sticker, activo, orden) VALUES (?, ?, ?, ?, ?, 1, ?)",
        (seccion_id, nombre.strip(), descripcion.strip(), precio.strip(), sticker.strip().upper(), orden)
    )
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Plato+agregado", status_code=303)


@app.post("/admin/productos/{prod_id}/editar", dependencies=[Depends(check_auth)])
def edit_producto(
    prod_id: int,
    seccion_id: int = Form(...),
    nombre: str = Form(...),
    descripcion: str = Form(...),
    precio: str = Form(...),
    sticker: str = Form(""),
    orden: int = Form(0),
    activo: Optional[str] = Form(None)
):
    is_active = 1 if activo == "1" else 0
    conn = get_db()
    conn.execute(
        """UPDATE productos
           SET seccion_id = ?, nombre = ?, descripcion = ?, precio = ?, sticker = ?, activo = ?, orden = ?
           WHERE id = ?""",
        (seccion_id, nombre.strip(), descripcion.strip(), precio.strip(), sticker.strip().upper(), is_active, orden, prod_id)
    )
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Plato+guardado", status_code=303)


@app.post("/admin/productos/{prod_id}/eliminar", dependencies=[Depends(check_auth)])
def delete_producto(prod_id: int):
    conn = get_db()
    conn.execute("DELETE FROM productos WHERE id = ?", (prod_id,))
    conn.commit()
    conn.close()
    return RedirectResponse(url="/admin?ok=Plato+eliminado", status_code=303)