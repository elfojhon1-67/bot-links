"""Bot de links SIN servidor. GitHub lo ejecuta cada 10 minutos.

Cada ejecución:
  - lee los productos nuevos que enviaste al grupo de origen (Telegram los guarda 24 h)
  - espera a que termines de enviarlos (2,5 min sin mensajes nuevos) para publicarlos todos juntos
  - si es el primer envío del día: antes manda el saludo del día
  - publica los productos con la plantilla
  - si toca (1 de cada 2 días): al final manda el aviso del código
Solo usa la librería estándar de Python.
"""
import os, re, json, sys, time, urllib.request, urllib.error
from datetime import datetime, date
from zoneinfo import ZoneInfo

# ====== CONFIGURACIÓN ======
TOKEN = os.environ.get("BOT_TOKEN", "")


def chat(v):
    """Acepta un ID numérico (-100...) o el @usuario de un canal público."""
    v = v.strip()
    return int(v) if re.fullmatch(r"-?\d+", v) else v


CHAT_ID = chat(os.environ.get("CHAT_ID", ""))          # DESTINO: tu canal (-100... o @usuario)
# ORIGEN: grupo donde envías los productos. Si está vacío, se lee del mismo CHAT_ID.
ORIGEN = chat(os.environ.get("ORIGEN_ID", "") or str(CHAT_ID))
CHAT_ID_2 = os.environ.get("CHAT_ID_2", "").strip()    # segundo canal/grupo (opcional)
DESTINOS = [CHAT_ID] + ([chat(CHAT_ID_2)] if CHAT_ID_2 else [])
TZ = ZoneInfo("Europe/Madrid")
ESPERA_SEG = int(os.environ.get("ESPERA") or 150)      # segundos sin mensajes nuevos antes de publicar
PAUSA = 3.2                                            # segundos entre mensajes
ESTADO = "estado.json"                                 # recuerda el último saludo y aviso

PLANTILLA = "🏷️ {nombre}\n\n🔗 {link}\n\nCÓDIGO ---> SCM14 (14% OFF)✅"

# Saludo del primer envío del día. 0=lunes ... 6=domingo (los días que no estén, no llevan saludo)
SALUDOS = {
    0: "Buenos días gente, ¡vamos a empezar esta semana a tope! 💪🔥 Aquí os dejo los links de hoy 👇",
    3: "Feliz jueves 😎 Aquí los links de hoy 👇",
    5: "Gente, ¡empieza la parte buena de la semana! 🎉 A disfrutar, por aquí los links 👇",
    6: "Aprovechad este último día de la semana 🙌 ¡Vamos con los links! 👇",
}

# Avisos que se mandan DESPUÉS de los links, rotando, uno cada INTERVALO_DIAS días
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


def hoy():
    return datetime.now(TZ).date()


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


def limpiar_nombre(n):
    """Quita lo que va entre paréntesis y pone cada palabra empezando en mayúscula."""
    n = re.sub(r"\s*[\(（][^\)）]*[\)）]", "", n)
    n = re.sub(r"\s+", " ", n).strip()
    return " ".join(w[:1].upper() + w[1:] for w in n.split()) or "Producto"


def extraer_nombre(m):
    for linea in (m.get("caption") or m.get("text") or "").splitlines():
        linea = URL_RE.sub("", linea)
        linea = re.sub(r"^[^\w(]+", "", linea)       # quita emojis/símbolos del principio
        linea = linea.strip(" -:")
        if linea:
            return limpiar_nombre(linea)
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
                    "link": link, "nombre": extraer_nombre(m), "fecha": m.get("date", 0)})
    return out


def enviar(texto, foto=None):
    for d in DESTINOS:
        if foto:
            api("sendPhoto", chat_id=d, photo=foto, caption=texto)
        else:
            api("sendMessage", chat_id=d, text=texto)


def cargar_estado():
    try:
        return json.load(open(ESTADO))
    except Exception:
        return {}


def guardar_estado(est):
    if est != cargar_estado():
        json.dump(est, open(ESTADO, "w"), ensure_ascii=False, indent=1)


def saludo_si_toca(est):
    s = SALUDOS.get(hoy().weekday())
    if s and est.get("saludo") != hoy().isoformat():
        enviar(s)
        est["saludo"] = hoy().isoformat()
        time.sleep(PAUSA)


def recordatorio_si_toca(est):
    ult = est.get("recordatorio")
    if ult and (hoy() - date.fromisoformat(ult)).days < INTERVALO_DIAS:
        return
    i = est.get("i", 0)
    time.sleep(PAUSA)
    enviar(RECORDATORIOS[i % len(RECORDATORIOS)])
    est["recordatorio"] = hoy().isoformat()
    est["i"] = i + 1


def main():
    if not TOKEN or not CHAT_ID:
        sys.exit("Faltan BOT_TOKEN o CHAT_ID (secretos de GitHub)")
    print(f"Hora en España: {datetime.now(TZ):%Y-%m-%d %H:%M}")
    est = cargar_estado()
    total = 0
    while True:
        updates = api("getUpdates", timeout=0, limit=100,
                      allowed_updates=["message", "channel_post"])
        if not updates:
            break
        prods = productos_de(updates)
        if prods and time.time() - max(p["fecha"] for p in prods) < ESPERA_SEG:
            print("Aún estás enviando productos: espero a la próxima ejecución")
            break   # sin confirmar: se leerán de nuevo en la siguiente
        if prods and total == 0:
            saludo_si_toca(est)
        for p in prods:
            enviar(PLANTILLA.format(link=p["link"], nombre=p["nombre"]), p["foto"])
            time.sleep(PAUSA)
            total += 1
        # confirmar: estos mensajes ya no se vuelven a leer
        api("getUpdates", offset=updates[-1]["update_id"] + 1, limit=1, timeout=0)
        if len(updates) < 100:
            break
    if total:
        recordatorio_si_toca(est)
    guardar_estado(est)
    print(f"Productos publicados: {total}")


if __name__ == "__main__":
    main()
