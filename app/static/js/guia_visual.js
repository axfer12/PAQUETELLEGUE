/* ============================================================
   guia_visual.js — SOLO VISUAL (no cambia ninguna función)
   Lee valores del formulario de Nueva Guía y los muestra en el
   resumen de ruta, en la caja ilustrada y en las etiquetas de
   tarifas. Nunca escribe en los campos ni llama funciones del
   sistema. Si algo falla, se ignora y la pantalla sigue igual.
   ============================================================ */
(function () {
  function $(id) { return document.getElementById(id); }
  function val(id) { var e = $(id); return e ? String(e.value || "").trim() : ""; }
  function txt(id, t) { var e = $(id); if (e && e.textContent !== t) e.textContent = t; }

  function actualizarResumen() {
    try {
      txt("rh-origen", val("r_ciudad") || "—");
      var d = val("d_ciudad");
      if (d && val("d_pais") && val("d_pais") !== "MX") d += ", " + val("d_pais");
      txt("rh-destino", d || "—");

      var cobrar = $("vol-cobrar");
      var p = cobrar ? cobrar.textContent.trim() : "";
      if (!p || p === "—") { var pr = parseFloat(val("peso")); p = pr > 0 ? pr.toFixed(2) + " kg" : "—"; }
      txt("rh-peso", p);

      var v = parseFloat(val("valor_declarado"));
      txt("rh-valor", v > 0 ? "$" + v.toLocaleString("es-MX", { maximumFractionDigits: 2 }) + " " + (val("moneda_valor") || "MXN") : "—");

      var sel = document.querySelector("#rates-container .rate-item.selected .rate-dias");
      txt("rh-dias", sel && sel.textContent.trim() ? sel.textContent.trim() : "—");

      txt("pk-alto", val("alto") ? val("alto") + " cm" : "—");
      txt("pk-ancho", val("ancho") ? val("ancho") + " cm" : "—");
      txt("pk-largo", val("largo") ? val("largo") + " cm" : "—");
    } catch (e) { /* visual solamente */ }
  }

  function etiquetarTarifas() {
    try {
      var cont = $("rates-container");
      if (!cont) return;
      var items = Array.prototype.slice.call(cont.querySelectorAll(".rate-item"));
      if (items.length < 2) return;
      var datos = items.map(function (el) {
        var precio = parseFloat(((el.querySelector(".rate-precio") || {}).textContent || "").replace(/[^0-9.]/g, ""));
        var dias = el.querySelectorAll(".rate-dias")[0];
        var m = dias ? dias.textContent.match(/\d+/) : null;
        return { el: el, precio: isNaN(precio) ? Infinity : precio, dias: m ? parseInt(m[0], 10) : Infinity };
      });
      var minP = Math.min.apply(null, datos.map(function (x) { return x.precio; }));
      var minD = Math.min.apply(null, datos.map(function (x) { return x.dias; }));
      datos.forEach(function (x) {
        if (x.el.getAttribute("data-etq")) return;
        x.el.setAttribute("data-etq", "1");
        var tags = [];
        if (x.precio === minP && minP !== Infinity) tags.push(["Más barata", "t-green"]);
        if (x.dias === minD && minD !== Infinity) tags.push(["Más rápida", "t-blue"]);
        if (!tags.length) return;
        var wrap = document.createElement("div");
        tags.forEach(function (t) {
          var s = document.createElement("span");
          s.className = "rate-tag " + t[1];
          s.textContent = t[0];
          s.style.marginRight = "6px";
          wrap.appendChild(s);
        });
        x.el.appendChild(wrap);
      });
    } catch (e) { /* visual solamente */ }
  }


  /* ---- Logos de paqueterías (solo visual) ----
     Busca el nombre de la paquetería en cada tarifa y muestra su logo
     desde /static/img/carriers/. Si el archivo no existe, no se muestra
     nada y la tarifa queda exactamente como antes. */
  var LOGOS = [
    ["ESTAFETA", "estafeta"], ["J&T", "jt"], ["JT ", "jt"], ["FEDEX", "fedex"],
    ["DHL", "dhl"], ["PAQUETEXPRESS", "paquetexpress"], ["PAQUETE EXPRESS", "paquetexpress"],
    ["UPS", "ups"], ["AFIMEX", "afimex"], ["IMILE", "imile"], ["SENDEX", "sendex"], ["99", "99minutos"]
  ];
  function logoDe(nombre) {
    var u = (" " + String(nombre || "").toUpperCase() + " ");
    for (var i = 0; i < LOGOS.length; i++) {
      if (u.indexOf(LOGOS[i][0]) !== -1) return LOGOS[i][1];
    }
    return "";
  }
  function ponerLogos(cont) {
    try {
      if (!cont) return;
      var items = cont.querySelectorAll(".rate-item");
      Array.prototype.forEach.call(items, function (el) {
        if (el.getAttribute("data-logo")) return;
        el.setAttribute("data-logo", "1");
        var c = el.querySelector(".rate-carrier");
        var f = c ? logoDe(c.textContent) : "";
        if (!f) return;
        var wrap = document.createElement("span");
        wrap.className = "rate-logo";
        var img = document.createElement("img");
        img.alt = c.textContent.replace(/\(.*?\)/g, "").trim();
        img.onload = function () { wrap.style.display = "inline-flex"; };
        img.onerror = function () { if (wrap.parentNode) wrap.parentNode.removeChild(wrap); };
        wrap.style.display = "none";
        wrap.appendChild(img);
        c.parentNode.insertBefore(wrap, c);
        img.src = "/static/img/carriers/" + f + ".png";
      });
    } catch (e) { /* visual solamente */ }
  }

  document.addEventListener("DOMContentLoaded", function () {
    actualizarResumen();
    setInterval(actualizarResumen, 500);
    var cont = $("rates-container");
    if (cont && window.MutationObserver) {
      new MutationObserver(etiquetarTarifas).observe(cont, { childList: true });
      new MutationObserver(function () { ponerLogos(cont); }).observe(cont, { childList: true });
    }
    var info = $("rate-seleccionado-info");
    if (info && window.MutationObserver) {
      new MutationObserver(function () { ponerLogos(info); }).observe(info, { childList: true });
    }
  });
})();
