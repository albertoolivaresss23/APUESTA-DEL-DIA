"""Elige cada día una apuesta de fútbol a cuota ~2 y actualiza el historial."""
import json
import os
import statistics
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

API = "https://api.the-odds-api.com/v4"
KEY = os.environ.get("ODDS_API_KEY", "").strip()
MADRID = ZoneInfo("Europe/Madrid")
ARCHIVO = "historial.json"
MAX_LIGAS = 8  # limita el gasto de créditos del plan gratuito (500/mes)
PREFERIDAS = [
    "soccer_spain_la_liga", "soccer_epl", "soccer_italy_serie_a",
    "soccer_germany_bundesliga", "soccer_france_ligue_one",
    "soccer_uefa_champs_league", "soccer_uefa_europa_league",
    "soccer_spain_segunda_division", "soccer_portugal_primeira_liga",
    "soccer_netherlands_eredivisie",
]


def llamar(ruta, **params):
    params["apiKey"] = KEY
    r = requests.get(API + ruta, params=params, timeout=30)
    r.raise_for_status()
    print(f"{ruta} -> créditos restantes: {r.headers.get('x-requests-remaining')}")
    return r.json()


def fecha(texto):
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))


def cargar():
    if os.path.exists(ARCHIVO):
        with open(ARCHIVO, encoding="utf-8") as f:
            return json.load(f)
    return {"picks": []}


def guardar(data):
    with open(ARCHIVO, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def liquidar(data, ahora):
    """Mira el resultado de las apuestas pendientes y las marca ganada/perdida."""
    por_liga = {}
    for p in data["picks"]:
        if p["resultado"] == "pendiente" and ahora - fecha(p["inicio"]) > timedelta(hours=3):
            por_liga.setdefault(p["liga_key"], []).append(p)
    for liga, picks in por_liga.items():
        try:
            eventos = {e["id"]: e for e in llamar(f"/sports/{liga}/scores", daysFrom=3)}
        except Exception as e:
            print("No se pudieron leer resultados de", liga, e)
            eventos = {}
        for p in picks:
            e = eventos.get(p["id"])
            if e and e.get("completed") and e.get("scores"):
                marcador = {s["name"]: float(s["score"]) for s in e["scores"]}
                l, v = marcador.get(p["local"]), marcador.get(p["visitante"])
                if l is None or v is None:
                    continue
                ganador = p["local"] if l > v else p["visitante"] if v > l else "Draw"
                p["resultado"] = "ganada" if p["seleccion"] == ganador else "perdida"
                p["marcador"] = f"{int(l)}-{int(v)}"
            elif ahora - fecha(p["inicio"]) > timedelta(days=4):
                p["resultado"] = "anulada"


def candidatos(ahora, horas):
    deportes = llamar("/sports")
    activas = [d["key"] for d in deportes
               if d["group"] == "Soccer" and d["active"] and not d.get("has_outrights")]
    claves = [k for k in PREFERIDAS if k in activas] + [k for k in activas if k not in PREFERIDAS]
    limite = ahora + timedelta(hours=horas)
    salida = []
    for k in claves[:MAX_LIGAS]:
        try:
            eventos = llamar(f"/sports/{k}/odds", regions="eu", markets="h2h", oddsFormat="decimal")
        except Exception as e:
            print("Error en", k, e)
            continue
        for ev in eventos:
            inicio = fecha(ev["commence_time"])
            if not (ahora < inicio <= limite) or len(ev["bookmakers"]) < 3:
                continue
            probs, cuotas = {}, {}
            for casa in ev["bookmakers"]:
                mk = next((m for m in casa["markets"] if m["key"] == "h2h"), None)
                if not mk:
                    continue
                inv = {o["name"]: 1 / o["price"] for o in mk["outcomes"]}
                total = sum(inv.values())  # quita el margen de la casa
                for o in mk["outcomes"]:
                    probs.setdefault(o["name"], []).append(inv[o["name"]] / total)
                    cuotas.setdefault(o["name"], []).append((casa["key"], o["price"]))
            for nombre, lista in probs.items():
                p = statistics.mean(lista)
                bet = [c for casa, c in cuotas[nombre] if casa == "bet365"]
                if bet:
                    cuota, origen = bet[0], "bet365"
                else:
                    cuota = round(statistics.median([c for _, c in cuotas[nombre]]), 2)
                    origen = "cuota media del mercado"
                salida.append({
                    "id": ev["id"], "liga_key": k, "liga": ev.get("sport_title", k),
                    "local": ev["home_team"], "visitante": ev["away_team"],
                    "inicio": ev["commence_time"], "seleccion": nombre,
                    "cuota": cuota, "origen_cuota": origen,
                    "probabilidad": round(p * 100, 1), "casas": len(lista),
                })
    return salida


def elegir(ahora):
    for horas in (30, 54):
        lista = candidatos(ahora, horas)
        for lo, hi in ((1.85, 2.15), (1.70, 2.40)):
            validos = [c for c in lista if lo <= c["cuota"] <= hi]
            if validos:
                # mejor relación probabilidad/cuota (menos margen de la casa)
                return max(validos, key=lambda c: c["probabilidad"] / 100 * c["cuota"])
    return None


def main():
    if not KEY:
        sys.exit("Falta la clave ODDS_API_KEY")
    ahora = datetime.now(timezone.utc)
    data = cargar()
    liquidar(data, ahora)
    hoy = ahora.astimezone(MADRID).date().isoformat()
    data["aviso"] = ""
    if not any(p["fecha"] == hoy for p in data["picks"]):
        pick = elegir(ahora)
        if pick:
            pick.update({"fecha": hoy, "resultado": "pendiente"})
            data["picks"].append(pick)
        else:
            data["aviso"] = "Hoy no hay ningún partido con una cuota cercana a 2 que merezca la pena."
    data["actualizado"] = ahora.isoformat()
    guardar(data)


if __name__ == "__main__":
    main()
