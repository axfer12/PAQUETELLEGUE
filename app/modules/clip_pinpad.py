"""
Cobros con terminal Clip (API PinPad) — PAQUETELLEGUE
=====================================================
Manda el monto a una terminal Clip inteligente (Total 3, Ultra, Stand 2, Clip PinPad)
y consulta si el cliente pagó.  Referencia oficial: developer.payclip.com (API de PinPad).

  POST   {BASE}/payment                      -> crea el cobro en la terminal
  GET    {BASE}/payment?pinpadRequestId=...  -> estado (PENDING, IN_PROCESS, APPROVED, REJECTED, CANCELED)
  DELETE {BASE}/payment/{id}                 -> cancela (solo si la terminal aún no lo toma)
  GET    {BASE}/devices/status               -> ¿terminal conectada?

Credenciales POR SUCURSAL (tabla configuracion_sucursal):
  clip_api_key, clip_api_secret, clip_serial, clip_activo ("1" / "0")
"""
from __future__ import annotations
import base64, json, os, time, uuid
from datetime import datetime, timezone

import requests

from app.modules import database as db

BASE    = os.environ.get("CLIP_PINPAD_BASE", "https://api.payclip.io/f2f/pinpad/v1").rstrip("/")
TIMEOUT = 20


class ClipError(Exception):
    def __init__(self, msg, code=None, http=None):
        super().__init__(msg)
        self.code, self.http = code, http


# ── Configuración por sucursal ───────────────────────────────────────────────
def cargar_cfg(sucursal_id):
    """Devuelve {key, secret, serial, activo} de la sucursal (activo=False si falta algo)."""
    c = db.get_config_sucursal(sucursal_id) or {}
    cfg = {
        "key":    (c.get("clip_api_key") or "").strip(),
        "secret": (c.get("clip_api_secret") or "").strip(),
        "serial": (c.get("clip_serial") or "").strip(),
    }
    cfg["activo"] = (c.get("clip_activo") == "1") and all(cfg.values())
    return cfg


def _headers(cfg, extra=None):
    token = base64.b64encode(f"{cfg['key']}:{cfg['secret']}".encode()).decode()
    h = {"Authorization": f"Basic {token}", "Content-Type": "application/json"}
    if extra:
        h.update(extra)
    return h


def _json(resp):
    try:
        return resp.json()
    except Exception:
        return {}


def _error(resp, por_defecto):
    d = _json(resp)
    code = d.get("code") if isinstance(d, dict) else None
    msg  = (d.get("message") if isinstance(d, dict) else None) or por_defecto
    if resp.status_code == 401:
        msg, code = "Clip rechazó las credenciales (API key / secreto incorrectos).", code or "UNAUTHORIZED"
    elif code in ("PINPAD_TERMINAL_TIMEOUT_EXCEPTION", "ERR10_04"):
        msg = "La terminal no responde: revisa que esté encendida, con internet y con la app PinPad abierta."
    return ClipError(msg, code=code, http=resp.status_code)


# ── Llamadas a Clip ──────────────────────────────────────────────────────────
def crear_cobro(cfg, monto, referencia):
    """Envía el cobro a la terminal. Devuelve el pinpad_request_id."""
    body = {
        "amount": round(float(monto), 2),
        "reference": referencia,
        "serial_number_pos": cfg["serial"],
        "preferences": {
            "is_tip_enabled": False,            # sin pantalla de propina
            "is_auto_return_enabled": False,
            "is_dcc_enabled": False,            # cobro siempre en MXN
            "is_auto_print_receipt_enabled": False,   # el recibo lo imprime el sistema
        },
    }
    try:
        r = requests.post(f"{BASE}/payment", headers=_headers(cfg), data=json.dumps(body), timeout=TIMEOUT)
    except requests.RequestException as e:
        raise ClipError(f"No se pudo conectar con Clip: {e}")
    if r.status_code >= 300:
        raise _error(r, f"Clip respondió {r.status_code} al crear el cobro.")
    d = _json(r)
    rid = d.get("pinpad_request_id") or d.get("pinpadRequestId") or d.get("id")
    if not rid:
        raise ClipError("Clip no devolvió el identificador del cobro.")
    return rid


