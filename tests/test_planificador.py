import planificador as p


def linea(id_, codigo, puntos, sentido="ida", freq=10):
    return {"ruta": {"id": id_, "codigo": codigo, "nombre": codigo, "color": "#000000", "frecuencia_min": freq},
            "sentido": sentido,
            "paradas": [{"id": id_ * 100 + i, "nombre": f"{codigo}-{i}", "lat": la, "lon": lo}
                        for i, (la, lo) in enumerate(puntos)]}


# Una avenida de oeste a este, con una parada cada ~1,1 km
AV = [(10.0, -69.40 + 0.01 * i) for i in range(10)]
# Otra de sur a norte que cruza la primera en la parada 5
CR = [(9.95 + 0.01 * i, -69.35) for i in range(10)]


def test_distancia_conocida():
    assert abs(p.distancia_m(10.0, -69.0, 10.0, -69.01) - 1095) < 15


def test_directo_respeta_el_sentido():
    ida, vuelta = linea(1, "A", AV), linea(1, "A", list(reversed(AV)), "vuelta")
    r = p.planificar([ida, vuelta], (10.0, -69.40), (10.0, -69.32))
    assert len(r["opciones"]) == 1
    op = r["opciones"][0]
    assert op["transbordos"] == 0 and op["tramos"][0]["sentido"] == "ida"
    assert op["tramos"][0]["paradas_intermedias"] == 7
    # al revés, debe usar el sentido de vuelta
    r2 = p.planificar([ida, vuelta], (10.0, -69.32), (10.0, -69.40))
    assert r2["opciones"][0]["tramos"][0]["sentido"] == "vuelta"


def test_solo_un_sentido_no_sirve_al_reves():
    r = p.planificar([linea(1, "A", AV)], (10.0, -69.32), (10.0, -69.40))
    assert r["opciones"] == []
    assert "conecta" in r["mensaje"]


def test_transbordo_en_el_cruce():
    r = p.planificar([linea(1, "A", AV), linea(2, "B", CR)], (10.0, -69.40), (10.04, -69.35))
    assert r["opciones"], r["mensaje"]
    op = r["opciones"][0]
    assert op["tipo"] == "transbordo" and op["transbordos"] == 1
    assert [t["ruta"]["codigo"] for t in op["tramos"]] == ["A", "B"]


def test_directo_evita_calcular_transbordos_si_hay_varios():
    lineas = [linea(i, f"R{i}", AV) for i in range(1, 4)] + [linea(9, "B", CR)]
    r = p.planificar(lineas, (10.0, -69.40), (10.0, -69.32))
    assert all(o["transbordos"] == 0 for o in r["opciones"])


def test_sin_paradas_cerca_explica_por_que():
    r = p.planificar([linea(1, "A", AV)], (11.0, -69.40), (10.0, -69.32))
    assert r["opciones"] == [] and "origen" in r["mensaje"]
    r = p.planificar([linea(1, "A", AV)], (11.0, -69.40), (12.0, -69.32))
    assert "origen ni del destino" in r["mensaje"]


def test_origen_y_destino_casi_iguales():
    r = p.planificar([linea(1, "A", AV)], (10.0, -69.40), (10.0005, -69.4005))
    assert r["opciones"] == [] and "caminando" in r["mensaje"]


def test_espera_supuesta_si_no_hay_frecuencia():
    r = p.planificar([linea(1, "A", AV, freq=None)], (10.0, -69.40), (10.0, -69.32))
    op = r["opciones"][0]
    assert op["espera_estimada"] is True and op["espera_min"] == p.ESPERA_DEFECTO_MIN


def test_paradas_cercanas_ordenadas():
    paradas = [{"id": i, "nombre": str(i), "lat": la, "lon": lo} for i, (la, lo) in enumerate(AV)]
    cerca = p.paradas_cercanas(paradas, 10.0, -69.395, radio_m=1500)
    assert [c["id"] for c in cerca][:2] in ([0, 1], [1, 0])
    assert cerca == sorted(cerca, key=lambda c: c["distancia_m"])
