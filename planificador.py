# -*- coding: utf-8 -*-
"""Planificador de viajes de RUTA VE.

Dado un origen y un destino (coordenadas) busca, sobre la red cargada por los
administradores, cómo ir en transporte público:

  * viajes directos: una sola ruta que pase cerca del origen y, más adelante en
    su recorrido, cerca del destino;
  * viajes con un transbordo: dos rutas que se cruzan (o pasan a pocos metros).

No usa calles ni tráfico: trabaja con las paradas registradas y distancias en
línea recta, así que los tiempos son *estimaciones de referencia*, no promesas.
Se mantiene sin dependencias de base de datos para poder probarlo aislado.

Una "línea" es una ruta en un sentido::

    {"ruta": {"id", "codigo", "nombre", "color", "frecuencia_min"},
     "sentido": "ida" | "vuelta",
     "paradas": [{"id", "nombre", "lat", "lon"}, ...]}   # en orden de recorrido
"""
from __future__ import annotations

import math

VEL_BUS_M_MIN_DEFECTO = 18 * 1000 / 60     # 18 km/h en ciudad
VEL_CAMINAR_M_MIN_DEFECTO = 75             # ~4,5 km/h
ESPERA_DEFECTO_MIN = 8                     # si la ruta no tiene frecuencia registrada
FACTOR_RODEO = 1.25                        # la calle real es más larga que la línea recta
MAX_DIRECTOS_ANTES_DE_OMITIR_TRANSBORDOS = 3


