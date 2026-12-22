/* RUTA VE — administración: editor de paradas ordenadas por sentido */
(function () {
  'use strict';
  var RV = window.RV, h = RV.h, D = RV.datos('datos-ruta-form');
  var editor = document.getElementById('editor-paradas');
  if (!D || !editor || typeof L === 'undefined') return;
  var aviso = document.querySelector('.sin-js-aviso');
  if (aviso) aviso.hidden = true;

  var porId = {};
  D.todas.forEach(function (p) { porId[p.id] = p; });
  var secuencias = { ida: D.ida.map(function (p) { return p.id; }), vuelta: D.vuelta.map(function (p) { return p.id; }) };

  var mapa = RV.crearMapa(document.getElementById('mapa-editor'), { lat: 10.0678, lon: -69.3467, zoom: 13 });
  var capa = L.layerGroup().addTo(mapa);

  function pintarMapa() {
    capa.clearLayers();
    D.todas.forEach(function (p) {
      L.circleMarker([p.lat, p.lon], { radius: 3, color: '#6d7d86', weight: 1, fillColor: '#cbd6da', fillOpacity: 1 }).bindTooltip(p.nombre).addTo(capa);
    });
    var todos = [];
    [['ida', D.color, null], ['vuelta', D.color, '6 6']].forEach(function (s) {
      var pts = secuencias[s[0]].map(function (id) { return porId[id]; }).filter(Boolean).map(function (p) { return [p.lat, p.lon]; });
      if (pts.length) { L.polyline(pts, { color: s[1], weight: 5, dashArray: s[2], opacity: s[0] === 'vuelta' ? 0.7 : 1 }).addTo(capa); todos = todos.concat(pts); }
    });
    if (todos.length) mapa.fitBounds(L.latLngBounds(todos), { padding: [25, 25], maxZoom: 16 });
    else if (D.todas.length) mapa.fitBounds(L.latLngBounds(D.todas.map(function (p) { return [p.lat, p.lon]; })), { padding: [25, 25], maxZoom: 15 });
  }

  function seccion(s) { return editor.querySelector('.editor[data-sentido="' + s + '"]'); }

  function pintar(s) {
    var sec = seccion(s), lista = sec.querySelector('.editor-lista'), sel = sec.querySelector('select');
    var seq = secuencias[s];
    lista.textContent = '';
    if (!seq.length) lista.appendChild(h('li', { style: { display: 'block' } }, h('span', { 'class': 'vacio-lista' }, 'Sin paradas en este sentido.')));
    seq.forEach(function (id, i) {
      var p = porId[id];
      lista.appendChild(h('li', null,
        h('span', { 'class': 'n' }, i + 1),
        h('span', null, p ? p.nombre : 'Parada #' + id),
        h('span', { 'class': 'acciones', style: { gap: '.25rem', 'flex-wrap': 'nowrap' } },
          boton('▲', 'Subir ' + (p ? p.nombre : ''), function () { mover(s, i, -1); }, i === 0),
          boton('▼', 'Bajar ' + (p ? p.nombre : ''), function () { mover(s, i, 1); }, i === seq.length - 1),
          boton('✕', 'Quitar ' + (p ? p.nombre : ''), function () { seq.splice(i, 1); cambio(s); }, false))));
    });
    sec.querySelector('input[type=hidden]').value = seq.join(',');
    // Opciones del selector
    sel.textContent = '';
    sel.appendChild(h('option', { value: '' }, 'Elige una parada…'));
    D.todas.forEach(function (p) { sel.appendChild(h('option', { value: p.id }, p.nombre + (p.referencia ? ' — ' + p.referencia : ''))); });
  }

  function boton(texto, etiqueta, accion, desactivado) {
    return h('button', { type: 'button', 'class': 'boton boton-sec boton-s boton-icono', 'aria-label': etiqueta, title: etiqueta, disabled: desactivado, onclick: accion }, texto);
  }
  function mover(s, i, d) {
    var seq = secuencias[s], j = i + d;
    if (j < 0 || j >= seq.length) return;
    var t = seq[i]; seq[i] = seq[j]; seq[j] = t; cambio(s);
  }
  function cambio(s) { pintar(s); pintarMapa(); }

  ['ida', 'vuelta'].forEach(function (s) {
    var sec = seccion(s);
    sec.querySelector('[data-agregar]').addEventListener('click', function () {
      var sel = sec.querySelector('select'), id = parseInt(sel.value, 10);
      if (!id) { sel.focus(); return; }
      secuencias[s].push(id); cambio(s); sel.value = '';
    });
    pintar(s);
  });

  var inv = editor.querySelector('[data-invertir]');
  if (inv) inv.addEventListener('click', function () {
    if (secuencias.vuelta.length && !window.confirm('Esto reemplaza las paradas actuales de la vuelta. ¿Continuar?')) return;
    secuencias.vuelta = secuencias.ida.slice().reverse(); cambio('vuelta');
  });

  pintarMapa();
})();
