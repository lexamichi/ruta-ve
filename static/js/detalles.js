/* RUTA VE — detalles de interfaz comunes a todas las páginas.
   Todo es una mejora: sin JavaScript, los formularios y enlaces siguen funcionando. */
(function () {
  'use strict';
  var h = window.RV && window.RV.h;
  if (!h) return;

  var OJO = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
  var OJO_TACHADO = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3l18 18"/><path d="M10.6 6.1A10.7 10.7 0 0 1 12 6c6.4 0 10 6 10 6a17 17 0 0 1-3.2 3.9M6.6 6.6A17 17 0 0 0 2 12s3.6 6 10 6a10 10 0 0 0 4.2-.9"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>';
  var EQUIS = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';

  function icono(svg) { var s = h('span', { 'class': 'icono-svg', 'aria-hidden': 'true' }); s.innerHTML = svg; return s; }

  // ---------- Contraseñas: UN botón por formulario para verlas y UN aviso de Bloq Mayús ----------
  var formsClave = [];
  document.querySelectorAll('input[type="password"]').forEach(function (c) {
    var f = c.form; if (f && formsClave.indexOf(f) < 0) formsClave.push(f);
  });
  formsClave.forEach(function (f) {
    var campos = Array.prototype.slice.call(f.querySelectorAll('input[type="password"]'));
    var primero = campos[0];
    var envoltura = h('span', { 'class': 'campo-clave' });
    primero.parentNode.insertBefore(envoltura, primero);
    envoltura.appendChild(primero);
    var plural = campos.length > 1;
    var txtMostrar = plural ? 'Mostrar contraseñas' : 'Mostrar contraseña';
    var txtOcultar = plural ? 'Ocultar contraseñas' : 'Ocultar contraseña';
    var ver = h('button', { type: 'button', 'class': 'ver-clave', 'aria-label': txtMostrar, 'aria-pressed': 'false', title: txtMostrar });
    ver.appendChild(icono(OJO));
    ver.addEventListener('click', function () {
      var visible = primero.type === 'password';
      campos.forEach(function (c) { c.type = visible ? 'text' : 'password'; });
      ver.setAttribute('aria-pressed', visible ? 'true' : 'false');
      var texto = visible ? txtOcultar : txtMostrar;
      ver.setAttribute('aria-label', texto); ver.title = texto;
      ver.textContent = ''; ver.appendChild(icono(visible ? OJO_TACHADO : OJO));
      primero.focus();
    });
    envoltura.appendChild(ver);

    var mayus = h('small', { 'class': 'aviso-mayus', role: 'status' }, 'Bloq Mayús está activado');
    mayus.hidden = true; mayus.style.display = 'none';
    var ultimo = campos[campos.length - 1].closest('.campo') || campos[campos.length - 1];
    ultimo.parentNode.insertBefore(mayus, ultimo.nextSibling);
    function poner(activo) { mayus.hidden = !activo; mayus.style.display = activo ? 'block' : 'none'; }
    function revisar(e) {
      if (!e.getModifierState) return;
      // Al pulsar la propia tecla Bloq Mayús, el estado correcto se lee al soltarla.
      if (e.key === 'CapsLock') { if (e.type === 'keyup') poner(e.getModifierState('CapsLock')); return; }
      poner(e.getModifierState('CapsLock'));
    }
    campos.forEach(function (c) {
      c.addEventListener('keydown', revisar); c.addEventListener('keyup', revisar);
      c.addEventListener('blur', function () { setTimeout(function () { if (!campos.some(function (x) { return x === document.activeElement; })) poner(false); }, 0); });
    });
  });

  // ---------- Registro y cambio de clave: ayudas en vivo ----------
  document.querySelectorAll('form').forEach(function (f) {
    var nueva = f.querySelector('input[autocomplete="new-password"][name="clave"], input[name="nueva"]');
    var repetir = f.querySelector('input[name="repetir"]');
    if (!nueva || !repetir) return;
    var estado = h('small', { 'class': 'ayuda-clave', role: 'status', 'aria-live': 'polite' });
    repetir.closest('.campo').appendChild(estado);
    var minimo = parseInt(nueva.getAttribute('minlength') || '8', 10);
    function actualizar() {
      if (!repetir.value && !nueva.value) { estado.textContent = ''; return; }
      if (nueva.value.length < minimo) { estado.textContent = 'Faltan ' + (minimo - nueva.value.length) + ' caracteres para llegar al mínimo.'; estado.className = 'ayuda-clave'; return; }
      if (!repetir.value) { estado.textContent = 'Largo suficiente. Repítela para confirmar.'; estado.className = 'ayuda-clave'; return; }
      var igual = nueva.value === repetir.value;
      estado.textContent = igual ? 'Las contraseñas coinciden.' : 'Las contraseñas no coinciden.';
      estado.className = 'ayuda-clave ' + (igual ? 'ok' : 'mal');
    }
    nueva.addEventListener('input', actualizar); repetir.addEventListener('input', actualizar);
  });

  // ---------- Evitar envíos dobles ----------
  document.querySelectorAll('form[method="post"], form[method="POST"]').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      if (e.defaultPrevented) return;
      if (f.hasAttribute('data-confirmar') && false) return;
      var boton = e.submitter || f.querySelector('button[type="submit"], button:not([type])');
      if (!boton || boton.hasAttribute('data-sin-bloqueo')) return;
      setTimeout(function () {
        var original = boton.textContent;
        boton.setAttribute('data-original', original);
        boton.disabled = true; boton.setAttribute('aria-busy', 'true');
        if (!boton.classList.contains('enlace') && boton.textContent.length < 40) boton.textContent = 'Enviando…';
      }, 0);
    });
  });
  window.addEventListener('pageshow', function () {   // al volver con "Atrás" los botones deben estar vivos
    document.querySelectorAll('button[aria-busy="true"]').forEach(function (b) {
      b.disabled = false; b.removeAttribute('aria-busy');
      if (b.getAttribute('data-original')) b.textContent = b.getAttribute('data-original');
    });
  });

  // ---------- Mensajes: cerrar y desvanecer ----------
  document.querySelectorAll('.mensajes .mensaje').forEach(function (m) {
    var cierra = h('button', { type: 'button', 'class': 'cerrar-mensaje', 'aria-label': 'Cerrar aviso', title: 'Cerrar' });
    cierra.appendChild(icono(EQUIS));
    cierra.addEventListener('click', function () { m.remove(); });
    m.appendChild(cierra);
    if (m.classList.contains('ok')) setTimeout(function () { if (m.parentNode) m.remove(); }, 7000);
  });

  // ---------- Botón X de las pantallas de entrada (y Escape) ----------
  var salida = document.querySelector('a[data-cerrar]');
  if (salida) {
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !e.defaultPrevented) { window.location.href = salida.href; }
    });
  }

  // ---------- Entradas con botón para borrar el texto ----------
  document.querySelectorAll('input[data-limpiable]').forEach(function (campo) {
    var envoltura = h('span', { 'class': 'campo-limpiable' });
    campo.parentNode.insertBefore(envoltura, campo);
    envoltura.appendChild(campo);
    var x = h('button', { type: 'button', 'class': 'limpiar', 'aria-label': 'Borrar texto', title: 'Borrar', hidden: true });
    x.appendChild(icono(EQUIS));
    function mostrar() { x.hidden = !campo.value; }
    x.addEventListener('click', function () {
      campo.value = ''; mostrar(); campo.dispatchEvent(new Event('input', { bubbles: true })); campo.dispatchEvent(new Event('change', { bubbles: true })); campo.focus();
    });
    campo.addEventListener('input', mostrar); campo.addEventListener('change', mostrar);
    envoltura.appendChild(x); mostrar();
    setInterval(mostrar, 700);   // otros scripts rellenan el campo sin disparar eventos
  });

  // ---------- Filtro de listas en vivo ----------
  document.querySelectorAll('input[data-filtrar]').forEach(function (campo) {
    var items = Array.prototype.slice.call(document.querySelectorAll(campo.getAttribute('data-filtrar')));
    var vacio = document.getElementById(campo.getAttribute('data-vacio') || '');
    function quitarTildes(t) { return t.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }
    campo.addEventListener('input', function () {
      var q = quitarTildes(campo.value.trim()), visibles = 0;
      items.forEach(function (li) { var ok = !q || quitarTildes(li.textContent).indexOf(q) !== -1; li.hidden = !ok; if (ok) visibles++; });
      if (vacio) vacio.hidden = visibles !== 0;
    });
  });

  // ---------- Aviso de conexión ----------
  var banda = h('div', { 'class': 'banda-conexion', role: 'status', 'aria-live': 'polite', hidden: true }, 'Sin conexión: verás los datos que se guardaron la última vez.');
  document.body.appendChild(banda);
  function conexion() { banda.hidden = navigator.onLine !== false; }
  window.addEventListener('online', conexion); window.addEventListener('offline', conexion); conexion();

  // ---------- Instalar la app (PWA) ----------
  var instalar = null, botonInstalar = document.getElementById('instalar-app');
  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault(); instalar = e;
    if (botonInstalar) botonInstalar.hidden = false;
  });
  if (botonInstalar) botonInstalar.addEventListener('click', function () {
    if (!instalar) return;
    instalar.prompt();
    instalar.userChoice.then(function () { instalar = null; botonInstalar.hidden = true; });
  });
  window.addEventListener('appinstalled', function () { if (botonInstalar) botonInstalar.hidden = true; });

  // ---------- Botón "Atrás" en páginas de error ----------
  document.querySelectorAll('[data-atras]').forEach(function (b) {
    if (window.history.length > 1) b.hidden = false;
    b.addEventListener('click', function () { window.history.back(); });
  });
})();
