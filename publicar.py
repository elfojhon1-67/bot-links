"""Bot de links SIN servidor: GitHub lo ejecuta solo a las 9:00, 13:00 y 17:00 (hora de España).

Cada ejecución:
  - lee los mensajes nuevos que has enviado al canal/grupo (Telegram los guarda 24 h)
  - 9:00 y 17:00: los vuelve a publicar con la plantilla (9:00 con saludo del día)
  - 13:00: recordatorio, 1 de cada 2 días, rotando
Solo usa la librería estándar de Python.
"""
import os, re, json, sys, time, urllib.request, urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo

# ====== CONFIGURACIÓN ======
TOKEN = os.environ.get("BOT_TOKEN", "")
def chat(v):
    """Acepta un ID numérico (-100...) o el @usuario de un canal público."""
    v = v.strip()
    return int(v) if re.fullmatch(r"-?\d+", v) else v


CHAT_ID = chat(os.environ.get("CHAT_ID", ""))          # DESTINO: tu canal (-100... o @usuario)
# ORIGEN: chat donde envías los productos (un grupo, por ejemplo). Si está vacío, se lee del mismo CHAT_ID.
ORIGEN = chat(os.environ.get("ORIGEN_ID", "") or str(CHAT_ID))
CHAT_ID_2 = os.environ.get("CHAT_ID_2", "").strip()    # segundo canal/grupo (opcional)
DESTINOS = [CHAT_ID] + ([chat(CHAT_ID_2)] if CHAT_ID_2 else [])
ACCION = os.environ.get("ACCION", "auto")              # auto | productos | recordatorio
TZ = ZoneInfo("Europe/Madrid")
HORA_PRODUCTOS = (9, 17)
HORA_RECORDATORIO = 13
PAUSA = 3.2

PLANTILLA = "🏷️{nombre}\n\n🔗{link}\n\nCÓDIGO: SCM14 (14% OFF)✅"

# 0=lunes ... 6=domingo (solo se envía si ese día hay productos a las 9:00)
SALUDOS = {
    0: "Buenos días gente, ¡vamos a empezar esta semana a tope! 💪🔥 Aquí os dejo los links de hoy 👇",
    3: "Feliz jueves 😎 Aquí los links de hoy 👇",
    5: "Gente, ¡empieza la parte buena de la semana! 🎉 A disfrutar, por aquí los links 👇",
    6: "Aprovechad este último día de la semana 🙌 ¡Vamos con los links! 👇",
}

RECORDATORIOS = [
    "🔥 Código: SCM14 para un 14% de descuento en Hacoo y YepExpress 🔥\n\n"
    "🔁 Para volver a utilizar el código debéis crear una cuenta totalmente nueva y pedir desde ella. 🔁\n\n"
    "(Podéis hacerlo ♾️ veces)",
    "📩 Recordad que, si buscáis un producto en concreto, podéis pedirlo por privado o en los "
    "comentarios de nuestros vídeos y os atenderemos lo antes posible. 🤝",
]
INTERVALO_DIAS = 2
# ===========================

URL_RE = re.compile(r"https?://\S+")


def api(metodo, **params):
    """Llama a la API de Telegram. Reintenta una vez si hay límite de velocidad (429)."""
    url = f"https://api.telegram.org/bot{TOKEN}/{metodo}"
    data = json.dumps(params).encode()
    for intento in range(2):
        req = urllib.request.Request(url, data, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)["result"]
        except urllib.error.HTTPError as e:
            cuerpo = e.read().decode(errors="replace")
            if e.code == 429 and intento == 0:
                espera = json.loads(cuerpo).get("parameters", {}).get("retry_after", 5)
                time.sleep(espera + 1)
                continue
            # no imprimir la URL (lleva el token)
            raise RuntimeError(f"Telegram {metodo} falló: HTTP {e.code} {cuerpo}") from None


