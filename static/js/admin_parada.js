/* RUTA VE — administración: ubicar una parada tocando el mapa */
(function () {
  'use strict';
  var RV = window.RV, D = RV.datos('datos-paradas');
  var cont = document.getElementById('mapa-parada');
  if (!D || !cont || typeof L === 'undefined') return;

  var lat = document.getElementById('p-lat'), lon = document.getElementById('p-lon');
  var centro = D.editar ? { lat: D.editar.lat, lon: D.editar.lon, zoom: 17 } : D.centro;
  var mapa = RV.crearMapa(cont, centro);
  var marcador = null;

  D.puntos.forEach(function (p) {
    if (D.editar && p.id === D.editar.id) return;
    L.circleMarker([p.lat, p.lon], { radius: 4, color: '#6d7d86', weight: 1, fillColor: '#cbd6da', fillOpacity: 1 }).bindTooltip(p.nombre).addTo(mapa);
  });

  function poner(a, o, centrar) {
    if (!marcador) {
      marcador = L.marker([a, o], { draggable: true }).addTo(mapa);
      marcador.on('dragend', function () { var p = marcador.getLatLng(); escribir(p.lat, p.lng); });
    } else marcador.setLatLng([a, o]);
    escribir(a, o);
    if (centrar) mapa.setView([a, o], Math.max(mapa.getZoom(), 16));
  }
  function escribir(a, o) { lat.value = a.toFixed(6); lon.value = o.toFixed(6); }

  mapa.on('click', function (e) { poner(e.latlng.lat, e.latlng.lng, false); });

  function desdeCampos() {
    var a = parseFloat(lat.value.replace(',', '.')), o = parseFloat(lon.value.replace(',', '.'));
    if (isFinite(a) && isFinite(o) && Math.abs(a) <= 90 && Math.abs(o) <= 180) poner(a, o, true);
  }
  lat.addEventListener('change', desdeCampos);
  lon.addEventListener('change', desdeCampos);
  if (D.editar) poner(D.editar.lat, D.editar.lon, false);
})();
