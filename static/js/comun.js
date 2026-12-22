/* RUTA VE — utilidades comunes (se carga en todas las páginas) */
(function () {
  'use strict';

  /** Crea un elemento. Los hijos de texto van como nodos de texto, nunca como HTML. */
  function h(etiqueta, atributos) {
    var el = document.createElement(etiqueta);
    if (atributos) {
      Object.keys(atributos).forEach(function (k) {
        var v = atributos[k];
        if (v === null || v === undefined || v === false) return;
        if (k === 'class') el.className = v;
        else if (k === 'style' && typeof v === 'object') Object.keys(v).forEach(function (p) { el.style.setProperty(p, v[p]); });
        else if (k.slice(0, 2) === 'on' && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : v);
      });
    }
    for (var i = 2; i < arguments.length; i++) {
      var hijo = arguments[i];
      if (hijo === null || hijo === undefined || hijo === false) continue;
      el.appendChild(typeof hijo === 'object' ? hijo : document.createTextNode(String(hijo)));
    }
    return el;
  }

  /** Texto legible sobre un color de fondo (misma regla que el servidor). */
  function contraste(color) {
    var m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(color || '');
    if (!m) return '#ffffff';
    var lum = (0.299 * parseInt(m[1], 16) + 0.587 * parseInt(m[2], 16) + 0.114 * parseInt(m[3], 16)) / 255;
    return lum > 0.6 ? '#12222b' : '#ffffff';
  }

  function ficha(ruta) {
    var el = h('span', { 'class': 'ficha' }, ruta.codigo);
    el.style.setProperty('--c', ruta.color);
    el.style.setProperty('--t', contraste(ruta.color));
    return el;
  }

  function metros(m) {
    return m >= 1000 ? (m / 1000).toFixed(1).replace('.', ',') + ' km' : Math.round(m) + ' m';
  }

  function datos(id) {
    var nodo = document.getElementById(id);
    if (!nodo) return null;
    try { return JSON.parse(nodo.textContent); } catch (e) { return null; }
  }

  /** Mapa Leaflet con teselas de OpenStreetMap. */
 function crearMapa(contenedor, centro, opciones) {
  var mapa = L.map(contenedor, Object.assign({ zoomControl: true }, opciones || {}))
    .setView([centro.lat, centro.lon], centro.zoom || 13);
  L.tileLayer('/tiles/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
  }).addTo(mapa);
  return mapa;
}

  window.RV = { h: h, contraste: contraste, ficha: ficha, metros: metros, datos: datos, crearMapa: crearMapa };

  // --- Confirmaciones en formularios con data-confirmar ---
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (f.matches && f.matches('form[data-confirmar]') && !window.confirm(f.getAttribute('data-confirmar'))) {
      e.preventDefault();
    }
    // Al salir, el service worker olvida las páginas guardadas con la sesión.
    if (f.matches && f.matches('form[data-salir]') && navigator.serviceWorker && navigator.serviceWorker.controller) {
      navigator.serviceWorker.controller.postMessage('limpiar');
    }
  });

  // --- Service worker (PWA) ---
  if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost' || location.hostname === '127.0.0.1')) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('/sw.js').catch(function () { /* sin PWA, el sitio sigue funcionando */ });
    });
  }

  // --- Valoración de satisfacción ---
  var caja = document.getElementById('valorar');
  if (caja) {
    var puntuacion = 0;
    var botones = caja.querySelectorAll('[data-valor]');
    var extra = document.getElementById('valorar-extra');
    var estado = document.getElementById('valorar-estado');
    Array.prototype.forEach.call(botones, function (b) {
      b.addEventListener('click', function () {
        puntuacion = parseInt(b.getAttribute('data-valor'), 10);
        Array.prototype.forEach.call(botones, function (o) { o.setAttribute('aria-pressed', o === b ? 'true' : 'false'); });
        extra.hidden = false;
      });
    });
    document.getElementById('valorar-enviar').addEventListener('click', function () {
      var boton = this;
      boton.disabled = true;
      fetch('/api/valoracion', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ puntuacion: puntuacion, comentario: document.getElementById('valorar-texto').value })
      }).then(function (r) { return r.json(); }).then(function (j) {
        if (j.ok) {
          extra.hidden = true;
          caja.querySelector('.estrellas').hidden = true;
          caja.querySelector('.extremos').hidden = true;
          estado.textContent = 'Gracias por tu valoración.';
        } else { estado.textContent = j.error || 'No se pudo enviar. Inténtalo de nuevo.'; boton.disabled = false; }
      }).catch(function () { estado.textContent = 'Sin conexión: inténtalo de nuevo más tarde.'; boton.disabled = false; });
    });
  }

  // --- Reportar: adjuntar ubicación ---
  var ubicar = document.getElementById('rep-ubicar');
  if (ubicar) {
    ubicar.addEventListener('click', function () {
      var est = document.getElementById('rep-estado');
      if (!navigator.geolocation) { est.textContent = 'Tu navegador no permite obtener la ubicación.'; return; }
      est.textContent = 'Buscando tu ubicación…';
      navigator.geolocation.getCurrentPosition(function (p) {
        document.getElementById('rep-lat').value = p.coords.latitude.toFixed(6);
        document.getElementById('rep-lon').value = p.coords.longitude.toFixed(6);
        est.textContent = 'Ubicación adjuntada (±' + Math.round(p.coords.accuracy) + ' m).';
      }, function () {
        est.textContent = 'No pudimos obtener tu ubicación. Puedes enviar el reporte sin ella.';
      }, { enableHighAccuracy: true, timeout: 10000 });
    });
  }
})();
