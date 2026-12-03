"""Cliente mínimo de la WhatsApp Cloud API de Meta: firma del webhook, lectura de mensajes y envío."""
import hashlib
import hmac
import logging

import httpx2 as httpx

import config

log = logging.getLogger("whatsapp")
LIMITE_CARACTERES = 4000  # WhatsApp admite 4096 por mensaje de texto


def firma_valida(cuerpo: bytes, encabezado: str | None) -> bool:
    """Verifica X-Hub-Signature-256 con el secreto de la app. Sin secreto configurado, solo en desarrollo."""
    if not config.WHATSAPP_APP_SECRET:
        log.warning("WHATSAPP_APP_SECRET vacío: no se verifica la firma (solo aceptable en desarrollo)")
        return True
    if not encabezado or not encabezado.startswith("sha256="):
        return False
    esperado = hmac.new(config.WHATSAPP_APP_SECRET.encode(), cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, encabezado.removeprefix("sha256="))


def extraer_mensajes(payload: dict) -> list[dict]:
    """Convierte el webhook de Meta en una lista simple de mensajes entrantes."""
    salida = []
    for entrada in payload.get("entry", []):
        for cambio in entrada.get("changes", []):
            valor = cambio.get("value", {})
            nombres = {c.get("wa_id"): c.get("profile", {}).get("name", "") for c in valor.get("contacts", [])}
            for m in valor.get("messages", []):
                tipo = m.get("type")
                if tipo == "text":
                    texto = m["text"]["body"]
                elif tipo == "button":
                    texto = m["button"].get("text", "")
                elif tipo == "interactive":
                    i = m["interactive"]
                    texto = (i.get("button_reply") or i.get("list_reply") or {}).get("title", "")
                else:
                    texto = None  # audio, imagen, sticker, ubicación...
                salida.append({
                    "id": m["id"],
                    "telefono": m["from"],
                    "nombre": nombres.get(m["from"], ""),
                    "tipo": tipo,
                    "texto": texto,
                })
    return salida


def _partir(texto: str) -> list[str]:
    partes = []
    while len(texto) > LIMITE_CARACTERES:
        corte = texto.rfind("\n", 0, LIMITE_CARACTERES)
        corte = corte if corte > 0 else LIMITE_CARACTERES
        partes.append(texto[:corte])
        texto = texto[corte:].lstrip()
    return partes + [texto] if texto else partes


async def enviar_texto(telefono: str, texto: str) -> bool:
    """Envía texto libre. Meta solo lo entrega si el destinatario escribió en las últimas 24 h."""
    url = f"https://graph.facebook.com/{config.GRAPH_API_VERSION}/{config.WHATSAPP_PHONE_NUMBER_ID}/messages"
    ok = True
    async with httpx.AsyncClient(timeout=20) as http:
        for parte in _partir(texto):
            r = await http.post(
                url,
                headers={"Authorization": f"Bearer {config.WHATSAPP_TOKEN}"},
                json={"messaging_product": "whatsapp", "to": telefono, "type": "text",
                      "text": {"body": parte, "preview_url": False}},
            )
            if r.status_code >= 300:
                ok = False
                log.error("Error enviando a %s: %s %s", telefono, r.status_code, r.text)
    return ok