def _buscar(obj, claves):
    """Busca recursivamente la primera clave (en orden de prioridad) con valor útil."""
    for clave in claves:
        pila = [obj]
        while pila:
            x = pila.pop(0)
            if isinstance(x, dict):
                if x.get(clave) not in (None, "", [], {}):
                    return x[clave]
                pila.extend(x.values())
            elif isinstance(x, list):
                pila.extend(x)
    return None


_ESTADOS = {
    "APPROVED": "aprobado", "REJECTED": "rechazado",
    "CANCELED": "cancelado", "CANCELLED": "cancelado",
    "PENDING": "pendiente", "IN_PROCESS": "en_proceso",
}


def consultar(cfg, rid):
    """Estado normalizado del cobro: estado, autorizacion, pagado, motivo, crudo."""
    try:
        r = requests.get(f"{BASE}/payment", params={"pinpadRequestId": rid},
                         headers=_headers(cfg, {"Pinpad-Include-Detail": "true"}), timeout=TIMEOUT)
    except requests.RequestException as e:
        raise ClipError(f"No se pudo conectar con Clip: {e}")
    if r.status_code >= 300:
        raise _error(r, f"Clip respondió {r.status_code} al consultar el cobro.")
    d = _json(r)
    crudo = str(d.get("status") or "").upper()
    estado = _ESTADOS.get(crudo, "desconocido")
    # Una transacción aprobada puede traer el detalle en minúsculas ("approved")
    det_status = str(_buscar(d.get("detail") or {}, ["status"]) or "").upper()
    if estado in ("pendiente", "en_proceso", "desconocido") and det_status == "APPROVED":
        estado = "aprobado"
    aut = _buscar(d, ["authorization_id", "authorization_code", "receipt_no", "receipt_number", "receiptNumber"])
    pagado = _buscar(d, ["paid_amount"])
    err = _buscar(d, ["error"])
    motivo = ""
    if isinstance(err, dict):
        motivo = " ".join(str(err.get(k)) for k in ("code", "message") if err.get(k))
    elif err:
        motivo = str(err)
    try:
        pagado = float(pagado) if pagado is not None else None
    except (TypeError, ValueError):
        pagado = None
    return {"estado": estado, "autorizacion": str(aut) if aut else "", "pagado": pagado,
            "motivo": motivo, "crudo": crudo}


def cancelar(cfg, rid):
    """Cancela el cobro si la terminal todavía no lo toma."""
    try:
        r = requests.delete(f"{BASE}/payment/{rid}", headers=_headers(cfg), timeout=TIMEOUT)
    except requests.RequestException as e:
        raise ClipError(f"No se pudo conectar con Clip: {e}")
    if r.status_code >= 300:
        d = _json(r)
        if d.get("code") == "PAYMENT_REQUEST_ISSUE":
            raise ClipError("La terminal ya tomó el cobro: cancélalo en la terminal.", code="YA_TOMADO", http=r.status_code)
        raise _error(r, f"Clip respondió {r.status_code} al cancelar.")
    return True


def _extraer_dispositivos(d):
    """Normaliza la respuesta de /devices/status a una lista de dispositivos."""
    if isinstance(d, list):
        return d
    if isinstance(d, dict):
        for k in ("devices", "data", "items", "results"):
            if isinstance(d.get(k), list):
                return d[k]
        return [d] if d else []
    return []


