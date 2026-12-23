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

  /** Aclara un color demasiado oscuro para que se vea sobre el mapa oscuro. */
  function paraMapa(color) {
    var m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(color || '');
    if (!m) return '#ffb81c';
    var c = [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
    for (var i = 0; i < 6; i++) {
      var lum = (0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]) / 255;
      if (lum >= 0.42) break;
      c = c.map(function (v) { return Math.round(v + (255 - v) * 0.22); });
    }
    return '#' + c.map(function (v) { return ('0' + v.toString(16)).slice(-2); }).join('');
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

  /* Proveedores de teselas, en orden de preferencia. Si uno falla de forma sostenida
     (bloqueo, red, límite), el mapa pasa solo al siguiente. */
  var PROVEEDORES = [
    { id: 'oscuro', nombre: 'Oscuro',
      url: 'https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png',
      opciones: { subdomains: 'abcd', maxZoom: 19, detectRetina: false },
      atribucion: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · © <a href="https://carto.com/attributions">CARTO</a>' },
    { id: 'calles', nombre: 'Calles',
      url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
      opciones: { maxZoom: 19 },
      atribucion: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' },
    { id: 'local', nombre: 'Calles (respaldo)', oculto: true,
      url: '/tiles/{z}/{x}/{y}.png',
      opciones: { maxZoom: 19 },
      atribucion: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' }
  ];

  function leerPreferencia() { try { return localStorage.getItem('rv-mapa'); } catch (e) { return null; } }
  function guardarPreferencia(v) { try { localStorage.setItem('rv-mapa', v); } catch (e) { /* sin almacenamiento */ } }

  /** Mapa Leaflet. Opciones de Leaflet en `opciones`; `opciones.selector === false` oculta el cambio de capa. */
  function crearMapa(contenedor, centro, opciones) {
    opciones = Object.assign({}, opciones || {});
    var conSelector = opciones.selector !== false;
    delete opciones.selector;
    var mapa = L.map(contenedor, Object.assign({
      zoomControl: true, preferCanvas: true, minZoom: 9, maxZoom: 19, zoomSnap: 0.5, zoomDelta: 0.5, wheelPxPerZoomLevel: 90
    }, opciones)).setView([centro.lat, centro.lon], centro.zoom || 13);

    var actual = null, capa = null, errores = 0, aciertos = 0;
    var visibles = PROVEEDORES.filter(function (q) { return !q.oculto; });

    function usar(id, recordar) {
      var prov = PROVEEDORES.filter(function (q) { return q.id === id; })[0] || PROVEEDORES[0];
      if (capa) mapa.removeLayer(capa);
      errores = 0; aciertos = 0; actual = prov;
      capa = L.tileLayer(prov.url, Object.assign({
        attribution: prov.atribucion, keepBuffer: 4, updateWhenIdle: false, updateWhenZooming: false, updateInterval: 120,
        crossOrigin: false, className: 'teselas-' + prov.id
      }, prov.opciones)).addTo(mapa);
      capa.on('tileload', function () { aciertos++; });
      capa.on('tileerror', function () {
        errores++;
        // Con 6 errores y casi ningún acierto, este proveedor no sirve en esta red: se pasa al siguiente.
        if (errores >= 6 && aciertos < 2) {
          var k = PROVEEDORES.indexOf(actual);
          if (k >= 0 && k < PROVEEDORES.length - 1) usar(PROVEEDORES[k + 1].id, false);
        }
      });
      if (recordar) guardarPreferencia(prov.id);
      var botones = contenedor.querySelectorAll('.rv-capas button');
      Array.prototype.forEach.call(botones, function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-capa') === prov.id ? 'true' : 'false'); });
    }

    if (conSelector) {
      var Control = L.Control.extend({
        options: { position: 'topright' },
        onAdd: function () {
          var caja = h('div', { 'class': 'rv-capas leaflet-bar', role: 'group', 'aria-label': 'Estilo del mapa' });
          visibles.forEach(function (q) {
            caja.appendChild(h('button', { type: 'button', 'data-capa': q.id, 'aria-pressed': 'false', onclick: function () { usar(q.id, true); } }, q.nombre));
          });
          L.DomEvent.disableClickPropagation(caja);
          return caja;
        }
      });
      new Control().addTo(mapa);
    }
    var pref = leerPreferencia();
    usar(visibles.some(function (q) { return q.id === pref; }) ? pref : 'oscuro', false);
    return mapa;
  }

  /** Distancia en metros entre dos puntos (haversine). */
  function distancia(a1, o1, a2, o2) {
    var R = 6371000, rad = Math.PI / 180;
    var da = (a2 - a1) * rad, dn = (o2 - o1) * rad;
    var x = Math.sin(da / 2) * Math.sin(da / 2) + Math.cos(a1 * rad) * Math.cos(a2 * rad) * Math.sin(dn / 2) * Math.sin(dn / 2);
    return 2 * R * Math.asin(Math.sqrt(x));
  }

  /** Caja "Buscar lugar o dirección" (Nominatim/OpenStreetMap). `alElegir(lat, lon, nombre)` recibe el resultado. */
  function buscador(contenedor, centro, alElegir) {
    var entrada = h('input', { type: 'search', placeholder: 'Buscar calle, lugar o dirección…', 'aria-label': 'Buscar calle, lugar o dirección', autocomplete: 'off', maxlength: '120' });
    var boton = h('button', { type: 'button', 'class': 'boton boton-sec' }, 'Buscar');
    var estado = h('p', { 'class': 'pequeno suave', role: 'status', style: { margin: '.35rem 0 0' } });
    var lista = h('ul', { 'class': 'resultados-busqueda' });
    function buscar() {
      var q = entrada.value.trim();
      if (q.length < 3) { estado.textContent = 'Escribe al menos 3 letras.'; return; }
      lista.textContent = ''; estado.textContent = 'Buscando…'; boton.disabled = true;
      var d = 0.6, caja = [centro.lon - d, centro.lat + d, centro.lon + d, centro.lat - d].join(',');
      fetch('https://nominatim.openstreetmap.org/search?format=jsonv2&limit=6&countrycodes=ve&bounded=1&accept-language=es&viewbox=' + caja + '&q=' + encodeURIComponent(q))
        .then(function (r) { if (!r.ok) throw new Error('http'); return r.json(); })
        .then(function (res) {
          boton.disabled = false;
          if (!res.length) { estado.textContent = 'Sin resultados cerca de Barquisimeto. Prueba con otro nombre o toca el mapa.'; return; }
          estado.textContent = res.length + ' resultado' + (res.length > 1 ? 's' : '') + ':';
          res.forEach(function (r) {
            var li = h('li', null, h('button', { type: 'button', onclick: function () {
              lista.textContent = ''; estado.textContent = '';
              alElegir(parseFloat(r.lat), parseFloat(r.lon), r.display_name);
            } }, r.display_name));
            lista.appendChild(li);
          });
        })
        .catch(function () { boton.disabled = false; estado.textContent = 'No se pudo buscar ahora. Toca el mapa para ubicar el punto.'; });
    }
    // Un div y no un form: este buscador va dentro de otros formularios y no se pueden anidar.
    var forma = h('div', { 'class': 'buscador', role: 'search' }, h('div', { 'class': 'editor-agregar' }, entrada, boton));
    boton.addEventListener('click', buscar);
    entrada.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); buscar(); } });
    contenedor.appendChild(forma); contenedor.appendChild(estado); contenedor.appendChild(lista);
  }

  window.RV = { distancia: distancia, buscador: buscador, h: h, contraste: contraste, paraMapa: paraMapa, ficha: ficha, metros: metros, datos: datos, crearMapa: crearMapa };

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
