# Chatbot de WhatsApp · DraCorazónIA

Asistente de WhatsApp que **responde preguntas** sobre los servicios de DraCorazónIA, **capta prospectos**
(con autorización de datos según la Ley 1581 de 2012), **agenda la llamada de diagnóstico** y **pasa la
conversación a Alejandra** cuando hace falta.

```
Cliente ──WhatsApp──▶ Meta Cloud API ──webhook──▶ app.py (FastAPI)
                                                    │
                                   bot.py ◀─────────┤  Claude + 4 herramientas
                                   store.py (SQLite)│  guardar_prospecto · ver_horarios
                                   agenda.py        │  agendar_cita · pasar_a_humano
                                                    ▼
Alejandra ◀──avisos por WhatsApp── (nuevo prospecto, cita, pedido de atención humana)
```

| Archivo | Qué hace |
|---|---|
| `conocimiento.md` | **Lo que el bot sabe.** Edítalo para cambiar servicios, ejemplos o contacto. Lo que no está aquí, el bot no lo inventa. |
| `bot.py` | Instrucciones del asistente, herramientas y conversación con Claude |
| `app.py` | Webhook de WhatsApp, avisos y comandos para Alejandra |
| `agenda.py` | Horarios disponibles (días y horas de `.env`) |
| `store.py` | Base de datos SQLite: historial, prospectos, citas |
| `whatsapp.py` | Envío de mensajes y verificación de la firma de Meta |

## 1. Prepara WhatsApp en Meta

1. En [developers.facebook.com](https://developers.facebook.com/) crea una app de tipo **Empresa** y agrégale el producto **WhatsApp**.
2. Registra el número del bot. Debe ser un número que **no** esté activo en la app de WhatsApp o WhatsApp Business del celular.
3. En Business Manager crea un **usuario del sistema** y genera un **token permanente** con los permisos
   `whatsapp_business_messaging` y `whatsapp_business_management`.
4. Anota el **Phone number ID** y el **App secret** (Configuración de la app → Básica).

## 2. Configura y prueba en tu computador

```bash
cd chatbot-whatsapp
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # y completa los valores
uvicorn app:app --port 8000
```

Para que Meta llegue a tu computador mientras pruebas, usa un túnel (por ejemplo `ngrok http 8000`).

## 3. Conecta el webhook

En la app de Meta → WhatsApp → Configuración:

- **URL de devolución de llamada:** `https://TU-SERVIDOR/webhook`
- **Token de verificación:** el mismo valor de `WHATSAPP_VERIFY_TOKEN`
- Suscríbete al campo **messages**.

## 4. Publica en un servidor

Sirve cualquier servicio que ejecute Python con disco persistente para el archivo `chatbot.db`:
Render, Railway, Fly.io o un VPS pequeño. El comando de arranque es:

```
uvicorn app:app --host 0.0.0.0 --port $PORT
```

Las variables de `.env` se configuran en el panel del servicio. Nunca subas el archivo `.env` al repositorio.

## Atender tú las conversaciones

Los avisos llegan a `OWNER_PHONE`. Desde ese número escribes al bot:

| Comando | Efecto |
|---|---|
| `/r 573001112233 Hola, soy Alejandra` | Respondes a esa persona; el bot deja de contestarle |
| `/bot 573001112233` | Le devuelves la conversación al bot |
| `/humano 573001112233` | Tomas la conversación sin escribir aún |
| `/pendientes` | Lista quién está en modo humano |

**Importante:** Meta solo entrega mensajes de texto libre a quien escribió en las últimas 24 horas.
Escribe cualquier cosa al número del bot cada día para seguir recibiendo los avisos, o crea una plantilla de
utilidad para los avisos (≈ US$0,0008 cada uno en Colombia).

## Costos estimados (≈ 217 conversaciones al mes)

| Componente | Al mes |
|---|---|
| Meta: respuestas dentro de las 24 h | US$0 (categoría servicio) |
| Servidor | US$0 a 7 |
| Claude Opus 5.5 (por defecto) | ≈ US$20 a 55 |
| Claude Sonnet 5.5 (`CLAUDE_MODEL=claude-sonnet-5-5`) | ≈ US$10 a 28 |
| Claude Haiku 5.5 (`CLAUDE_MODEL=claude-haiku-5-5`) | ≈ US$1 a 2 |

El consumo de cada respuesta queda en el registro del servidor (`uso ...`), así que puedes medir el gasto
real del primer mes antes de cambiar de modelo.

## Pruebas

```bash
pip install -r requirements-dev.txt
pytest -q
```

Las pruebas simulan Claude y WhatsApp: no necesitan red ni credenciales.

## Límites de esta versión

- Solo lee **texto**. A audios e imágenes responde pidiendo el mensaje por escrito.
- La agenda es local (SQLite). Para sincronizarla con Google Calendar, cambia `agenda.disponibles()` y la reserva.
- Lo que escribes con `/r` no entra al historial del bot. Si le devuelves la conversación, el bot no sabrá lo que hablaste.
- Una conversación inactiva más de 24 h empieza de cero; la ficha del prospecto y sus citas se conservan.