def estado_dispositivo(cfg):
    """Consulta si la terminal está registrada y conectada. Devuelve (ok, mensaje).
    Si Clip no ve la terminal, el mensaje incluye la respuesta CRUDA de Clip para poder diagnosticar."""
    serial = (cfg.get("serial") or "").strip()
    intentos = [("serial_number", {"serial_number": serial}),
                ("serialNumber", {"serialNumber": serial}),
                ("sin filtro", {})]
    resumen = []
    for nombre, params in intentos:
        try:
            r = requests.get(f"{BASE}/devices/status", params=params,
                             headers=_headers(cfg), timeout=TIMEOUT)
        except requests.RequestException as e:
            return False, f"No se pudo conectar con Clip: {e}"
        if r.status_code == 401:
            return False, "Clip rechazó las credenciales (API key / secreto incorrectos)."
        cuerpo = (r.text or "").strip().replace("\n", " ")[:300]
        print(f"[CLIP] devices/status ({nombre}) HTTP {r.status_code}: {cuerpo}", flush=True)
        resumen.append(f"· {nombre}: HTTP {r.status_code} → {cuerpo or '(vacío)'}")
        if r.status_code >= 300:
            continue
        lista = _extraer_dispositivos(_json(r))
        if lista:
            if nombre == "sin filtro":
                # Clip devolvió terminales de la cuenta pero no con ese serial
                seriales = [str((x or {}).get("serial_number") or (x or {}).get("serialNumber") or "?") for x in lista if isinstance(x, dict)]
                return False, ("Clip ve estas terminales en tu cuenta: " + ", ".join(seriales[:8]) +
                               f". El serial guardado ({serial}) no coincide con ninguna: corrígelo.")
            return True, "Terminal registrada y lista para cobrar."
    aviso = ""
    if (cfg.get("key") or "").lower().startswith("test_"):
        aviso = ("\n⚠ La API Key empieza con «test_»: es de PRUEBAS y normalmente no llega a terminales físicas. "
                 "Usa las credenciales de producción.")
    return False, ("Credenciales aceptadas, pero Clip no devuelve ninguna terminal con el serial «" + serial + "».\n"
                   "Respuesta de Clip:\n" + "\n".join(resumen) + aviso)


# ── Registro local de cobros (auditoría y reanudar si se recarga la página) ──
def _ahora():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def asegurar_tabla():
    conn, cur, ph = db.get_conn()
    pk = "SERIAL PRIMARY KEY" if db._is_postgres() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    cur.execute(f"""CREATE TABLE IF NOT EXISTS clip_cobros (
        id {pk},
        sucursal_id INTEGER, usuario_id INTEGER,
        pinpad_request_id TEXT UNIQUE, referencia TEXT, monto REAL,
        estado TEXT, autorizacion TEXT, pagado REAL, motivo TEXT,
        guia_id INTEGER, creado TEXT, actualizado TEXT)""")
    conn.commit(); conn.close()


def nueva_referencia(sucursal_id):
    return f"PLG{sucursal_id}-{int(time.time())}-{uuid.uuid4().hex[:6]}"


def registrar(sucursal_id, usuario_id, rid, referencia, monto):
    asegurar_tabla()
    conn, cur, ph = db.get_conn()
    cur.execute(f"INSERT INTO clip_cobros (sucursal_id,usuario_id,pinpad_request_id,referencia,monto,estado,creado,actualizado) "
                f"VALUES ({ph},{ph},{ph},{ph},{ph},{ph},{ph},{ph})",
                (sucursal_id, usuario_id, rid, referencia, float(monto), "pendiente", _ahora(), _ahora()))
    conn.commit(); conn.close()


def obtener(sucursal_id, rid):
    """Fila del cobro SOLO si pertenece a la sucursal (dict) o None."""
    asegurar_tabla()
    conn, cur, ph = db.get_conn()
    cur.execute(f"SELECT * FROM clip_cobros WHERE pinpad_request_id={ph} AND sucursal_id={ph}", (rid, sucursal_id))
    row = cur.fetchone(); conn.close()
    return dict(row) if row else None


def actualizar(rid, **campos):
    if not campos:
        return
    campos["actualizado"] = _ahora()
    conn, cur, ph = db.get_conn()
    sets = ", ".join(f"{k}={ph}" for k in campos)
    cur.execute(f"UPDATE clip_cobros SET {sets} WHERE pinpad_request_id={ph}", list(campos.values()) + [rid])
    conn.commit(); conn.close()
