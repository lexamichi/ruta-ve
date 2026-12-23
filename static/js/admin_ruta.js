/* RUTA VE — administración: editor de recorrido (paradas en orden + trazado sobre las calles) */
(function () {
  'use strict';
  var RV = window.RV, h = RV.h, D = RV.datos('datos-ruta-form');
  var raiz = document.getElementById('editor-recorrido');
  if (!D || !raiz || typeof L === 'undefined') return;
  var aviso = raiz.querySelector('.sin-js-aviso');
  if (aviso) aviso.hidden = true;

  var formulario = document.getElementById('form-ruta');
  var porId = {};
  D.todas.forEach(function (p) { porId[p.id] = p; });

  var S = {
    ida: { ids: D.ida.map(function (p) { return p.id; }), traza: (D.trazado.ida || []).slice() },
    vuelta: { ids: D.vuelta.map(function (p) { return p.id; }), traza: (D.trazado.vuelta || []).slice() }
  };
  var historial = { ida: [], vuelta: [] };
  var actual = 'ida', modo = 'paradas', sucio = false;
  var colorMapa = RV.paraMapa(D.color), colorTexto = RV.contraste(colorMapa);

  var mapa = RV.crearMapa(document.getElementById('mapa-editor'), D.centro);
  var capaFondo = L.layerGroup().addTo(mapa);
  var capaRuta = L.layerGroup().addTo(mapa);
  var capaNumeros = L.layerGroup().addTo(mapa);
  var capaVertices = L.layerGroup().addTo(mapa);
  var marcasFondo = {};

  var ayudaModo = document.getElementById('ayuda-modo');
  var resumen = document.getElementById('resumen-editor');

  function seccion(s) { return raiz.querySelector('.editor[data-sentido="' + s + '"]'); }
  function aviso_(texto, error) { resumen.textContent = texto; resumen.classList.toggle('error', !!error); }

  // ---------------- Historial y volcado a los campos del formulario ----------------
  function instantanea() {
    historial[actual].push(JSON.stringify(S[actual]));
    if (historial[actual].length > 60) historial[actual].shift();
    sucio = true;
  }
  function volcar() {
    ['ida', 'vuelta'].forEach(function (s) {
      formulario.elements['paradas_' + s].value = S[s].ids.join(',');
      formulario.elements['trazado_' + s].value = S[s].traza.length >= 2 ? JSON.stringify(S[s].traza) : '';
    });
  }
  function cambio() { volcar(); redibujar(); }

  // ---------------- Geometría ----------------
  function distSegmento(p, a, b) {
    var k = Math.cos(p[0] * Math.PI / 180), m = 111320;
    var px = p[1] * k * m, py = p[0] * m, ax = a[1] * k * m, ay = a[0] * m, bx = b[1] * k * m, by = b[0] * m;
    var dx = bx - ax, dy = by - ay, t = (dx || dy) ? ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy) : 0;
    t = Math.max(0, Math.min(1, t));
    return Math.sqrt(Math.pow(px - (ax + t * dx), 2) + Math.pow(py - (ay + t * dy), 2));
  }
  function distanciaATrazado(p, traza) {
    var mejor = Infinity;
    for (var i = 0; i < traza.length - 1; i++) mejor = Math.min(mejor, distSegmento(p, traza[i], traza[i + 1]));
    return mejor;
  }
  function largoKm(traza) {
    var t = 0;
    for (var i = 0; i < traza.length - 1; i++) t += RV.distancia(traza[i][0], traza[i][1], traza[i + 1][0], traza[i + 1][1]);
    return t / 1000;
  }
  /** Douglas-Peucker iterativo: quita puntos que no cambian la forma más de `tol` metros. */
  function simplificar(pts, tol) {
    if (pts.length < 3) return pts.slice();
    var mantener = new Array(pts.length).fill(false), pila = [[0, pts.length - 1]];
    mantener[0] = mantener[pts.length - 1] = true;
    while (pila.length) {
      var par = pila.pop(), i0 = par[0], i1 = par[1], mayor = 0, idx = -1;
      for (var i = i0 + 1; i < i1; i++) {
        var d = distSegmento(pts[i], pts[i0], pts[i1]);
        if (d > mayor) { mayor = d; idx = i; }
      }
      if (idx !== -1 && mayor > tol) { mantener[idx] = true; pila.push([i0, idx], [idx, i1]); }
    }
    return pts.filter(function (_, i) { return mantener[i]; });
  }
  function redondear(p) { return [Math.round(p[0] * 1e6) / 1e6, Math.round(p[1] * 1e6) / 1e6]; }

  // ---------------- Dibujo ----------------
  function iconoNumero(n) {
    return L.divIcon({ className: '', iconSize: [24, 24], iconAnchor: [12, 12],
      html: '<div class="num-parada" style="--c:' + colorMapa + ';--t:' + colorTexto + '">' + n + '</div>' });
  }

  function pintarFondo() {
    capaFondo.clearLayers(); marcasFondo = {};
    D.todas.forEach(function (p) {
      var m = L.circleMarker([p.lat, p.lon], { radius: 6, color: '#0b1117', weight: 1.5, fillColor: p.activa === false ? '#4a5868' : '#8fa1b3', fillOpacity: 1 })
        .bindTooltip(p.nombre).addTo(capaFondo);
      m.on('click', function (e) {
        L.DomEvent.stopPropagation(e);
        if (modo === 'paradas') agregarParada(p.id, true);
        else agregarVertice([p.lat, p.lon]);
      });
      marcasFondo[p.id] = m;
    });
  }

  function pintarRuta() {
    capaRuta.clearLayers(); capaNumeros.clearLayers();
    var s = S[actual], pts = s.ids.map(function (id) { return porId[id]; }).filter(Boolean);
    var linea = s.traza.length >= 2 ? s.traza : null;
    if (linea) {
      L.polyline(linea, { color: '#0b1117', weight: 9, opacity: 0.85, interactive: false }).addTo(capaRuta);
      L.polyline(linea, { color: colorMapa, weight: 5, opacity: 1, interactive: false }).addTo(capaRuta);
    } else if (pts.length >= 2) {
      L.polyline(pts.map(function (p) { return [p.lat, p.lon]; }), { color: colorMapa, weight: 3, opacity: 0.8, dashArray: '6 8', interactive: false }).addTo(capaRuta);
    }
    pts.forEach(function (p, i) {
      L.marker([p.lat, p.lon], { icon: iconoNumero(i + 1), interactive: false, keyboard: false, zIndexOffset: 500 }).addTo(capaNumeros);
    });
  }

  function pintarVertices() {
    capaVertices.clearLayers();
    if (modo !== 'trazado') return;
    var t = S[actual].traza;
    if (!t.length) return;
    var limites = mapa.getBounds().pad(0.2), visibles = [];
    t.forEach(function (p, i) { if (limites.contains(p)) visibles.push(i); });
    if (visibles.length > 320) {
      var paso = Math.ceil(visibles.length / 320);
      visibles = visibles.filter(function (_, k) { return k % paso === 0; });
    }
    visibles.forEach(function (i) {
      var m = L.marker(t[i], { draggable: true, keyboard: false, icon: L.divIcon({ className: '', iconSize: [14, 14], iconAnchor: [7, 7], html: '<div class="vertice" style="--c:' + colorMapa + '"></div>' }) }).addTo(capaVertices);
      m.on('dragend', function () { instantanea(); var ll = m.getLatLng(); S[actual].traza[i] = redondear([ll.lat, ll.lng]); cambio(); });
      m.bindPopup(h('div', null, h('div', { 'class': 'pequeno', style: { marginBottom: '.4rem' } }, 'Punto ' + (i + 1) + ' de ' + t.length),
        h('button', { type: 'button', 'class': 'boton boton-sec boton-s', onclick: function () { instantanea(); S[actual].traza.splice(i, 1); mapa.closePopup(); cambio(); } }, 'Quitar este punto')));
      if (i < t.length - 1 && visibles.indexOf(i + 1) !== -1) {
        var medio = [(t[i][0] + t[i + 1][0]) / 2, (t[i][1] + t[i + 1][1]) / 2];
        var mm = L.marker(medio, { draggable: true, keyboard: false, icon: L.divIcon({ className: '', iconSize: [10, 10], iconAnchor: [5, 5], html: '<div class="vertice medio" style="--c:' + colorMapa + '"></div>' }) }).addTo(capaVertices);
        var insertar = function (ll) { instantanea(); S[actual].traza.splice(i + 1, 0, redondear([ll.lat, ll.lng])); cambio(); };
        mm.on('dragend', function () { insertar(mm.getLatLng()); });
        mm.on('click', function () { insertar(mm.getLatLng()); });
      }
    });
  }

  function textoResumen() {
    var s = S[actual], partes = [s.ids.length + (s.ids.length === 1 ? ' parada' : ' paradas')];
    if (s.traza.length >= 2) partes.push(s.traza.length + ' puntos de trazado · ' + largoKm(s.traza).toFixed(1).replace('.', ',') + ' km');
    else partes.push('sin trazado: se une con líneas rectas entre paradas');
    var lejos = [];
    if (s.traza.length >= 2) {
      s.ids.forEach(function (id) {
        var p = porId[id]; if (!p) return;
        var d = distanciaATrazado([p.lat, p.lon], s.traza);
        if (d > 60) lejos.push(p.nombre + ' (' + Math.round(d) + ' m)');
      });
    }
    var texto = partes.join(' · ');
    if (lejos.length) texto += '. Ojo, quedan lejos del trazado: ' + lejos.slice(0, 4).join(', ') + (lejos.length > 4 ? ' y ' + (lejos.length - 4) + ' más' : '');
    aviso_(texto, lejos.length > 0);
  }

  function redibujar() { pintarRuta(); pintarVertices(); pintarLista(actual); textoResumen(); }

  function ajustarVista() {
    var s = S[actual], pts = s.traza.slice();
    s.ids.forEach(function (id) { var p = porId[id]; if (p) pts.push([p.lat, p.lon]); });
    if (pts.length) mapa.fitBounds(L.latLngBounds(pts), { padding: [30, 30], maxZoom: 16 });
  }

  // ---------------- Lista de paradas del sentido ----------------
  function boton(texto, etiqueta, accion, desactivado) {
    return h('button', { type: 'button', 'class': 'boton boton-sec boton-s boton-icono', 'aria-label': etiqueta, title: etiqueta, disabled: desactivado, onclick: accion }, texto);
  }
  function pintarLista(s) {
    var sec = seccion(s), lista = sec.querySelector('.editor-lista'), seq = S[s].ids;
    lista.textContent = '';
    if (!seq.length) lista.appendChild(h('li', { style: { display: 'block' } }, h('span', { 'class': 'vacio-lista' }, 'Sin paradas. Toca una parada gris en el mapa o usa el selector de abajo.')));
    seq.forEach(function (id, i) {
      var p = porId[id], nombre = p ? p.nombre : 'Parada #' + id;
      lista.appendChild(h('li', null,
        h('span', { 'class': 'n' }, i + 1),
        h('button', { type: 'button', 'class': 'enlace', style: { textAlign: 'left', color: 'inherit' }, onclick: function () { if (p) mapa.setView([p.lat, p.lon], Math.max(mapa.getZoom(), 17)); } }, nombre),
        h('span', { 'class': 'acciones', style: { gap: '.25rem', 'flex-wrap': 'nowrap' } },
          boton('▲', 'Subir ' + nombre, function () { mover(s, i, -1); }, i === 0),
          boton('▼', 'Bajar ' + nombre, function () { mover(s, i, 1); }, i === seq.length - 1),
          boton('✕', 'Quitar ' + nombre, function () { instantanea(); seq.splice(i, 1); cambio(); }, false))));
    });
  }
  function poblarSelect(s, filtro) {
    var sel = seccion(s).querySelector('select'), q = (filtro || '').trim().toLowerCase();
    sel.textContent = '';
    sel.appendChild(h('option', { value: '' }, 'Elige una parada…'));
    D.todas.forEach(function (p) {
      var etiqueta = p.nombre + (p.referencia ? ' — ' + p.referencia : '');
      if (q && etiqueta.toLowerCase().indexOf(q) === -1) return;
      sel.appendChild(h('option', { value: p.id }, etiqueta));
    });
  }
  function mover(s, i, d) {
    var seq = S[s].ids, j = i + d;
    if (j < 0 || j >= seq.length) return;
    instantanea(); var t = seq[i]; seq[i] = seq[j]; seq[j] = t; cambio();
  }
  function agregarParada(id, avisarSiYa) {
    var seq = S[actual].ids;
    if (avisarSiYa && seq.indexOf(id) !== -1) { aviso_('«' + porId[id].nombre + '» ya es la parada n.º ' + (seq.indexOf(id) + 1) + ' de este sentido. Para quitarla usa la lista.', true); return; }
    instantanea(); seq.push(id); cambio();
  }
  function agregarVertice(punto) {
    instantanea(); S[actual].traza.push(redondear(punto)); cambio();
  }

  // ---------------- Crear una parada nueva tocando el mapa ----------------
  function abrirFormularioParada(ll) {
    var nombre = h('input', { type: 'text', maxlength: '80', placeholder: 'Nombre de la parada', 'aria-label': 'Nombre de la parada' });
    var referencia = h('input', { type: 'text', maxlength: '120', placeholder: 'Referencia (opcional)', 'aria-label': 'Referencia', style: { marginTop: '.35rem' } });
    var mensaje = h('div', { 'class': 'pequeno', role: 'status', style: { margin: '.35rem 0' } });
    var acciones = h('div', { 'class': 'acciones', style: { gap: '.4rem' } });
    var crear = h('button', { type: 'button', 'class': 'boton boton-s' }, 'Crear y agregar');
    acciones.appendChild(crear);
    var caja = h('div', { style: { minWidth: '210px' } }, h('b', null, 'Nueva parada aquí'), h('div', { style: { marginTop: '.4rem' } }, nombre, referencia), mensaje, acciones);
    var popup = L.popup({ closeOnClick: true, autoClose: true, minWidth: 230 }).setLatLng(ll).setContent(caja).openOn(mapa);
    L.DomEvent.disableClickPropagation(caja);

    function enviar(forzar) {
      if (!nombre.value.trim()) { mensaje.textContent = 'Escribe el nombre de la parada.'; nombre.focus(); return; }
      crear.disabled = true; mensaje.textContent = 'Creando…';
      fetch('/admin/api/paradas', {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ nombre: nombre.value, referencia: referencia.value, latitud: ll.lat, longitud: ll.lng, forzar: !!forzar })
      }).then(function (r) { return r.json().then(function (j) { return { estado: r.status, j: j }; }); })
        .then(function (res) {
          crear.disabled = false;
          if (res.j.ok) {
            var p = res.j.parada; p.activa = true;
            D.todas.push(p); porId[p.id] = p; pintarFondo(); ['ida', 'vuelta'].forEach(function (s) { poblarSelect(s); });
            mapa.closePopup(popup); agregarParada(p.id, false);
            return;
          }
          mensaje.textContent = res.j.error || 'No se pudo crear la parada.';
          if (res.estado === 409 && res.j.cercana) {
            acciones.textContent = '';
            acciones.appendChild(h('button', { type: 'button', 'class': 'boton boton-s', onclick: function () { mapa.closePopup(popup); agregarParada(res.j.cercana.id, true); } }, 'Usar la existente'));
            acciones.appendChild(h('button', { type: 'button', 'class': 'boton boton-sec boton-s', onclick: function () { enviar(true); } }, 'Crear igual'));
          }
        })
        .catch(function () { crear.disabled = false; mensaje.textContent = 'Sin conexión: inténtalo de nuevo.'; });
    }
    crear.addEventListener('click', function () { enviar(false); });
    nombre.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); enviar(false); } });
    setTimeout(function () { nombre.focus(); }, 50);
  }

  // ---------------- Ajustar el trazado a las calles (OSRM) ----------------
  function rutaOSRM(puntos) {
    var coords = puntos.map(function (p) { return p[1].toFixed(6) + ',' + p[0].toFixed(6); }).join(';');
    return fetch('https://router.project-osrm.org/route/v1/driving/' + coords + '?overview=full&geometries=geojson&steps=false')
      .then(function (r) { if (!r.ok) throw new Error('http ' + r.status); return r.json(); })
      .then(function (j) {
        if (j.code !== 'Ok' || !j.routes || !j.routes.length) throw new Error(j.code || 'sin ruta');
        return j.routes[0].geometry.coordinates.map(function (c) { return [c[1], c[0]]; });
      });
  }
  var ocupado = false;
  function ajustarACalles() {
    if (ocupado) return;
    var s = S[actual];
    var guias = s.traza.length >= 2 ? s.traza.slice() : s.ids.map(function (id) { return porId[id]; }).filter(Boolean).map(function (p) { return [p.lat, p.lon]; });
    if (guias.length < 2) { aviso_('Necesitas al menos 2 paradas (o 2 puntos de trazado) para ajustar a las calles.', true); return; }
    if (guias.length > 150) guias = simplificar(guias, 10).slice(0, 150);
    var trozos = [];
    for (var i = 0; i < guias.length - 1; i += 24) trozos.push(guias.slice(i, i + 25));
    ocupado = true; aviso_('Calculando el recorrido por las calles…', false);
    var botonCalles = raiz.querySelector('[data-accion="calles"]'); botonCalles.disabled = true;
    var acumulado = [];
    trozos.reduce(function (previa, trozo) {
      return previa.then(function () { return rutaOSRM(trozo).then(function (g) { acumulado = acumulado.concat(acumulado.length ? g.slice(1) : g); }); });
    }, Promise.resolve()).then(function () {
      instantanea();
      S[actual].traza = simplificar(acumulado, 3).map(redondear);
      ocupado = false; botonCalles.disabled = false; cambio();
    }).catch(function () {
      ocupado = false; botonCalles.disabled = false;
      aviso_('No se pudo consultar el servicio de calles ahora. Puedes dibujar el trazado a mano en el modo Trazado.', true);
    });
  }

  // ---------------- Modos y botones ----------------
  var AYUDAS = {
    paradas: 'Toca una parada gris para agregarla al final del recorrido. Toca un lugar vacío para crear una parada nueva allí.',
    trazado: 'Toca el mapa para agregar puntos al trazado. Arrastra un punto para moverlo, toca uno para quitarlo y arrastra los puntos pequeños para curvar un tramo.'
  };
  function fijarModo(m) {
    modo = m;
    raiz.querySelectorAll('[data-modo]').forEach(function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-modo') === m ? 'true' : 'false'); });
    ayudaModo.textContent = AYUDAS[m];
    mapa.getContainer().style.cursor = 'crosshair';
    pintarVertices();
  }
  raiz.querySelectorAll('[data-modo]').forEach(function (b) { b.addEventListener('click', function () { fijarModo(b.getAttribute('data-modo')); }); });

  mapa.on('click', function (e) {
    if (modo === 'trazado') agregarVertice([e.latlng.lat, e.latlng.lng]);
    else abrirFormularioParada(e.latlng);
  });
  mapa.on('moveend', function () { if (modo === 'trazado') pintarVertices(); });

  raiz.querySelector('[data-accion="calles"]').addEventListener('click', ajustarACalles);
  raiz.querySelector('[data-accion="deshacer"]').addEventListener('click', function () {
    var h_ = historial[actual];
    if (!h_.length) { aviso_('No hay nada que deshacer en este sentido.', false); return; }
    S[actual] = JSON.parse(h_.pop()); cambio();
  });
  raiz.querySelector('[data-accion="borrar-trazado"]').addEventListener('click', function () {
    if (!S[actual].traza.length) return;
    if (!window.confirm('¿Borrar el trazado de este sentido? Las paradas se conservan.')) return;
    instantanea(); S[actual].traza = []; cambio();
  });

  function mostrarSentido(s) {
    actual = s;
    raiz.querySelectorAll('.conmutador button').forEach(function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-sentido') === s ? 'true' : 'false'); });
    ['ida', 'vuelta'].forEach(function (x) { seccion(x).hidden = x !== s; });
    redibujar(); ajustarVista();
  }
  raiz.querySelectorAll('.conmutador button').forEach(function (b) { b.addEventListener('click', function () { mostrarSentido(b.getAttribute('data-sentido')); }); });

  ['ida', 'vuelta'].forEach(function (s) {
    var sec = seccion(s);
    sec.querySelector('[data-agregar]').addEventListener('click', function () {
      var sel = sec.querySelector('select'), id = parseInt(sel.value, 10);
      if (!id) { sel.focus(); return; }
      agregarParada(id, false); sel.value = '';
    });
    sec.querySelector('[data-filtro]').addEventListener('input', function (e) { poblarSelect(s, e.target.value); });
    poblarSelect(s);
  });

  var inv = raiz.querySelector('[data-invertir]');
  if (inv) inv.addEventListener('click', function () {
    var v = S.vuelta;
    if ((v.ids.length || v.traza.length) && !window.confirm('Esto reemplaza las paradas y el trazado actuales de la vuelta. ¿Continuar?')) return;
    actual = 'vuelta'; instantanea();
    S.vuelta = { ids: S.ida.ids.slice().reverse(), traza: S.ida.traza.slice().reverse() };
    cambio(); ajustarVista();
  });

  RV.buscador(document.getElementById('buscador-ruta'), D.centro, function (a, o) { mapa.setView([a, o], 17); });

  formulario.addEventListener('submit', function () { volcar(); sucio = false; });
  window.addEventListener('beforeunload', function (e) { if (sucio) { e.preventDefault(); e.returnValue = ''; } });

  pintarFondo(); volcar(); fijarModo('paradas'); redibujar(); ajustarVista();
})();
