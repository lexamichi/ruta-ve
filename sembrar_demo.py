# -*- coding: utf-8 -*-
"""Carga una red de DEMOSTRACIÓN para probar el sistema.

    python sembrar_demo.py

Las rutas, paradas, coordenadas y tarifas son inventadas y sirven solo para ver
el sistema funcionando: no representan el transporte real de Barquisimeto. Todo
queda marcado como "sin verificar". Antes del piloto, bórralo desde el panel de
administración y carga los datos del levantamiento en campo.

No hace nada si ya existen rutas (usa --forzar para agregarlas igual).
"""
from __future__ import annotations

import argparse
import secrets
import sys

import base_datos as bd

CENTRO = (10.0700, -69.3500)

PARADAS = {
    # clave: (nombre, referencia, latitud, longitud)
    "oeste1": ("Demo · Terminal Oeste", "Dato de demostración", 10.0700, -69.4000),
    "oeste2": ("Demo · Av. Oeste 1", "Dato de demostración", 10.0702, -69.3875),
    "oeste3": ("Demo · Av. Oeste 2", "Dato de demostración", 10.0699, -69.3750),
    "oeste4": ("Demo · Plaza Central", "Dato de demostración", 10.0701, -69.3625),
    "cruce":  ("Demo · Cruce Central", "Dato de demostración", 10.0700, -69.3500),
    "este1":  ("Demo · Av. Este 1", "Dato de demostración", 10.0703, -69.3375),
    "este2":  ("Demo · Av. Este 2", "Dato de demostración", 10.0698, -69.3250),
    "este3":  ("Demo · Universidad", "Dato de demostración", 10.0701, -69.3125),
    "enlace": ("Demo · Enlace Este", "Dato de demostración", 10.0700, -69.3000),
    "norte3": ("Demo · Norte Alto", "Dato de demostración", 10.1300, -69.3501),
    "norte2": ("Demo · Norte Medio", "Dato de demostración", 10.1100, -69.3498),
    "norte1": ("Demo · Norte Bajo", "Dato de demostración", 10.0900, -69.3502),
    "sur1":   ("Demo · Sur Bajo", "Dato de demostración", 10.0500, -69.3499),
    "sur2":   ("Demo · Sur Medio", "Dato de demostración", 10.0300, -69.3501),
    "sur3":   ("Demo · Terminal Sur", "Dato de demostración", 10.0150, -69.3500),
    "sub1":   ("Demo · Barrio Lejano 1", "Dato de demostración", 10.0950, -69.2800),
    "sub2":   ("Demo · Barrio Lejano 2", "Dato de demostración", 10.1200, -69.2600),
    "sub3":   ("Demo · Poblado Lejano", "Dato de demostración", 10.1500, -69.2450),
}

RUTAS = [
    {"codigo": "D1", "nombre": "Demo: Terminal Oeste – Enlace Este", "tipo": "urbana", "color": "#0B5FFF",
     "frecuencia_min": 10, "horario_inicio": "05:30", "horario_fin": "21:00",
     "ida": ["oeste1", "oeste2", "oeste3", "oeste4", "cruce", "este1", "este2", "este3", "enlace"],
     "tarifa": (0.50, "USD")},
    {"codigo": "D2", "nombre": "Demo: Norte Alto – Terminal Sur", "tipo": "urbana", "color": "#E4572E",
     "frecuencia_min": 15, "horario_inicio": "06:00", "horario_fin": "20:00",
     "ida": ["norte3", "norte2", "norte1", "cruce", "sur1", "sur2", "sur3"],
     "tarifa": (0.50, "USD")},
    {"codigo": "S3", "nombre": "Demo: Enlace Este – Poblado Lejano", "tipo": "suburbana", "color": "#1B9E77",
     "frecuencia_min": 30, "horario_inicio": "06:00", "horario_fin": "18:30",
     "ida": ["enlace", "sub1", "sub2", "sub3"],
     "tarifa": (1.00, "USD")},
]


def sembrar(forzar: bool = False) -> bool:
    bd.inicializar()
    if bd.listar_rutas(solo_activas=False) and not forzar:
        return False
    ids = {k: bd.crear_parada(n, ref, la, lo) for k, (n, ref, la, lo) in PARADAS.items()}
    for r in RUTAS:
        ruta_id = bd.crear_ruta({
            "codigo": r["codigo"], "nombre": r["nombre"],
            "descripcion": "Ruta de demostración con datos inventados. Reemplázala por los datos del levantamiento.",
            "tipo": r["tipo"], "color": r["color"], "frecuencia_min": r["frecuencia_min"],
            "horario_inicio": r["horario_inicio"], "horario_fin": r["horario_fin"], "activa": 1})
        bd.guardar_paradas_ruta(ruta_id, "ida", [ids[k] for k in r["ida"]])
        bd.guardar_paradas_ruta(ruta_id, "vuelta", [ids[k] for k in reversed(r["ida"])])
        monto, moneda = r["tarifa"]
        bd.registrar_tarifa(ruta_id, monto, moneda, "general", "reportada", "DATO DE DEMOSTRACIÓN", bd.hoy())
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="Carga datos de demostración de RUTA VE")
    ap.add_argument("--forzar", action="store_true", help="agregar aunque ya existan rutas")
    ap.add_argument("--conductor", action="store_true", help="crear también la cuenta 'conductor.demo'")
    args = ap.parse_args()
    if not sembrar(args.forzar):
        print("Ya hay rutas cargadas; no se hizo nada (usa --forzar para agregar igualmente).")
        return 1
    print(f"Listo: {len(RUTAS)} rutas y {len(PARADAS)} paradas de demostración.")
    if args.conductor and bd.obtener_usuario_por_nombre("conductor.demo") is None:
        clave = secrets.token_urlsafe(8)
        bd.crear_usuario("conductor.demo", clave, "conductor", "Conductor de demostración")
        print(f"Cuenta conductor.demo creada con contraseña: {clave}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
