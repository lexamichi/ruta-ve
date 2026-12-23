/* RUTA VE — página de inicio: mapa y planificador de viajes */
(function () {
  'use strict';
  var RV = window.RV, h = RV.h;
  var D = RV.datos('datos-inicio');
  var contenedorMapa = document.getElementById('mapa');
  if (!D || !contenedorMapa || typeof L === 'undefined') return;

  var mapa = RV.crearMapa(contenedorMapa, D.centro);

  // --- Red de rutas y paradas ---
  var colores = {};
  D.red.forEach(function (linea) {
    if (linea.sentido !== 'ida' && D.red.some(function (l) { return l.codigo === linea.codigo && l.sentido === 'ida'; })) return;
    colores[linea.codigo] = linea.color;
    L.polyline(linea.puntos, { color: RV.paraMapa(linea.color), weight: 4, opacity: 0.7 })
      .bindTooltip('Ruta ' + linea.codigo + ' · ' + linea.nombre, { sticky: true }).addTo(mapa);
  });
  var capaParadas = L.layerGroup().addTo(mapa);
  D.paradas.forEach(function (p) {
    L.circleMarker([p.lat, p.lon], { radius: 4, color: '#0b1117', weight: 1.5, fillColor: '#e6edf4', fillOpacity: 1 })
      .bindTooltip(p.nombre).addTo(capaParadas)
      .on('click', function (e) { if (modoMapa) { L.DomEvent.stopPropagation(e); fijarPunto(modoMapa, p.lat, p.lon, p.nombre); } });
  });
  if (D.red.length) {
    var todos = [];
    D.red.forEach(function (l) { todos = todos.concat(l.puntos); });
    if (todos.length) mapa.fitBounds(L.latLngBounds(todos), { padding: [30, 30], maxZoom: 15 });
  }

  // --- Estado ---
  var puntos = { o: null, d: null };
  var marcadores = { o: null, d: null };
  var modoMapa = null;
  var capaResultado = L.layerGroup().addTo(mapa);
  var porNombre = {};
  D.paradas.forEach(function (p) { var k = p.nombre.trim().toLowerCase(); if (!porNombre[k]) porNombre[k] = p; });

  var entradas = { o: document.getElementById('in-o'), d: document.getElementById('in-d') };
  var ayuda = document.getElementById('ayuda-mapa');
  var pista = document.getElementById('pista');
  var resultados = document.getElementById('resultados');

  function iconoPin(clase) { return L.divIcon({ className: '', html: '<div class="pin ' + clase + '"></div>', iconSize: [22, 22], iconAnchor: [11, 11] }); }

  function fijarPunto(cual, lat, lon, etiqueta) {
    puntos[cual] = { lat: lat, lon: lon };
    entradas[cual].value = etiqueta || (lat.toFixed(5) + ', ' + lon.toFixed(5));
    if (marcadores[cual]) mapa.removeLayer(marcadores[cual]);
    marcadores[cual] = L.marker([lat, lon], { icon: iconoPin(cual === 'd' ? 'd' : ''), keyboard: false, zIndexOffset: 1000 }).addTo(mapa);
    salirModoMapa();
    pista.textContent = (puntos.o && puntos.d) ? 'Listo: pulsa “Buscar ruta”.' : 'Ahora elige el ' + (cual === 'o' ? 'destino' : 'origen') + '.';
  }

  function entrarModoMapa(cual) {
    modoMapa = cual;
    ayuda.hidden = false;
    ayuda.textContent = 'Toca el mapa para marcar el ' + (cual === 'o' ? 'origen' : 'destino') + '.';
    contenedorMapa.style.cursor = 'crosshair';
    document.querySelectorAll('.punto').forEach(function (p) { p.classList.toggle('activo', p.getAttribute('data-punto') === cual); });
    contenedorMapa.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
  function salirModoMapa() {
    modoMapa = null; ayuda.hidden = true; contenedorMapa.style.cursor = '';
    document.querySelectorAll('.punto').forEach(function (p) { p.classList.remove('activo'); });
  }

  mapa.on('click', function (e) { if (modoMapa) fijarPunto(modoMapa, e.latlng.lat, e.latlng.lng); });

  document.querySelectorAll('[data-mapa]').forEach(function (b) {
    b.addEventListener('click', function () { var c = b.getAttribute('data-mapa'); modoMapa === c ? salirModoMapa() : entrarModoMapa(c); });
  });

  document.querySelectorAll('[data-ubicacion]').forEach(function (b) {
    b.addEventListener('click', function () {
      var cual = b.getAttribute('data-ubicacion');
      if (!navigator.geolocation) { pista.textContent = 'Tu navegador no permite obtener la ubicación.'; return; }
      pista.textContent = 'Buscando tu ubicación…';
      navigator.geolocation.getCurrentPosition(function (p) {
        fijarPunto(cual, p.coords.latitude, p.coords.longitude, 'Mi ubicación');
        mapa.setView([p.coords.latitude, p.coords.longitude], Math.max(mapa.getZoom(), 15));
      }, function () {
        pista.textContent = 'No pudimos obtener tu ubicación. Escribe una parada o toca el mapa.';
      }, { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 });
    });
  });

  ['o', 'd'].forEach(function (cual) {
    entradas[cual].addEventListener('change', function () {
      var texto = entradas[cual].value.trim().toLowerCase();
      if (!texto) { puntos[cual] = null; if (marcadores[cual]) { mapa.removeLayer(marcadores[cual]); marcadores[cual] = null; } return; }
      var p = porNombre[texto];
      if (p) fijarPunto(cual, p.lat, p.lon, p.nombre);
      else { puntos[cual] = null; pista.textContent = '“' + entradas[cual].value + '” no es una parada registrada. Elige una de la lista o márcala en el mapa.'; }
    });
  });

  document.getElementById('cambiar').addEventListener('click', function () {
    var o = puntos.o, d = puntos.d, to = entradas.o.value, td = entradas.d.value;
    puntos.o = null; puntos.d = null;
    if (d) fijarPunto('o', d.lat, d.lon, td); else entradas.o.value = td;
    if (o) fijarPunto('d', o.lat, o.lon, to); else entradas.d.value = to;
  });

  // --- Búsqueda ---
  document.getElementById('form-plan').addEventListener('submit', function (e) {
    e.preventDefault();
    ['o', 'd'].forEach(function (c) { if (!puntos[c]) entradas[c].dispatchEvent(new Event('change')); });
    if (!puntos.o || !puntos.d) { pista.textContent = 'Indica el origen y el destino para buscar.'; return; }
    buscar();
  });

  function buscar() {
    var boton = document.getElementById('buscar');
    var radio = document.getElementById('radio').value;
    var url = '/api/planificar?olat=' + puntos.o.lat + '&olon=' + puntos.o.lon + '&dlat=' + puntos.d.lat + '&dlon=' + puntos.d.lon + '&radio=' + radio;
    boton.disabled = true; boton.textContent = 'Buscando…';
    resultados.textContent = '';
    fetch(url).then(function (r) { return r.json(); }).then(function (j) {
      boton.disabled = false; boton.textContent = 'Buscar ruta';
      if (!j.ok) { resultados.appendChild(h('p', { 'class': 'alerta' }, j.error || 'No se pudo buscar.')); return; }
      mostrar(j);
    }).catch(function () {
      boton.disabled = false; boton.textContent = 'Buscar ruta';
      resultados.appendChild(h('p', { 'class': 'alerta' }, 'Sin conexión: no pudimos buscar. Inténtalo de nuevo cuando vuelva el internet.'));
    });
  }

  function mostrar(j) {
    capaResultado.clearLayers();
    resultados.textContent = '';
    if (!j.opciones.length) {
      resultados.appendChild(h('div', { 'class': 'vacio' }, h('p', null, j.mensaje || 'No encontramos una ruta para este viaje.'),
        h('p', { 'class': 'pequeno' }, 'Prueba con un radio de caminata mayor o con otras paradas.')));
      return;
    }
    var lista = h('ul', { 'class': 'resultados' });
    var tarjetas = [];
    j.opciones.forEach(function (o, idx) {
      var cabeza = h('span', { 'class': 'cabeza' });
      o.tramos.forEach(function (t, i) {
        if (i > 0) cabeza.appendChild(h('span', { 'class': 'sep', 'aria-hidden': 'true' }, '›'));
        cabeza.appendChild(RV.ficha(t.ruta));
      });
      cabeza.appendChild(h('span', { 'class': 'tiempo' }, '~' + o.tiempo_min + ' ', h('small', null, 'min')));
      var partes = [o.caminata_m < 20 ? 'Sin caminata' : 'Caminas ' + RV.metros(o.caminata_m)];
      partes.push(o.transbordos ? '1 transbordo' : 'Sin transbordos');
      partes.push('espera ~' + o.espera_min + ' min' + (o.espera_estimada ? ' (supuesta)' : ''));
      var detalle = h('div', { 'class': 'detalle', hidden: true });
      var boton = h('button', { type: 'button', 'class': 'opcion', 'aria-pressed': 'false', 'aria-expanded': 'false' },
        cabeza, h('span', { 'class': 'resumen', style: { display: 'block' } }, partes.join(' · ')), detalle);
      boton.addEventListener('click', function () {
        tarjetas.forEach(function (t) { t.b.setAttribute('aria-pressed', 'false'); t.b.setAttribute('aria-expanded', 'false'); t.d.hidden = true; });
        boton.setAttribute('aria-pressed', 'true'); boton.setAttribute('aria-expanded', 'true'); detalle.hidden = false;
        dibujar(o);
      });
      detalle.appendChild(pasos(o, j.avisos_por_ruta));
      tarjetas.push({ b: boton, d: detalle });
      lista.appendChild(h('li', null, boton));
    });
    resultados.appendChild(lista);
    tarjetas[0].b.click();
    if (window.matchMedia('(max-width: 759px)').matches) resultados.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  var CERCA = 20; // por debajo de esto no hay caminata que contar

  function pasos(o, avisos) {
    var ol = h('ol', { 'class': 'pasos' });
    function paso(icono, contenido, clase) {
      var li = h('li', null, h('span', { 'class': 'icono', 'aria-hidden': 'true' }, icono));
      var cuerpo = h('span', clase ? { 'class': clase, style: { margin: '0' } } : null);
      contenido.forEach(function (c) { cuerpo.appendChild(typeof c === 'object' ? c : document.createTextNode(c)); });
      li.appendChild(cuerpo);
      ol.appendChild(li);
    }
    o.tramos.forEach(function (t, i) {
      var m = t.sube.caminar_m || 0;
      if (i === 0) {
        paso('•', m < CERCA ? ['Ve a la parada ', h('b', null, t.sube.nombre), '.']
                            : ['Camina ' + RV.metros(m) + ' hasta la parada ', h('b', null, t.sube.nombre), '.']);
      } else {
        paso('•', m < CERCA ? ['Haz el transbordo en ', h('b', null, t.sube.nombre), '.']
                            : ['Camina ' + RV.metros(m) + ' hasta ', h('b', null, t.sube.nombre), ' para el transbordo.']);
      }
      paso('▸', ['Sube a la ruta ', RV.ficha(t.ruta), ' y baja en ', h('b', null, t.baja.nombre),
        ' (' + (t.paradas_intermedias + 1) + ' parada' + (t.paradas_intermedias ? 's' : '') + ', ~' + RV.metros(t.viaje_m) + ').']);
      (avisos[t.ruta.id] || []).forEach(function (a) {
        paso('!', ['Aviso en la ruta ' + t.ruta.codigo + ': ' + a.descripcion], 'alerta');
      });
      if (i === o.tramos.length - 1) {
        var f = t.baja.caminar_m || 0;
        paso('•', f < CERCA ? ['Llegaste a tu destino.'] : ['Camina ' + RV.metros(f) + ' hasta tu destino.']);
      }
    });
    return ol;
  }

  function dibujar(o) {
    capaResultado.clearLayers();
    var limites = [[puntos.o.lat, puntos.o.lon], [puntos.d.lat, puntos.d.lon]];
    var anterior = [puntos.o.lat, puntos.o.lon];
    o.tramos.forEach(function (t, i) {
      var c = RV.paraMapa(t.ruta.color);
      L.polyline([anterior, [t.sube.lat, t.sube.lon]], { color: '#e6edf4', weight: 3, dashArray: '2 7', opacity: 0.9 }).addTo(capaResultado);
      L.polyline(t.recorrido, { color: '#0b1117', weight: 10, opacity: 0.85 }).addTo(capaResultado);
      L.polyline(t.recorrido, { color: c, weight: 6, opacity: 1 }).addTo(capaResultado);
      var clase = (i === 0 ? 'sube' : 'transbordo');
      [t.sube, t.baja].forEach(function (p, k) {
        var el = L.marker([p.lat, p.lon], { icon: L.divIcon({ className: '', html: '<div class="pin ' + (k === 0 ? 'sube' : 'transbordo') + '" style="--c:' + c + '"></div>', iconSize: [16, 16], iconAnchor: [8, 8] }), keyboard: false })
          .bindTooltip((k === 0 ? 'Subes: ' : 'Bajas: ') + p.nombre + ' (ruta ' + t.ruta.codigo + ')', { permanent: false }).addTo(capaResultado);
        limites.push([p.lat, p.lon]);
      });
      anterior = [t.baja.lat, t.baja.lon];
      t.recorrido.forEach(function (p) { limites.push(p); });
    });
    L.polyline([anterior, [puntos.d.lat, puntos.d.lon]], { color: '#e6edf4', weight: 3, dashArray: '2 7', opacity: 0.9 }).addTo(capaResultado);
    mapa.fitBounds(L.latLngBounds(limites), { padding: [40, 40], maxZoom: 16 });
  }

  // --- Enlace compartible ---
  function guardarEnUrl() {
    if (puntos.o && puntos.d && window.history && history.replaceState) {
      var q = '?o=' + puntos.o.lat.toFixed(5) + ',' + puntos.o.lon.toFixed(5) + '&d=' + puntos.d.lat.toFixed(5) + ',' + puntos.d.lon.toFixed(5);
      history.replaceState(null, '', q);
    }
  }
  document.getElementById('form-plan').addEventListener('submit', guardarEnUrl);

  (function desdeUrl() {
    var q = new URLSearchParams(location.search), o = (q.get('o') || '').split(','), d = (q.get('d') || '').split(',');
    if (o.length === 2 && d.length === 2 && [o[0], o[1], d[0], d[1]].every(function (n) { return isFinite(parseFloat(n)); })) {
      fijarPunto('o', parseFloat(o[0]), parseFloat(o[1]));
      fijarPunto('d', parseFloat(d[0]), parseFloat(d[1]));
      buscar();
    }
  })();
})();
