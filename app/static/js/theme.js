// PAQUETELLEGUE — modo oscuro / claro (se guarda en este navegador)
(function () {
  var root = document.documentElement;
  try {
    var t = localStorage.getItem('pl-theme');
    if (t === 'light' || t === 'dark') root.setAttribute('data-theme', t);
  } catch (e) {}
  window.toggleTheme = function () {
    var next = root.getAttribute('data-theme') === 'light' ? 'dark' : 'light';
    root.setAttribute('data-theme', next);
    try { localStorage.setItem('pl-theme', next); } catch (e) {}
  };
})();
