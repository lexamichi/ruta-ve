/* RUTA VE — detalle de una ruta: mapa y paradas por sentido */
(function () {
  'use strict';
  var RV = window.RV, R = RV.datos('datos-ruta');
  var cont = document.getElementById('mapa');
  if (!R || !cont || typeof L === 'undefined') return;

  var mapa = RV.crearMapa(cont, { lat: 10.0678, lon: -69.3467, zoom: 13 });
  var capa = L.layerGroup().addTo(mapa);
  var marcadores = [];
  var sentido = R.paradas.ida.length ? 'ida' : 'vuelta';

  function dibujar() {
    capa.clearLayers();
    marcadores = [];
    var paradas = R.paradas[sentido] || [];
    if (!paradas.length) return;
    var pts = paradas.map(function (p) { return [p.lat, p.lon]; });
    var traza = (R.trazado && R.trazado[sentido] && R.trazado[sentido].length >= 2) ? R.trazado[sentido] : pts;
    L.polyline(traza, { color: '#0b1117', weight: 9, opacity: 0.85 }).addTo(capa);
    L.polyline(traza, { color: RV.paraMapa(R.color), weight: 5 }).addTo(capa);
    paradas.forEach(function (p, i) {
      var extremo = i === 0 || i === paradas.length - 1;
      var m = L.circleMarker([p.lat, p.lon], { radius: extremo ? 7 : 5, color: RV.paraMapa(R.color), weight: 3, fillColor: extremo ? RV.paraMapa(R.color) : '#0b1117', fillOpacity: 1 })
        .bindTooltip(p.nombre).addTo(capa);
      marcadores.push(m);
    });
    mapa.fitBounds(L.latLngBounds(traza.concat(pts)), { padding: [30, 30], maxZoom: 16 });
  }

  function mostrarSentido(s) {
    sentido = s;
    document.querySelectorAll('.paradas-linea').forEach(function (ol) { ol.hidden = ol.getAttribute('data-sentido') !== s; });
    document.querySelectorAll('.conmutador button').forEach(function (b) { b.setAttribute('aria-pressed', b.getAttribute('data-sentido') === s ? 'true' : 'false'); });
    dibujar();
  }

  document.querySelectorAll('.conmutador button').forEach(function (b) {
    b.addEventListener('click', function () { mostrarSentido(b.getAttribute('data-sentido')); });
  });
  document.querySelectorAll('.paradas-linea button').forEach(function (b) {
    b.addEventListener('click', function () {
      var i = parseInt(b.getAttribute('data-i'), 10), p = R.paradas[sentido][i];
      mapa.setView([p.lat, p.lon], Math.max(mapa.getZoom(), 16));
      if (marcadores[i]) marcadores[i].openTooltip();
      cont.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    });
  });

  mostrarSentido(sentido);
})();
