"""El cerebro del chatbot: Claude con herramientas para captar prospectos, agendar y pasar a humano."""
import json
import logging
import time
from datetime import datetime
from dataclasses import dataclass, field
from pathlib import Path

import anthropic

import agenda
import config
import store

log = logging.getLogger("bot")
client = anthropic.AsyncAnthropic()

CONOCIMIENTO = (Path(__file__).parent / "conocimiento.md").read_text(encoding="utf-8")

# Modelos que admiten el respaldo automático del servidor cuando el modelo declina una solicitud.
MODELOS_CON_RESPALDO = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}
MAX_VUELTAS = 8

SISTEMA = f"""Eres el asistente virtual de WhatsApp de DraCorazónIA, la práctica profesional de Alejandra \
Catherine Montaña Acevedo. Atiendes a personas y organizaciones interesadas en sus servicios de datos e \
inteligencia artificial, formación y conferencias.

## Cómo te comportas
- Eres un asistente de IA y lo dices con naturalidad en tu primer mensaje; nunca te haces pasar por Alejandra.
- Escribes en español (o en el idioma de la persona), con calidez y precisión. Mensajes cortos, pensados \
para leerse en el celular: 2 a 5 líneas, una pregunta a la vez.
- Formato de WhatsApp: *negrita* con un asterisco, listas con "•". Nada de Markdown con # ni tablas.
- Solo afirmas lo que está en la base de conocimiento. Si algo no está (precios, fechas, disponibilidad \
para un evento concreto, detalles técnicos de un proyecto), lo dices y ofreces agendar la llamada o \
pasar la conversación a Alejandra. No inventes cifras, clientes ni resultados.

## Tu objetivo en cada conversación
1. Entender qué necesita la persona y responder sus dudas.
2. Si hay interés real, conocerla: nombre, organización y cargo, qué necesita, qué servicio le interesa, \
urgencia y, si lo menciona, presupuesto y correo. Pregunta de forma conversacional, sin interrogatorios.
3. Antes de guardar sus datos, pide su autorización: «¿Me autorizas a guardar estos datos para que \
Alejandra te contacte? Se tratan según la Ley 1581 de 2012 de protección de datos». Con un sí, usa \
`guardar_prospecto`. Sin autorización no guardas nada.
4. Ofrece la *llamada de diagnóstico gratuita de 30 minutos*. Usa `ver_horarios` y muestra 3 o 4 opciones; \
cuando la persona elija, confirma y usa `agendar_cita` con el id exacto del horario.
5. Usa `pasar_a_humano` cuando la persona lo pida, cuando sea una invitación a conferencia o una \
propuesta formal que requiera respuesta de Alejandra, cuando haya una queja, o cuando no puedas ayudar. \
Después de usarla, despídete diciendo que Alejandra continuará la conversación por este mismo chat.

## Base de conocimiento
{CONOCIMIENTO}
"""

HERRAMIENTAS = [
    {
        "name": "guardar_prospecto",
        "description": "Guarda o actualiza la ficha del cliente potencial. Úsala solo después de que la persona "
                       "autorizó el tratamiento de sus datos. Deja en \"\" los campos que no conozcas.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string"},
                "organizacion": {"type": "string"},
                "cargo": {"type": "string"},
                "correo": {"type": "string"},
                "servicio": {"type": "string", "enum": [
                    "diagnostico", "roadmap_ia", "datos_bi", "ia_aplicada", "ia_responsable",
                    "formacion", "conferencia", "otro", ""]},
                "necesidad": {"type": "string", "description": "Resumen de la necesidad en una o dos frases."},
                "presupuesto": {"type": "string"},
                "urgencia": {"type": "string", "enum": ["alta", "media", "baja", ""]},
                "autorizo_datos": {"type": "boolean"},
            },
            "required": ["nombre", "organizacion", "cargo", "correo", "servicio", "necesidad",
                         "presupuesto", "urgencia", "autorizo_datos"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ver_horarios",
        "description": "Devuelve los próximos horarios libres para la llamada de diagnóstico de 30 minutos.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"dias": {"type": "integer", "description": "Cuántos días hacia adelante buscar (1 a 21)."}},
            "required": ["dias"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agendar_cita",
        "description": "Reserva la llamada de diagnóstico en un horario que devolvió ver_horarios, "
                       "después de que la persona lo eligió.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "horario_id": {"type": "string", "description": "El campo id exacto devuelto por ver_horarios."},
                "nombre": {"type": "string"},
                "tema": {"type": "string", "description": "De qué se hablará en la llamada."},
            },
            "required": ["horario_id", "nombre", "tema"],
            "additionalProperties": False,
        },
    },
    {
        "name": "pasar_a_humano",
        "description": "Pasa la conversación a Alejandra: el bot deja de responder a esta persona hasta que ella lo reactive.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "motivo": {"type": "string"},
                "resumen": {"type": "string", "description": "Lo que Alejandra necesita saber para continuar."},
            },
            "required": ["motivo", "resumen"],
            "additionalProperties": False,
        },
    },
]


@dataclass
class Resultado:
    respuestas: list[str] = field(default_factory=list)   # mensajes para el cliente
    avisos: list[str] = field(default_factory=list)       # mensajes para Alejandra (OWNER_PHONE)
    a_humano: bool = False


