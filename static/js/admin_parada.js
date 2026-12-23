/* RUTA VE — administración: ubicar y revisar paradas en el mapa */
(function () {
  'use strict';
  var RV = window.RV, h = RV.h, D = RV.datos('datos-paradas');
  var cont = document.getElementById('mapa-parada');
  if (!D || !cont || typeof L === 'undefined') return;

  var lat = document.getElementById('p-lat'), lon = document.getElementById('p-lon');
  var cerca = document.getElementById('p-cerca');
  var centro = D.editar ? { lat: D.editar.lat, lon: D.editar.lon, zoom: 17 } : D.centro;
  var mapa = RV.crearMapa(cont, centro);
  var marcador = null, porId = {};

  // --- Todas las paradas, con color según su estado ---
  function estilo(p) {
    if (!p.activa) return { color: '#0b1117', weight: 1.5, fillColor: '#6b7a8a', fillOpacity: 0.9, radius: 5 };
    if (p.verificada) return { color: '#0b1117', weight: 1.5, fillColor: '#62d9a0', fillOpacity: 1, radius: 6 };
    return { color: '#0b1117', weight: 1.5, fillColor: '#ffb81c', fillOpacity: 1, radius: 6 };
  }
  D.puntos.forEach(function (p) {
    if (D.editar && p.id === D.editar.id) return;
    var m = L.circleMarker([p.lat, p.lon], estilo(p)).addTo(mapa);
    m.bindTooltip(p.nombre);
    var detalle = h('div', null,
      h('b', null, p.nombre),
      h('div', { 'class': 'pequeno' }, p.rutas.length ? 'Rutas: ' + p.rutas.join(', ') : 'Ninguna ruta pasa por aquí'),
      h('a', { href: '/admin/paradas?editar=' + p.id }, 'Editar esta parada'));
    m.bindPopup(detalle);
    porId[p.id] = m;
  });

  // --- Marcador de la parada que se crea o edita ---
  function escribir(a, o) { lat.value = a.toFixed(6); lon.value = o.toFixed(6); avisarCercania(a, o); }

  function poner(a, o, centrar) {
    if (!marcador) {
      marcador = L.marker([a, o], { draggable: true, zIndexOffset: 1000 }).addTo(mapa);
      marcador.on('dragend', function () { var p = marcador.getLatLng(); escribir(p.lat, p.lng); });
    } else marcador.setLatLng([a, o]);
    escribir(a, o);
    if (centrar) mapa.setView([a, o], Math.max(mapa.getZoom(), 17));
  }

  function avisarCercania(a, o) {
    var mejor = null, d = Infinity;
    D.puntos.forEach(function (p) {
      if (D.editar && p.id === D.editar.id) return;
      var x = RV.distancia(a, o, p.lat, p.lon);
      if (x < d) { d = x; mejor = p; }
    });
    cerca.className = 'aviso-cerca';
    if (mejor && d <= 15) {
      cerca.classList.add('peligro');
      cerca.textContent = 'Muy cerca de «' + mejor.nombre + '» (' + Math.round(d) + ' m). ¿Es la misma parada?';
    } else if (mejor && d <= 60) {
      cerca.textContent = 'La parada más cercana es «' + mejor.nombre + '», a ' + Math.round(d) + ' m.';
    } else cerca.textContent = '';
  }

  mapa.on('click', function (e) { poner(e.latlng.lat, e.latlng.lng, false); });

  function desdeCampos() {
    var a = parseFloat(lat.value.replace(',', '.')), o = parseFloat(lon.value.replace(',', '.'));
    if (isFinite(a) && isFinite(o) && Math.abs(a) <= 90 && Math.abs(o) <= 180) poner(a, o, true);
  }
  lat.addEventListener('change', desdeCampos);
  lon.addEventListener('change', desdeCampos);
  if (lat.value && lon.value) {
    var a0 = parseFloat(lat.value), o0 = parseFloat(lon.value);
    if (isFinite(a0) && isFinite(o0)) poner(a0, o0, false);
  } else if (D.editar) poner(D.editar.lat, D.editar.lon, false);

  // --- Buscar un lugar y usar mi ubicación ---
  RV.buscador(document.getElementById('buscador-parada'), D.centro, function (a, o) { poner(a, o, true); });

  document.getElementById('p-ubicar').addEventListener('click', function () {
    if (!navigator.geolocation) { cerca.textContent = 'Tu navegador no permite obtener la ubicación.'; return; }
    cerca.className = 'aviso-cerca'; cerca.textContent = 'Buscando tu ubicación…';
    navigator.geolocation.getCurrentPosition(function (p) { poner(p.coords.latitude, p.coords.longitude, true); },
      function () { cerca.textContent = 'No se pudo obtener tu ubicación. Toca el mapa para marcarla.'; },
      { enableHighAccuracy: true, timeout: 10000 });
  });

  // --- Tabla: filtro y "ver en mapa" ---
  var filas = Array.prototype.slice.call(document.querySelectorAll('#tabla-paradas tbody tr[data-id]'));
  var texto = document.getElementById('filtro-texto');
  var chips = document.querySelectorAll('#filtro-estado button');
  var vacio = document.getElementById('sin-coincidencias');
  var filtroEstado = 'todas';

  function filtrar() {
    var q = (texto.value || '').trim().toLowerCase(), visibles = 0;
    filas.forEach(function (tr) {
      var ok = (!q || tr.getAttribute('data-texto').indexOf(q) !== -1) &&
        (filtroEstado === 'todas' || tr.getAttribute('data-' + filtroEstado) === '1');
      tr.hidden = !ok;
      if (ok) visibles++;
    });
    if (vacio) vacio.hidden = visibles !== 0 || !filas.length;
  }
  if (texto) texto.addEventListener('input', filtrar);
  Array.prototype.forEach.call(chips, function (c) {
    c.addEventListener('click', function () {
      filtroEstado = c.getAttribute('data-f');
      Array.prototype.forEach.call(chips, function (o) { o.setAttribute('aria-pressed', o === c ? 'true' : 'false'); });
      filtrar();
    });
  });
  document.querySelectorAll('[data-ver]').forEach(function (b) {
    b.addEventListener('click', function () {
      var m = porId[parseInt(b.getAttribute('data-ver'), 10)];
      if (!m) { window.location.href = '/admin/paradas?editar=' + b.getAttribute('data-ver'); return; }
      mapa.setView(m.getLatLng(), Math.max(mapa.getZoom(), 18));
      m.openPopup();
      cont.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
  });
})();