def distancia_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distancia en metros entre dos coordenadas (haversine)."""
    radio = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * radio * math.asin(math.sqrt(a))


def _acumuladas(paradas: list[dict]) -> list[float]:
    """Metros recorridos desde la primera parada hasta cada parada."""
    total, acumuladas = 0.0, [0.0]
    for anterior, actual in zip(paradas, paradas[1:]):
        total += distancia_m(anterior["lat"], anterior["lon"], actual["lat"], actual["lon"])
        acumuladas.append(total)
    return acumuladas


def _cercanas(paradas: list[dict], lat: float, lon: float, radio_m: float) -> list[tuple[int, float]]:
    """Índices de paradas dentro del radio, con su distancia."""
    cerca = []
    for i, p in enumerate(paradas):
        d = distancia_m(lat, lon, p["lat"], p["lon"])
        if d <= radio_m:
            cerca.append((i, d))
    return cerca


def _punto(parada: dict, caminar_m: float | None = None) -> dict:
    datos = {"id": parada["id"], "nombre": parada["nombre"], "lat": parada["lat"], "lon": parada["lon"]}
    if caminar_m is not None:
        datos["caminar_m"] = round(caminar_m)
    return datos


def _tramo(linea: dict, acumuladas: list[float], i: int, j: int, caminar_subida: float | None,
           caminar_bajada: float | None) -> dict:
    paradas = linea["paradas"]
    ruta = linea["ruta"]
    return {
        "ruta": {k: ruta[k] for k in ("id", "codigo", "nombre", "color", "frecuencia_min")},
        "sentido": linea["sentido"],
        "sube": _punto(paradas[i], caminar_subida),
        "baja": _punto(paradas[j], caminar_bajada),
        "paradas_intermedias": j - i - 1,
        "viaje_m": round((acumuladas[j] - acumuladas[i]) * FACTOR_RODEO),
        "recorrido": [[p["lat"], p["lon"]] for p in paradas[i:j + 1]],
    }


def _espera(linea: dict) -> tuple[float, bool]:
    """Espera media (la mitad de la frecuencia) y si el dato es real o supuesto."""
    f = linea["ruta"].get("frecuencia_min")
    if f:
        return f / 2, True
    return ESPERA_DEFECTO_MIN, False


def _directos(lineas, origen, destino, radio_m, v_bus, v_pie):
    resultados = []
    for linea in lineas:
        paradas = linea["paradas"]
        if len(paradas) < 2:
            continue
        sube = _cercanas(paradas, origen[0], origen[1], radio_m)
        baja = _cercanas(paradas, destino[0], destino[1], radio_m)
        if not sube or not baja:
            continue
        acum = _acumuladas(paradas)
        mejor = None
        for i, d_o in sube:
            for j, d_d in baja:
                if j <= i:
                    continue
                viaje = (acum[j] - acum[i]) * FACTOR_RODEO
                tiempo_pie = (d_o + d_d) / v_pie
                total = tiempo_pie + viaje / v_bus
                if mejor is None or total < mejor[0]:
                    mejor = (total, i, j, d_o, d_d)
        if mejor is None:
            continue
        _, i, j, d_o, d_d = mejor
        espera, espera_real = _espera(linea)
        tramo = _tramo(linea, acum, i, j, d_o, d_d)
        viaje_m = tramo["viaje_m"]
        tiempo = (d_o + d_d) / v_pie + viaje_m / v_bus + espera
        resultados.append({
            "tipo": "directo",
            "transbordos": 0,
            "tiempo_min": max(1, round(tiempo)),
            "caminata_m": round(d_o + d_d),
            "viaje_m": viaje_m,
            "espera_min": round(espera),
            "espera_estimada": not espera_real,
            "tramos": [tramo],
            "caminata_transbordo_m": 0,
        })
    return resultados


def _con_transbordo(lineas, origen, destino, radio_m, radio_trans_m, v_bus, v_pie):
    # Solo interesan líneas que salgan cerca del origen (A) o lleguen cerca del destino (B).
    candidatas_a, candidatas_b = [], []
    for linea in lineas:
        if len(linea["paradas"]) < 2:
            continue
        sube = _cercanas(linea["paradas"], origen[0], origen[1], radio_m)
        baja = _cercanas(linea["paradas"], destino[0], destino[1], radio_m)
        if sube:
            candidatas_a.append((linea, sube, _acumuladas(linea["paradas"])))
        if baja:
            candidatas_b.append((linea, baja, _acumuladas(linea["paradas"])))

    por_par: dict[tuple, dict] = {}
    for linea_a, sube_a, acum_a in candidatas_a:
        for linea_b, baja_b, acum_b in candidatas_b:
            if linea_a["ruta"]["id"] == linea_b["ruta"]["id"]:
                continue
            pa, pb = linea_a["paradas"], linea_b["paradas"]
            mejor = None
            for i, d_o in sube_a:
                for m, d_d in baja_b:
                    for k in range(i + 1, len(pa)):
                        for l in range(0, m):
                            d_t = distancia_m(pa[k]["lat"], pa[k]["lon"], pb[l]["lat"], pb[l]["lon"])
                            if d_t > radio_trans_m:
                                continue
                            viaje_a = (acum_a[k] - acum_a[i]) * FACTOR_RODEO
                            viaje_b = (acum_b[m] - acum_b[l]) * FACTOR_RODEO
                            total = (d_o + d_t + d_d) / v_pie + (viaje_a + viaje_b) / v_bus
                            if mejor is None or total < mejor[0]:
                                mejor = (total, i, k, l, m, d_o, d_t, d_d)
            if mejor is None:
                continue
            _, i, k, l, m, d_o, d_t, d_d = mejor
            esp_a, real_a = _espera(linea_a)
            esp_b, real_b = _espera(linea_b)
            tramo_a = _tramo(linea_a, acum_a, i, k, d_o, None)
            tramo_b = _tramo(linea_b, acum_b, l, m, d_t, d_d)
            tiempo = ((d_o + d_t + d_d) / v_pie
                      + (tramo_a["viaje_m"] + tramo_b["viaje_m"]) / v_bus + esp_a + esp_b)
            clave = (linea_a["ruta"]["id"], linea_b["ruta"]["id"])
            resultado = {
                "tipo": "transbordo",
                "transbordos": 1,
                "tiempo_min": max(1, round(tiempo)),
                "caminata_m": round(d_o + d_t + d_d),
                "viaje_m": tramo_a["viaje_m"] + tramo_b["viaje_m"],
                "espera_min": round(esp_a + esp_b),
                "espera_estimada": not (real_a and real_b),
                "tramos": [tramo_a, tramo_b],
                "caminata_transbordo_m": round(d_t),
            }
            if clave not in por_par or resultado["tiempo_min"] < por_par[clave]["tiempo_min"]:
                por_par[clave] = resultado
    return list(por_par.values())


def planificar(lineas: list[dict], origen: tuple[float, float], destino: tuple[float, float],
               radio_m: float = 500, radio_transbordo_m: float = 200, max_resultados: int = 5,
               vel_bus_m_min: float = VEL_BUS_M_MIN_DEFECTO,
               vel_pie_m_min: float = VEL_CAMINAR_M_MIN_DEFECTO) -> dict:
    """Devuelve ``{"opciones": [...], "mensaje": str | None}``.

    Las opciones directas van primero; los viajes con transbordo solo se
    calculan si hay pocos directos. Dentro de cada grupo, de menor a mayor tiempo.
    """
    caminar_directo = distancia_m(origen[0], origen[1], destino[0], destino[1])
    if caminar_directo < 150:
        return {"opciones": [], "mensaje": "El origen y el destino están a menos de 150 metros: "
                                           "se llega caminando."}

    directos = _directos(lineas, origen, destino, radio_m, vel_bus_m_min, vel_pie_m_min)
    directos.sort(key=lambda o: (o["tiempo_min"], o["caminata_m"]))

    opciones = list(directos)
    if len(directos) < MAX_DIRECTOS_ANTES_DE_OMITIR_TRANSBORDOS:
        trans = _con_transbordo(lineas, origen, destino, radio_m, radio_transbordo_m,
                                vel_bus_m_min, vel_pie_m_min)
        trans.sort(key=lambda o: (o["tiempo_min"], o["caminata_m"]))
        opciones.extend(trans)

    opciones = opciones[:max_resultados]
    mensaje = None
    if not opciones:
        hay_origen = any(_cercanas(l["paradas"], origen[0], origen[1], radio_m) for l in lineas)
        hay_destino = any(_cercanas(l["paradas"], destino[0], destino[1], radio_m) for l in lineas)
        if not hay_origen and not hay_destino:
            mensaje = "No hay paradas registradas cerca del origen ni del destino."
        elif not hay_origen:
            mensaje = "No hay paradas registradas cerca del origen."
        elif not hay_destino:
            mensaje = "No hay paradas registradas cerca del destino."
        else:
            mensaje = ("Hay paradas cerca de ambos puntos, pero ninguna combinación de rutas "
                       "los conecta (ni con un transbordo).")
    return {"opciones": opciones, "mensaje": mensaje}


def paradas_cercanas(paradas: list[dict], lat: float, lon: float, radio_m: float = 600,
                     limite: int = 10) -> list[dict]:
    """Paradas dentro del radio, de la más cercana a la más lejana."""
    cerca = []
    for p in paradas:
        d = distancia_m(lat, lon, p["lat"], p["lon"])
        if d <= radio_m:
            cerca.append({**p, "distancia_m": round(d)})
    cerca.sort(key=lambda p: p["distancia_m"])
    return cerca[:limite]
