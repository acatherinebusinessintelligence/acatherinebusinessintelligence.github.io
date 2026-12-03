"""Persistencia en SQLite: historial, prospectos, citas, modo humano y mensajes ya procesados."""
import json
import sqlite3
import time
from contextlib import closing

import config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS conversaciones (
    telefono TEXT PRIMARY KEY,
    mensajes TEXT NOT NULL,          -- historial en formato de la API de Claude (JSON)
    modo TEXT NOT NULL DEFAULT 'bot', -- 'bot' o 'humano'
    actualizado REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS prospectos (
    telefono TEXT PRIMARY KEY,
    nombre TEXT, organizacion TEXT, cargo TEXT, correo TEXT,
    servicio TEXT, necesidad TEXT, presupuesto TEXT, urgencia TEXT,
    consentimiento INTEGER NOT NULL DEFAULT 0,
    actualizado REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS citas (
    inicio TEXT PRIMARY KEY,         -- ISO 8601 con zona horaria: un horario, una cita
    telefono TEXT NOT NULL,
    nombre TEXT, tema TEXT,
    creado REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS procesados (
    mensaje_id TEXT PRIMARY KEY,
    creado REAL NOT NULL
);
"""


def conectar() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def iniciar() -> None:
    with closing(conectar()) as conn, conn:
        conn.executescript(ESQUEMA)


def ya_procesado(mensaje_id: str) -> bool:
    """Marca el mensaje como procesado; devuelve True si ya lo estaba (Meta reintenta webhooks)."""
    with closing(conectar()) as conn, conn:
        try:
            conn.execute("INSERT INTO procesados VALUES (?, ?)", (mensaje_id, time.time()))
            return False
        except sqlite3.IntegrityError:
            return True


# ---------- conversaciones ----------

def leer_conversacion(telefono: str) -> tuple[list, str, float]:
    with closing(conectar()) as conn:
        fila = conn.execute("SELECT * FROM conversaciones WHERE telefono = ?", (telefono,)).fetchone()
    if not fila:
        return [], "bot", 0.0
    return json.loads(fila["mensajes"]), fila["modo"], fila["actualizado"]


def guardar_conversacion(telefono: str, mensajes: list, modo: str | None = None) -> None:
    with closing(conectar()) as conn, conn:
        actual = conn.execute("SELECT modo FROM conversaciones WHERE telefono = ?", (telefono,)).fetchone()
        modo = modo or (actual["modo"] if actual else "bot")
        conn.execute(
            "INSERT OR REPLACE INTO conversaciones VALUES (?, ?, ?, ?)",
            (telefono, json.dumps(mensajes, ensure_ascii=False), modo, time.time()),
        )


def cambiar_modo(telefono: str, modo: str) -> None:
    with closing(conectar()) as conn, conn:
        conn.execute(
            "INSERT INTO conversaciones VALUES (?, '[]', ?, ?) "
            "ON CONFLICT(telefono) DO UPDATE SET modo = excluded.modo",
            (telefono, modo, time.time()),
        )


def en_modo_humano() -> list[str]:
    with closing(conectar()) as conn:
        return [f["telefono"] for f in conn.execute("SELECT telefono FROM conversaciones WHERE modo = 'humano'")]


# ---------- prospectos ----------

CAMPOS_PROSPECTO = ["nombre", "organizacion", "cargo", "correo", "servicio", "necesidad", "presupuesto", "urgencia"]


def guardar_prospecto(telefono: str, datos: dict, consentimiento: bool) -> None:
    """Combina con lo ya guardado: un campo vacío no borra un valor anterior."""
    anterior = leer_prospecto(telefono) or {}
    fila = {c: (datos.get(c) or "").strip() or anterior.get(c, "") for c in CAMPOS_PROSPECTO}
    with closing(conectar()) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO prospectos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (telefono, *[fila[c] for c in CAMPOS_PROSPECTO], int(consentimiento), time.time()),
        )


def leer_prospecto(telefono: str) -> dict | None:
    with closing(conectar()) as conn:
        fila = conn.execute("SELECT * FROM prospectos WHERE telefono = ?", (telefono,)).fetchone()
    return dict(fila) if fila else None


# ---------- citas ----------

def horarios_ocupados() -> set[str]:
    with closing(conectar()) as conn:
        return {f["inicio"] for f in conn.execute("SELECT inicio FROM citas")}


def reservar(inicio: str, telefono: str, nombre: str, tema: str) -> bool:
    with closing(conectar()) as conn, conn:
        try:
            conn.execute("INSERT INTO citas VALUES (?, ?, ?, ?, ?)", (inicio, telefono, nombre, tema, time.time()))
            return True
        except sqlite3.IntegrityError:
            return False


def citas_de(telefono: str) -> list[dict]:
    with closing(conectar()) as conn:
        filas = conn.execute("SELECT * FROM citas WHERE telefono = ? ORDER BY inicio", (telefono,))
        return [dict(f) for f in filas]