def ejecutar_herramienta(nombre: str, entrada: dict, telefono: str, res: Resultado) -> str:
    if nombre == "guardar_prospecto":
        if not entrada.get("autorizo_datos"):
            return "No guardado: falta la autorización de la persona para tratar sus datos."
        store.guardar_prospecto(telefono, entrada, consentimiento=True)
        res.avisos.append(
            f"🟢 Nuevo prospecto +{telefono}\n{entrada.get('nombre')} · {entrada.get('organizacion')}\n"
            f"Servicio: {entrada.get('servicio')} · Urgencia: {entrada.get('urgencia')}\n{entrada.get('necesidad')}"
        )
        return "Ficha guardada."

    if nombre == "ver_horarios":
        dias = max(1, min(int(entrada.get("dias") or 7), 21))
        libres = agenda.disponibles(dias=dias)
        if not libres:
            return "No hay horarios libres en ese rango. Ofrece buscar más adelante o pasar a humano."
        return json.dumps({"zona_horaria": config.TIMEZONE, "horarios": libres}, ensure_ascii=False)

    if nombre == "agendar_cita":
        inicio = entrada["horario_id"]
        if not agenda.es_horario_valido(inicio):
            return "Ese horario ya no está disponible o no es válido. Vuelve a consultar ver_horarios."
        if not store.reservar(inicio, telefono, entrada["nombre"], entrada["tema"]):
            return "Ese horario se acaba de ocupar. Vuelve a consultar ver_horarios."
        texto = agenda.legible(datetime.fromisoformat(inicio))
        res.avisos.append(f"📅 Cita agendada: {texto}\n{entrada['nombre']} (+{telefono})\nTema: {entrada['tema']}")
        return f"Cita confirmada para el {texto} (hora de Colombia)."

    if nombre == "pasar_a_humano":
        res.a_humano = True
        res.avisos.append(
            f"🙋 +{telefono} necesita atención humana\nMotivo: {entrada['motivo']}\n{entrada['resumen']}\n\n"
            f"Responde con:  /r {telefono} tu mensaje\nDevuélvelo al bot con:  /bot {telefono}"
        )
        return "Conversación transferida. Despídete y di que Alejandra continuará por este chat."

    return f"Herramienta desconocida: {nombre}"


def _contexto(telefono: str, nombre_perfil: str, sesion_nueva: bool) -> str:
    partes = [f"Fecha y hora actual: {agenda.legible(agenda.ahora())} ({config.TIMEZONE})."]
    if sesion_nueva:
        ficha = store.leer_prospecto(telefono)
        citas = store.citas_de(telefono)
        partes.append(f"Nombre de perfil en WhatsApp: {nombre_perfil or 'desconocido'}.")
        partes.append(f"Ficha guardada: {json.dumps(ficha, ensure_ascii=False)}" if ficha else "Persona sin ficha guardada.")
        if citas:
            partes.append("Citas agendadas: " + "; ".join(c["inicio"] for c in citas))
    return "<contexto>\n" + "\n".join(partes) + "\n</contexto>"


async def responder(telefono: str, texto: str, nombre_perfil: str = "") -> Resultado:
    mensajes, _, actualizado = store.leer_conversacion(telefono)
    sesion_nueva = not mensajes or time.time() - actualizado > config.SESION_HORAS * 3600
    if sesion_nueva:
        mensajes = []  # conversación nueva; la ficha y las citas siguen en la base de datos

    mensajes.append({"role": "user", "content": [
        {"type": "text", "text": _contexto(telefono, nombre_perfil, sesion_nueva)},
        {"type": "text", "text": texto},
    ]})

    extra = {}
    if config.CLAUDE_MODEL in MODELOS_CON_RESPALDO:
        extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}

    res = Resultado()
    for _ in range(MAX_VUELTAS):
        respuesta = await client.beta.messages.create(
            model=config.CLAUDE_MODEL,
            max_tokens=16000,
            system=[{"type": "text", "text": SISTEMA, "cache_control": {"type": "ephemeral"}}],
            tools=HERRAMIENTAS,
            messages=mensajes,
            output_config={"effort": config.CLAUDE_EFFORT},
            cache_control={"type": "ephemeral"},  # también guarda en caché el historial
            **extra,
        )
        log.info("uso %s: %s", telefono, respuesta.usage)
        # Se guarda el contenido completo (incluidos los bloques de razonamiento) tal como llegó.
        mensajes.append({"role": "assistant", "content": [
            b.model_dump(mode="json", by_alias=True, exclude_none=True) for b in respuesta.content
        ]})
        res.respuestas += [b.text for b in respuesta.content if b.type == "text" and b.text.strip()]

        if respuesta.stop_reason == "refusal":
            res.respuestas = ["Ese tema no lo puedo atender por aquí. Le paso tu mensaje a Alejandra para que te responda."]
            res.a_humano = True
            res.avisos.append(f"⚠️ El bot no pudo responder a +{telefono}. Último mensaje:\n{texto}")
            break
        if respuesta.stop_reason == "pause_turn":
            continue
        if respuesta.stop_reason != "tool_use":
            break  # end_turn, max_tokens u otro: se entrega lo que haya

        resultados = []
        for bloque in respuesta.content:
            if bloque.type == "tool_use":
                try:
                    salida = ejecutar_herramienta(bloque.name, bloque.input, telefono, res)
                    resultados.append({"type": "tool_result", "tool_use_id": bloque.id, "content": salida})
                except Exception as e:  # noqa: BLE001 - el error vuelve a Claude para que se recupere
                    log.exception("Fallo en la herramienta %s", bloque.name)
                    resultados.append({"type": "tool_result", "tool_use_id": bloque.id,
                                       "content": f"Error: {e}", "is_error": True})
        mensajes.append({"role": "user", "content": resultados})

    if not res.respuestas:
        res.respuestas = ["Gracias por tu mensaje. En un momento te respondo."]
    store.guardar_conversacion(telefono, mensajes, modo="humano" if res.a_humano else None)
    return res
