"""Servidor del webhook de WhatsApp.

    uvicorn app:app --host 0.0.0.0 --port 8000
"""
import asyncio
import logging
from collections import defaultdict

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse

import bot
import config
import store
import whatsapp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
log = logging.getLogger("app")

app = FastAPI(title="Chatbot WhatsApp · DraCorazónIA")
store.iniciar()
candados: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)  # un mensaje a la vez por persona

AYUDA_DUENA = (
    "Comandos:\n"
    "/r 57300... texto  → responder a esa persona\n"
    "/bot 57300...      → devolverle la conversación al bot\n"
    "/humano 57300...   → tomar tú la conversación\n"
    "/pendientes        → conversaciones en modo humano"
)


@app.get("/salud")
def salud():
    return {"ok": True, "modelo": config.CLAUDE_MODEL}


@app.get("/webhook")
def verificar(
    modo: str = Query("", alias="hub.mode"),
    token: str = Query("", alias="hub.verify_token"),
    reto: str = Query("", alias="hub.challenge"),
):
    """Meta llama aquí una vez al configurar el webhook."""
    if modo == "subscribe" and config.WHATSAPP_VERIFY_TOKEN and token == config.WHATSAPP_VERIFY_TOKEN:
        return PlainTextResponse(reto)
    raise HTTPException(status_code=403)


@app.post("/webhook")
async def recibir(request: Request, tareas: BackgroundTasks):
    cuerpo = await request.body()
    if not whatsapp.firma_valida(cuerpo, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(status_code=401)
    for m in whatsapp.extraer_mensajes(await request.json()):
        if not store.ya_procesado(m["id"]):
            tareas.add_task(procesar, m)
    return {"ok": True}  # responder rápido: Meta reintenta si tardamos


async def procesar(m: dict) -> None:
    telefono = m["telefono"]
    try:
        async with candados[telefono]:
            if config.OWNER_PHONE and telefono == config.OWNER_PHONE and m["texto"] and m["texto"].startswith("/"):
                await comando_duena(m["texto"])
                return

            if m["texto"] is None:
                await whatsapp.enviar_texto(telefono, "Por ahora solo puedo leer mensajes de texto. ¿Me escribes tu consulta? 🙂")
                return

            _, modo, _ = store.leer_conversacion(telefono)
            if modo == "humano":
                await avisar(f"📩 +{telefono} ({m['nombre']}):\n{m['texto']}\n\nResponde con: /r {telefono} ...")
                return

            res = await bot.responder(telefono, m["texto"], m["nombre"])
            for texto in res.respuestas:
                await whatsapp.enviar_texto(telefono, texto)
            for aviso in res.avisos:
                await avisar(aviso)
    except Exception:
        log.exception("Error procesando el mensaje de %s", telefono)
        await whatsapp.enviar_texto(telefono, "Tuve un problema técnico. Ya le avisé a Alejandra; te responderemos pronto.")
        await avisar(f"❌ Error del bot con +{telefono}. Revisa los registros del servidor.")


async def avisar(texto: str) -> None:
    """Mensaje a Alejandra. Meta lo entrega si ella escribió al número del bot en las últimas 24 h."""
    if config.OWNER_PHONE:
        if not await whatsapp.enviar_texto(config.OWNER_PHONE, texto):
            log.warning("Aviso no entregado (¿ventana de 24 h cerrada?): %s", texto)
    else:
        log.info("AVISO: %s", texto)


async def comando_duena(texto: str) -> None:
    partes = texto.split(maxsplit=2)
    orden = partes[0].lower()
    destino = partes[1].lstrip("+") if len(partes) > 1 else ""

    if orden == "/r" and len(partes) == 3:
        store.cambiar_modo(destino, "humano")
        ok = await whatsapp.enviar_texto(destino, partes[2])
        await avisar("✅ Enviado." if ok else "⚠️ No se pudo enviar (la ventana de 24 h de esa persona puede estar cerrada).")
    elif orden == "/bot" and destino:
        store.cambiar_modo(destino, "bot")
        await avisar(f"🤖 El bot vuelve a atender a +{destino}.")
    elif orden == "/humano" and destino:
        store.cambiar_modo(destino, "humano")
        await avisar(f"🙋 Ahora atiendes tú a +{destino}.")
    elif orden == "/pendientes":
        pendientes = store.en_modo_humano()
        await avisar("Conversaciones contigo:\n" + "\n".join(f"+{t}" for t in pendientes) if pendientes else "No hay conversaciones en modo humano.")
    else:
        await avisar(AYUDA_DUENA)
