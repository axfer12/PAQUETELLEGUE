/* ─────────────────────────────────────────────────────────────────────────────
   Cobro con terminal Clip (API PinPad) — Nueva guía
   Flujo: método de pago = tarjeta  →  "Cobrar en terminal Clip"  →  el cliente paga
          →  Clip aprueba  →  se llena el N. de aprobación  →  se genera la guía.
   Si la terminal falla, la casilla "Cobrar manualmente" deja trabajar como antes.
   No modifica nueva_guia.js: solo envuelve generarGuia() y nuevaGuia().
   ───────────────────────────────────────────────────────────────────────────── */
(function () {
  const $ = id => document.getElementById(id);
  const KEY = "plg_clip_cobro";           // cobro en curso / aprobado (sobrevive a recargar la página)
  const CADUCA_MS = 15 * 60 * 1000;       // un cobro aprobado sin usar caduca en 15 min
  const ESPERA_MAX_MS = 10 * 60 * 1000;

  let activo = false;                     // ¿la sucursal tiene Clip activo?
  let st = null;                          // {rid, monto, clave, estado, aut, ts, vinculado}
  let timer = null, fallos = 0, ultimaAut = "", cobrando = false, cerrada = false;   // cerrada = ya se cobró y se generó la guía de esta venta

  const esTarjeta = () => ["tarjeta_debito", "tarjeta_credito"].includes($("metodo-pago")?.value);
  const manual = () => !!$("clip-manual")?.checked;
  const clave = () => ((($("d_nombre")?.value || "") + "|" + ($("d_cp")?.value || "")).trim().toUpperCase());
  const dinero = n => "$" + Number(n).toFixed(2);

  function total() {
    const base = (typeof _precioBaseGuia === "number" && _precioBaseGuia > 0) ? _precioBaseGuia : 0;
    const ins = (typeof _insumosCarrito !== "undefined" ? _insumosCarrito : [])
      .reduce((s, i) => s + (parseFloat(i.subtotal) || 0), 0);
    return parseFloat((base + ins).toFixed(2));
  }

  function guardar() { try { st ? localStorage.setItem(KEY, JSON.stringify(st)) : localStorage.removeItem(KEY); } catch (e) {} }
  function leer() {
    try {
      const s = JSON.parse(localStorage.getItem(KEY) || "null");
      if (s && Date.now() - s.ts < CADUCA_MS + ESPERA_MAX_MS) return s;
    } catch (e) {}
    return null;
  }

  function msg(html, tipo) {
    const el = $("clip-estado"); if (!el) return;
    el.className = "note " + (tipo === "ok" ? "note-ok" : tipo === "err" ? "note-danger" : tipo === "warn" ? "note-warn" : "");
    el.style.margin = "10px 0 0";
    el.innerHTML = html;
    el.classList.toggle("hidden", !html);
  }

  function aprobadoVigente() {
    return st && st.estado === "aprobado" && Date.now() - st.ts < CADUCA_MS;
  }

  /* ── Pantalla ─────────────────────────────────────────────────────────── */
  function refrescar() {
    const box = $("clip-box"); if (!box) return;
    box.classList.toggle("hidden", !(activo && esTarjeta()));
    if (!(activo && esTarjeta())) return;
    const t = total();
    const tot = $("clip-total"); if (tot) tot.textContent = t > 0 ? dinero(t) + " MXN" : "—";
    const pendiente = st && st.estado === "pendiente";
    const ok = aprobadoVigente() && Math.abs(st.monto - t) < 0.01 && st.clave === clave();
    const bc = $("btn-clip-cobrar"), bx = $("btn-clip-cancelar");
    if (bc) {
      bc.disabled = !!(pendiente || cobrando || cerrada || manual() || !(t > 0));
      bc.textContent = cerrada ? "✓ Cobrado" : ok ? "✓ Cobro aprobado" : (pendiente ? "Esperando pago en la terminal…" : "💳 Cobrar en terminal Clip");
    }
    if (bx) bx.classList.toggle("hidden", !pendiente);
    // Si el total cambió después de aprobar, avisar (hay que cobrar de nuevo o cobrar la diferencia a mano)
    if (aprobadoVigente() && !ok && !pendiente && !manual()) {
      const distinto = st.clave !== clave() ? "los datos del destinatario cambiaron" : `el total cambió (${dinero(st.monto)} → ${dinero(t)})`;
      msg(`Hay un cobro aprobado de ${dinero(st.monto)} (aut. ${st.aut}), pero ${distinto}. Vuelve a cotizar con los mismos datos, o cobra de nuevo.`, "warn");
    }
    // Ligar el cobro con la guía en cuanto se genera
    if (aprobadoVigente() && !st.vinculado && typeof _guiaId !== "undefined" && _guiaId) {
      st.vinculado = true;
      fetch("/api/clip/vincular", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pinpad_request_id: st.rid, guia_id: _guiaId }) }).catch(() => {});
      msg(`✓ Cobro aprobado ${dinero(st.monto)} · Aut. ${st.aut} · guía generada.`, "ok");
      ultimaAut = st.aut; cerrada = true;
      st = null; guardar();
      const c = $("confirmacion"); if (c) c.readOnly = false;
    }
  }

  /* ── Cobrar ───────────────────────────────────────────────────────────── */
  async function cobrar() {
    if (cobrando || (st && st.estado === "pendiente")) return;
    const t = total();
    if (!(t > 0)) { alert("Selecciona una tarifa antes de cobrar."); return; }
    if (aprobadoVigente() && Math.abs(st.monto - t) < 0.01 && st.clave === clave()) { return; }
    if (!confirm(`¿Enviar el cobro de ${dinero(t)} MXN a la terminal Clip?`)) return;
    cobrando = true; refrescar();
    msg("Enviando cobro a la terminal…", "");
    try {
      const r = await fetch("/api/clip/cobrar", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ monto: t }) });
      const d = await r.json();
      if (!d.ok) throw new Error(d.error || "No se pudo enviar el cobro.");
      st = { rid: d.pinpad_request_id, monto: t, clave: clave(), estado: "pendiente", aut: "", ts: Date.now(), vivo: true };
      guardar(); fallos = 0;
      msg("Cobro enviado. Pide al cliente que pase o inserte su tarjeta en la terminal.", "");
      sondear();
    } catch (e) {
      msg("✗ " + e.message + " — puedes marcar «Cobrar manualmente» para seguir sin terminal.", "err");
    } finally { cobrando = false; refrescar(); }
  }

  function sondear() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!st || st.estado !== "pendiente") return;
      try {
        const r = await fetch("/api/clip/estado/" + encodeURIComponent(st.rid));
        const d = await r.json();
        if (r.status === 404) { st = null; guardar(); msg("", ""); refrescar(); return; }
        if (!d.ok) throw new Error(d.error || "Sin respuesta de Clip");
        fallos = 0;
        if (d.estado === "aprobado") return aprobar(d);
        if (d.estado === "rechazado" || d.estado === "cancelado") {
          const motivo = d.motivo ? ` (${d.motivo})` : "";
          msg(d.estado === "rechazado" ? `✗ Pago rechazado${motivo}. Puedes volver a intentar.` : "Cobro cancelado.", "err");
          st = null; guardar(); refrescar(); return;
        }
        msg(d.estado === "en_proceso" ? "El cliente está pagando en la terminal…" : "Esperando a que el cliente pague en la terminal…", "");
      } catch (e) {
        if (++fallos >= 5) msg("Sin respuesta del servidor o de Clip. Revisa la conexión y confirma en la terminal si el cobro se hizo.", "warn");
      }
      if (Date.now() - st.ts > ESPERA_MAX_MS) {
        msg("Pasó mucho tiempo sin respuesta. Verifica en la terminal; puedes cancelar el cobro e intentar de nuevo.", "warn");
        return;
      }
      sondear();
    }, 2000);
  }

  function aprobar(d) {
    const vivo = !!st.vivo;               // true = se cobró en esta misma pantalla (no es una reanudación tras recargar)
    st.estado = "aprobado"; st.aut = d.autorizacion || ""; if (vivo) st.ts = Date.now(); guardar();
    const c = $("confirmacion");
    if (c) { c.value = st.aut; c.readOnly = true; }
    msg(`✓ Cobro aprobado ${dinero(st.monto)} · Aut. ${st.aut}`, "ok");
    refrescar();
    // Cobrar primero, guía después: se genera sola, solo si el total sigue siendo el mismo
    if (vivo && Math.abs(st.monto - total()) < 0.01 && st.clave === clave() && !(typeof _guiaId !== "undefined" && _guiaId)) {
      msg(`✓ Cobro aprobado ${dinero(st.monto)} · Aut. ${st.aut} — generando la guía…`, "ok");
      try { generarGuia(); } catch (e) {}
    } else if (!vivo) {
      msg(`✓ Había un cobro aprobado de ${dinero(st.monto)} (aut. ${st.aut}) sin guía. Cotiza con los mismos datos y genera la guía: no se cobra de nuevo.`, "warn");
    }
  }

  async function cancelar() {
    if (!st || st.estado !== "pendiente") return;
    try {
      const r = await fetch("/api/clip/cancelar/" + encodeURIComponent(st.rid), { method: "POST" });
      const d = await r.json();
      if (!d.ok) { alert(d.error || "No se pudo cancelar."); return; }
      clearTimeout(timer); st = null; guardar();
      msg("Cobro cancelado.", "");
    } catch (e) { alert("No se pudo cancelar: " + e.message); }
    refrescar();
  }

  /* ── Candado: no generar guía con tarjeta sin cobro aprobado ──────────── */
  if (typeof generarGuia === "function") {
    const _gen = generarGuia;
    generarGuia = function () {
      if (activo && esTarjeta() && !manual()) {
        const t = total();
        if (st && st.estado === "pendiente") { alert("El cobro sigue en proceso en la terminal. Espera la aprobación."); return; }
        if (!aprobadoVigente()) { alert("Primero cobra en la terminal Clip, o marca «Cobrar manualmente»."); return; }
        if (Math.abs(st.monto - t) >= 0.01) {
          alert(`El total cambió: se cobró ${dinero(st.monto)} y ahora son ${dinero(t)}. Cobra de nuevo o ajusta el total.`); return;
        }
        if (st.clave !== clave()) { alert("Los datos del destinatario cambiaron después del cobro. Cobra de nuevo."); return; }
        const c = $("confirmacion"); if (c) c.value = st.aut;
      }
      return _gen.apply(this, arguments);
    };
  }
  if (typeof nuevaGuia === "function") {
    const _nueva = nuevaGuia;
    nuevaGuia = function () {
      try {
        return _nueva.apply(this, arguments);
      } finally {
        const c = $("confirmacion");
        if (c && ultimaAut && c.value === ultimaAut) { c.value = ""; }
        if (c) c.readOnly = false;
        ultimaAut = ""; cerrada = false; msg("", "");
      }
    };
  }

  /* ── Arranque ─────────────────────────────────────────────────────────── */
  document.addEventListener("DOMContentLoaded", async function () {
    try {
      const r = await fetch("/api/clip/config"); const d = await r.json();
      activo = !!(d && d.ok && d.activo);
    } catch (e) { activo = false; }
    if (!activo) return;
    $("btn-clip-cobrar")?.addEventListener("click", cobrar);
    $("btn-clip-cancelar")?.addEventListener("click", cancelar);
    $("clip-manual")?.addEventListener("change", () => { if (manual()) msg("Modo manual: cobra en la terminal y captura el N. de aprobación.", "warn"); else msg("", ""); refrescar(); });
    // Reanudar un cobro que quedó en curso si se recargó la página
    const guardado = leer();
    if (guardado) {
      st = guardado; st.vivo = false;
      if (st.estado === "pendiente") { msg("Retomando el cobro que estaba en la terminal…", ""); sondear(); }
      else if (aprobadoVigente()) { const c = $("confirmacion"); if (c) { c.value = st.aut; c.readOnly = true; } aprobar({ autorizacion: st.aut }); }
      else { st = null; guardar(); }
    }
    refrescar(); setInterval(refrescar, 600);
  });
})();
