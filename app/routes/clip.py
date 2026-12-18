"""Rutas de cobro con terminal Clip — se registran en /api/clip/..."""
from flask import Blueprint, request, jsonify
from flask_login import login_required, current_user
from app.modules import database as db
from app.modules import clip_pinpad as clip
import sys

bp = Blueprint("clip", __name__)

MONTO_MAX = 50000.0


def _log(msg):
    print(f"[CLIP] {msg}", flush=True, file=sys.stderr)


def _es_admin():
    return bool(getattr(current_user, "is_admin", False))


def _puede_configurar(sid):
    # Admin global (rol admin) configura cualquier sucursal
    return _es_admin()


@bp.route("/config", methods=["GET"])
@login_required
def config():
    """Solo dice si el cobro con terminal está activo. Nunca devuelve credenciales."""
    cfg = clip.cargar_cfg(current_user.sucursal_id)
    return jsonify({"ok": True, "activo": bool(cfg["activo"])})


@bp.route("/cobrar", methods=["POST"])
@login_required
def cobrar():
    cfg = clip.cargar_cfg(current_user.sucursal_id)
    if not cfg["activo"]:
        return jsonify({"ok": False, "error": "El cobro con terminal Clip no está activo en esta sucursal."}), 400
    d = request.get_json(silent=True) or {}
    try:
        monto = round(float(d.get("monto")), 2)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Monto no válido."}), 400
    if not (0 < monto <= MONTO_MAX):
        return jsonify({"ok": False, "error": f"El monto debe ser mayor a $0 y de máximo ${MONTO_MAX:,.0f}."}), 400
    ref = clip.nueva_referencia(current_user.sucursal_id)
    try:
        rid = clip.crear_cobro(cfg, monto, ref)
    except clip.ClipError as e:
        _log(f"ERROR al crear cobro ${monto} ref={ref}: {e} (code={e.code} http={e.http})")
        return jsonify({"ok": False, "error": str(e), "code": e.code}), 400
    clip.registrar(current_user.sucursal_id, current_user.id, rid, ref, monto)
    _log(f"cobro creado ${monto} rid={rid} sucursal={current_user.sucursal_id}")
    return jsonify({"ok": True, "pinpad_request_id": rid, "monto": monto})


@bp.route("/estado/<rid>", methods=["GET"])
@login_required
def estado(rid):
    fila = clip.obtener(current_user.sucursal_id, rid)
    if not fila:
        return jsonify({"ok": False, "error": "Cobro no encontrado."}), 404
    # Si ya quedó en un estado final, no hace falta volver a preguntar a Clip
    if fila["estado"] in ("aprobado", "rechazado", "cancelado"):
        return jsonify({"ok": True, "estado": fila["estado"], "autorizacion": fila.get("autorizacion") or "",
                        "monto": fila["monto"], "motivo": fila.get("motivo") or ""})
    cfg = clip.cargar_cfg(current_user.sucursal_id)
    try:
        r = clip.consultar(cfg, rid)
    except clip.ClipError as e:
        return jsonify({"ok": False, "error": str(e)}), 502
    aut = r["autorizacion"]
    if r["estado"] == "aprobado":
        if not aut:                       # el sistema exige un folio para el recibo
            aut = rid[-8:].upper()
        if r["pagado"] is not None and abs(r["pagado"] - float(fila["monto"])) > 0.01:
            _log(f"AVISO monto distinto rid={rid}: pedido {fila['monto']} pagado {r['pagado']}")
    if r["estado"] != fila["estado"] or (aut and aut != (fila.get("autorizacion") or "")):
        clip.actualizar(rid, estado=r["estado"], autorizacion=aut, pagado=r["pagado"], motivo=r["motivo"])
        _log(f"rid={rid} -> {r['estado']} aut={aut}")
    return jsonify({"ok": True, "estado": r["estado"], "autorizacion": aut, "monto": fila["monto"],
                    "pagado": r["pagado"], "motivo": r["motivo"]})


@bp.route("/cancelar/<rid>", methods=["POST"])
@login_required
def cancelar(rid):
    fila = clip.obtener(current_user.sucursal_id, rid)
    if not fila:
        return jsonify({"ok": False, "error": "Cobro no encontrado."}), 404
    if fila["estado"] == "aprobado":
        return jsonify({"ok": False, "error": "El cobro ya fue aprobado; no se puede cancelar desde aquí."}), 400
    cfg = clip.cargar_cfg(current_user.sucursal_id)
    try:
        clip.cancelar(cfg, rid)
    except clip.ClipError as e:
        return jsonify({"ok": False, "error": str(e), "code": e.code}), 400
    clip.actualizar(rid, estado="cancelado")
    _log(f"cobro cancelado rid={rid}")
    return jsonify({"ok": True})


@bp.route("/vincular", methods=["POST"])
@login_required
def vincular():
    """Liga el cobro aprobado con la guía que se generó (trazabilidad)."""
    d = request.get_json(silent=True) or {}
    rid, guia_id = d.get("pinpad_request_id"), d.get("guia_id")
    fila = clip.obtener(current_user.sucursal_id, rid) if rid else None
    if not fila or not guia_id:
        return jsonify({"ok": False}), 404
    clip.actualizar(rid, guia_id=int(guia_id))
    return jsonify({"ok": True})


@bp.route("/admin/<int:sid>", methods=["GET"])
@login_required
def admin_leer(sid):
    if not _puede_configurar(sid):
        return jsonify({"ok": False, "error": "Solo administradores."}), 403
    c = db.get_config_sucursal(sid) or {}
    k = c.get("clip_api_key") or ""
    return jsonify({"ok": True, "activo": c.get("clip_activo") == "1", "serial": c.get("clip_serial") or "",
                    "key_ultimos4": k[-4:] if k else "", "tiene_secreto": bool(c.get("clip_api_secret"))})


@bp.route("/admin/<int:sid>", methods=["POST"])
@login_required
def admin_guardar(sid):
    if not _puede_configurar(sid):
        return jsonify({"ok": False, "error": "Solo administradores."}), 403
    d = request.get_json(silent=True) or {}
    key, secret = (d.get("api_key") or "").strip(), (d.get("api_secret") or "").strip()
    serial = (d.get("serial") or "").strip()
    if key:
        db.set_config_sucursal(sid, "clip_api_key", key)
    if secret:                              # el secreto solo se cambia si se escribe uno nuevo
        db.set_config_sucursal(sid, "clip_api_secret", secret)
    db.set_config_sucursal(sid, "clip_serial", serial)
    db.set_config_sucursal(sid, "clip_activo", "1" if d.get("activo") else "0")
    return jsonify({"ok": True})


@bp.route("/admin/<int:sid>/probar", methods=["POST"])
@login_required
def admin_probar(sid):
    if not _puede_configurar(sid):
        return jsonify({"ok": False, "error": "Solo administradores."}), 403
    c = db.get_config_sucursal(sid) or {}
    cfg = {"key": (c.get("clip_api_key") or "").strip(), "secret": (c.get("clip_api_secret") or "").strip(),
           "serial": (c.get("clip_serial") or "").strip()}
    if not all(cfg.values()):
        return jsonify({"ok": False, "error": "Guarda primero la API key, el secreto y el número de serie."}), 400
    ok, msg = clip.estado_dispositivo(cfg)
    return jsonify({"ok": ok, "mensaje": msg})
