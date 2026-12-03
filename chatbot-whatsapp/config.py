"""Configuración leída de variables de entorno (archivo .env en desarrollo)."""
import os

from dotenv import load_dotenv

load_dotenv()


def _ints(valor: str) -> list[int]:
    return [int(x) for x in valor.split(",") if x.strip()]


WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "")
GRAPH_API_VERSION = os.getenv("GRAPH_API_VERSION", "v23.0")

CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
CLAUDE_EFFORT = os.getenv("CLAUDE_EFFORT", "low")

OWNER_PHONE = os.getenv("OWNER_PHONE", "")

TIMEZONE = os.getenv("TIMEZONE", "America/Bogota")
AGENDA_DIAS = _ints(os.getenv("AGENDA_DIAS", "0,1,2,3,4"))
AGENDA_HORAS = _ints(os.getenv("AGENDA_HORAS", "9,11,14,16"))
AGENDA_DURACION_MIN = int(os.getenv("AGENDA_DURACION_MIN", "30"))

DB_PATH = os.getenv("DB_PATH", "chatbot.db")

# Una conversación inactiva más de este tiempo empieza de cero (la ficha del cliente se conserva).
SESION_HORAS = 24
