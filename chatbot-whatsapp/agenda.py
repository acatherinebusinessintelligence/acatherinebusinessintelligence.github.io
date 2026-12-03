"""Horarios disponibles para la llamada de diagnóstico.

Versión simple: los horarios salen de la configuración (días y horas) y las reservas se guardan en SQLite.
Para sincronizar con Google Calendar, reemplaza `disponibles()` y `reservar()` por llamadas a su API.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import config
import store

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]


def ahora() -> datetime:
    return datetime.now(ZoneInfo(config.TIMEZONE))


def legible(inicio: datetime) -> str:
    hora = inicio.strftime("%I:%M %p").lstrip("0").replace("AM", "a. m.").replace("PM", "p. m.")
    return f"{DIAS[inicio.weekday()]} {inicio.day} de {MESES[inicio.month - 1]}, {hora}"


def disponibles(dias: int = 7, maximo: int = 8, desde: datetime | None = None) -> list[dict]:
    """Próximos horarios libres, con al menos 2 horas de anticipación."""
    desde = desde or ahora()
    limite = desde + timedelta(hours=2)
    ocupados = store.horarios_ocupados()
    libres = []
    for d in range(dias + 1):
        dia = (desde + timedelta(days=d)).date()
        if dia.weekday() not in config.AGENDA_DIAS:
            continue
        for h in config.AGENDA_HORAS:
            inicio = datetime(dia.year, dia.month, dia.day, h, tzinfo=ZoneInfo(config.TIMEZONE))
            if inicio > limite and inicio.isoformat() not in ocupados:
                libres.append({"id": inicio.isoformat(), "texto": legible(inicio)})
                if len(libres) >= maximo:
                    return libres
    return libres


def es_horario_valido(inicio_iso: str) -> bool:
    try:
        inicio = datetime.fromisoformat(inicio_iso)
    except ValueError:
        return False
    return any(s["id"] == inicio.isoformat() for s in disponibles(dias=30, maximo=1000))
