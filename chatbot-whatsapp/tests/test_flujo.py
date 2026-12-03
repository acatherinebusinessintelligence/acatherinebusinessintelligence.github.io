"""Pruebas del flujo completo con Claude y WhatsApp simulados (no usan red ni credenciales).

    pytest -q
"""
import hashlib
import hmac
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ANTHROPIC_API_KEY", "prueba")


@pytest.fixture
def entorno(tmp_path, monkeypatch):
    import agenda, app, bot, config, store, whatsapp  # noqa: E401

    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(config, "OWNER_PHONE", "570000000000")
    monkeypatch.setattr(config, "WHATSAPP_APP_SECRET", "secreto")
    monkeypatch.setattr(config, "WHATSAPP_VERIFY_TOKEN", "verificar")
    store.iniciar()

    enviados = []

    async def enviar(tel, texto):
        enviados.append((tel, texto))
        return True

    monkeypatch.setattr(whatsapp, "enviar_texto", enviar)

    llamadas = []
    guion = []

    class FakeMessages:
        async def create(self, **kw):
            llamadas.append(json.loads(json.dumps(kw["messages"])))
            return guion.pop(0)(kw)

    monkeypatch.setattr(bot, "client", SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages())))
    return SimpleNamespace(app=app, bot=bot, store=store, agenda=agenda, enviados=enviados,
                           guion=guion, llamadas=llamadas)


def bloque(tipo, **kw):
    datos = {"type": tipo, **kw}
    return SimpleNamespace(**datos, model_dump=lambda **_: datos)


def respuesta(stop, *bloques):
    return SimpleNamespace(stop_reason=stop, content=list(bloques), usage={})


def webhook(texto, mid, tel="573001112233"):
    return {"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": tel, "profile": {"name": "Laura"}}],
        "messages": [{"id": mid, "from": tel, "type": "text", "text": {"body": texto}}],
    }}]}]}


def firmar(cuerpo: bytes) -> str:
    return "sha256=" + hmac.new(b"secreto", cuerpo, hashlib.sha256).hexdigest()


def test_verificacion_y_firma(entorno):
    from fastapi.testclient import TestClient
    c = TestClient(entorno.app.app)
    r = c.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "verificar", "hub.challenge": "123"})
    assert r.text == "123"
    assert c.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "x", "hub.challenge": "1"}).status_code == 403
    assert c.post("/webhook", content=b"{}", headers={"X-Hub-Signature-256": "sha256=malo"}).status_code == 401


def test_agenda_cita_y_avisa(entorno):
    libre = entorno.agenda.disponibles(dias=14)[0]["id"]
    entorno.guion += [
        lambda kw: respuesta("tool_use", bloque("tool_use", id="t1", name="ver_horarios", input={"dias": 7})),
        lambda kw: respuesta("end_turn", bloque("text", text="Tengo estos horarios...")),
        lambda kw: respuesta("tool_use", bloque("tool_use", id="t2", name="agendar_cita",
                                                input={"horario_id": libre, "nombre": "Laura", "tema": "Roadmap IA"})),
        lambda kw: respuesta("end_turn", bloque("text", text="¡Listo, quedó agendada!")),
    ]
    from fastapi.testclient import TestClient
    c = TestClient(entorno.app.app)
    for i, texto in enumerate(["Quiero una cita", "La primera"]):
        cuerpo = json.dumps(webhook(texto, f"m{i}")).encode()
        assert c.post("/webhook", content=cuerpo, headers={"X-Hub-Signature-256": firmar(cuerpo)}).status_code == 200

    al_cliente = [t for tel, t in entorno.enviados if tel == "573001112233"]
    assert al_cliente == ["Tengo estos horarios...", "¡Listo, quedó agendada!"]
    assert any("Cita agendada" in t for tel, t in entorno.enviados if tel == "570000000000")
    assert libre in entorno.store.horarios_ocupados()
    # El historial se conserva entre mensajes: la 3.ª llamada ya incluye el primer intercambio.
    assert len(entorno.llamadas[2]) == 5
    # Un webhook repetido por Meta no se procesa dos veces.
    cuerpo = json.dumps(webhook("La primera", "m1")).encode()
    c.post("/webhook", content=cuerpo, headers={"X-Hub-Signature-256": firmar(cuerpo)})
    assert len(entorno.llamadas) == 4


def test_prospecto_requiere_autorizacion(entorno):
    from bot import Resultado, ejecutar_herramienta
    datos = {"nombre": "Laura", "organizacion": "Agro SAS", "cargo": "Gerente", "correo": "", "servicio": "ia_aplicada",
             "necesidad": "Predecir demanda", "presupuesto": "", "urgencia": "media", "autorizo_datos": False}
    res = Resultado()
    assert "No guardado" in ejecutar_herramienta("guardar_prospecto", datos, "573001112233", res)
    assert entorno.store.leer_prospecto("573001112233") is None
    ejecutar_herramienta("guardar_prospecto", {**datos, "autorizo_datos": True}, "573001112233", res)
    assert entorno.store.leer_prospecto("573001112233")["organizacion"] == "Agro SAS"


def test_pasar_a_humano_y_comandos(entorno):
    entorno.guion += [
        lambda kw: respuesta("tool_use", bloque("tool_use", id="t1", name="pasar_a_humano",
                                                input={"motivo": "Invitación a conferencia", "resumen": "Evento en Medellín"})),
        lambda kw: respuesta("end_turn", bloque("text", text="Alejandra continuará por este chat.")),
    ]
    from fastapi.testclient import TestClient
    c = TestClient(entorno.app.app)

    def enviar(texto, mid, tel="573001112233"):
        cuerpo = json.dumps(webhook(texto, mid, tel)).encode()
        c.post("/webhook", content=cuerpo, headers={"X-Hub-Signature-256": firmar(cuerpo)})

    enviar("Quiero invitarla a un evento", "h1")
    enviar("¿Sigues ahí?", "h2")              # en modo humano: no llama a Claude, reenvía a la dueña
    assert len(entorno.llamadas) == 2
    assert any("¿Sigues ahí?" in t for tel, t in entorno.enviados if tel == "570000000000")

    enviar("/r 573001112233 Hola, soy Alejandra", "h3", tel="570000000000")
    assert ("573001112233", "Hola, soy Alejandra") in entorno.enviados
    enviar("/bot 573001112233", "h4", tel="570000000000")
    assert entorno.store.leer_conversacion("573001112233")[1] == "bot"