def extraer_link(m):
    texto = m.get("caption") or m.get("text") or ""
    for ent in (m.get("caption_entities") or m.get("entities") or []):
        if ent["type"] == "text_link":
            return ent["url"]
        if ent["type"] == "url":
            # Telegram cuenta offset/length en unidades UTF-16
            b = texto.encode("utf-16-le")
            return b[ent["offset"] * 2:(ent["offset"] + ent["length"]) * 2].decode("utf-16-le")
    f = URL_RE.search(texto)
    return f.group(0) if f else None


def extraer_nombre(m):
    for linea in (m.get("caption") or m.get("text") or "").splitlines():
        linea = URL_RE.sub("", linea).strip(" -:🔗🏷️")
        if linea:
            return linea
    return "Producto"


def es_origen(c):
    if isinstance(ORIGEN, int):
        return c["id"] == ORIGEN
    return ("@" + c.get("username", "")).lower() == ORIGEN.lower()


def productos_de(updates):
    out = []
    vistos = set()
    for u in updates:
        m = u.get("channel_post") or u.get("message")
        if not m:
            continue
        if not es_origen(m["chat"]):
            if m["chat"]["id"] not in vistos:
                vistos.add(m["chat"]["id"])
                print(f"Mensaje de otro chat ignorado: id={m['chat']['id']} nombre={m['chat'].get('title')}")
            continue
        if (m.get("from") or {}).get("is_bot"):
            continue
        texto = (m.get("text") or m.get("caption") or "").strip()
        if texto.startswith("/"):
            continue
        link = extraer_link(m)
        if not link:
            continue
        out.append({"foto": m["photo"][-1]["file_id"] if m.get("photo") else None,
                    "link": link, "nombre": extraer_nombre(m)})
    return out


def enviar(texto, foto=None):
    for d in DESTINOS:
        if foto:
            api("sendPhoto", chat_id=d, photo=foto, caption=texto)
        else:
            api("sendMessage", chat_id=d, text=texto)


def publicar_productos(con_saludo):
    saludo_enviado = False
    total = 0
    while True:
        updates = api("getUpdates", timeout=0, limit=100,
                      allowed_updates=["message", "channel_post"])
        if not updates:
            break
        prods = productos_de(updates)
        if prods and con_saludo and not saludo_enviado:
            s = SALUDOS.get(datetime.now(TZ).weekday())
            if s:
                enviar(s)
                time.sleep(PAUSA)
            saludo_enviado = True
        for p in prods:
            enviar(PLANTILLA.format(link=p["link"], nombre=p["nombre"]), p["foto"])
            time.sleep(PAUSA)
            total += 1
        # confirmar: estos mensajes ya no se vuelven a leer
        api("getUpdates", offset=updates[-1]["update_id"] + 1, limit=1, timeout=0)
        if len(updates) < 100:
            break
    print(f"Productos publicados: {total}")


def recordatorio(forzar):
    n = datetime.now(TZ).date().toordinal()
    if not forzar and n % INTERVALO_DIAS != 0:
        print("Hoy no toca recordatorio")
        return
    enviar(RECORDATORIOS[(n // INTERVALO_DIAS) % len(RECORDATORIOS)])
    print("Recordatorio enviado")


def main():
    if not TOKEN or not CHAT_ID:
        sys.exit("Faltan BOT_TOKEN o CHAT_ID (secretos de GitHub)")
    ahora = datetime.now(TZ)
    print(f"Hora en España: {ahora:%Y-%m-%d %H:%M}, acción: {ACCION}")
    if ACCION == "productos":
        publicar_productos(con_saludo=False)
    elif ACCION == "recordatorio":
        recordatorio(forzar=True)
    elif ahora.hour in HORA_PRODUCTOS:
        publicar_productos(con_saludo=(ahora.hour == HORA_PRODUCTOS[0]))
    elif ahora.hour == HORA_RECORDATORIO:
        recordatorio(forzar=False)
    else:
        print("No es la hora de publicar (el horario de verano/invierno hace que haya ejecuciones de sobra).")


if __name__ == "__main__":
    main()
