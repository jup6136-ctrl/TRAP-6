"""Avisos de SÚPER EXTREMOS de Bandas de Bollinger en futuros USDT de BingX -> Telegram.
Solo envía señales: no opera ni necesita claves de BingX."""
import asyncio
import logging
import os
import time
from statistics import fmean, pstdev

import aiohttp
import ccxt.async_support as ccxt


def env(nombre, defecto):
    return type(defecto)(os.getenv(nombre, defecto))


TOKEN        = env("TELEGRAM_TOKEN", "")
CHAT_ID      = env("TELEGRAM_CHAT_ID", "")
TIMEFRAME    = env("TIMEFRAME", "15m")
BB_LEN       = env("BB_LEN", 20)
BB_MULT      = env("BB_MULT", 3.0)                # desviaciones: 3 = súper extremo
RSI_LEN      = env("RSI_LEN", 14)
RSI_ALTO     = env("RSI_ALTO", 80.0)
RSI_BAJO     = env("RSI_BAJO", 20.0)
MIN_VOL_24H  = env("MIN_VOL_24H", 1_000_000.0)    # USDT
MAX_SENALES  = env("MAX_SENALES", 10)             # máximo por escaneo
ENFRIAMIENTO = env("ENFRIAMIENTO_VELAS", 4)       # no repetir moneda y lado
# Prefijos de BingX que no son cripto: acciones, materias primas, forex, índices
EXCLUIR      = tuple(p for p in env("EXCLUIR", "NCSK,NCCO,NCFX,NCSI").split(",") if p)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("bot")


def rsi(cierres, n):
    """RSI de Wilder, como ta.rsi de TradingView."""
    cambios = [b - a for a, b in zip(cierres, cierres[1:])]
    sube = sum(max(c, 0) for c in cambios[:n]) / n
    baja = sum(max(-c, 0) for c in cambios[:n]) / n
    for c in cambios[n:]:
        sube = (sube * (n - 1) + max(c, 0)) / n
        baja = (baja * (n - 1) + max(-c, 0)) / n
    return 100.0 if baja == 0 else 100 - 100 / (1 + sube / baja)


def analizar(velas):
    """velas = [[t, o, h, l, c, v], ...] ya cerradas. Devuelve la señal o None."""
    if len(velas) < max(BB_LEN + 1, RSI_LEN * 4):
        return None
    cierres = [v[4] for v in velas]
    ventana = cierres[-BB_LEN:]
    desv = pstdev(ventana)
    if desv == 0:
        return None
    z = (cierres[-1] - fmean(ventana)) / desv     # distancia a la media en desviaciones
    r = rsi(cierres, RSI_LEN)
    if z >= BB_MULT and r >= RSI_ALTO:
        lado = "SHORT"
    elif z <= -BB_MULT and r <= RSI_BAJO:
        lado = "LONG"
    else:
        return None
    media_vol = fmean(v[5] for v in velas[-BB_LEN - 1:-1])
    return {"lado": lado, "z": z, "rsi": r, "precio": cierres[-1], "t": velas[-1][0],
            "vol": velas[-1][5] / media_vol if media_vol else 0.0}


async def telegram(http, texto):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    datos = {"chat_id": CHAT_ID, "text": texto, "parse_mode": "HTML",
             "disable_web_page_preview": True}
    for _ in range(3):
        try:
            async with http.post(url, json=datos, timeout=aiohttp.ClientTimeout(total=20)) as r:
                if r.status == 200:
                    return True
                cuerpo = await r.json(content_type=None)
                if r.status == 429:               # demasiados mensajes: esperar
                    await asyncio.sleep(cuerpo.get("parameters", {}).get("retry_after", 5))
                    continue
                log.error("Telegram %s: %s", r.status, cuerpo.get("description"))
                return False
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            log.warning("Telegram: %s", type(e).__name__)   # sin imprimir la URL (lleva el token)
            await asyncio.sleep(3)
    return False


def mensaje(mercado_id, precio, s):
    corto = s["lado"] == "SHORT"
    grafico = f"https://www.tradingview.com/chart/?symbol=BINGX:{mercado_id.replace('-', '')}.P"
    return (f"{'🔴' if corto else '🟢'} <b>{mercado_id.replace('-', '/')}</b> · "
            f"SÚPER EXTREMO {'ARRIBA' if corto else 'ABAJO'}\n"
            f"Posible {s['lado']} · {TIMEFRAME} · precio {precio}\n"
            f"Banda {s['z']:+.2f}σ · RSI {s['rsi']:.0f} · volumen {s['vol']:.1f}x\n"
            f'<a href="{grafico}">Ver gráfico</a>')


async def escanear(ex, tf_ms):
    mercados = await ex.load_markets(True)        # recarga: detecta monedas nuevas
    tickers = await ex.fetch_tickers(params={"type": "swap"})
    simbolos = [
        s for s, m in mercados.items()
        if m["swap"] and m["linear"] and m["quote"] == "USDT" and m.get("active") is not False
        and not m["id"].startswith(EXCLUIR)
        and (tickers.get(s, {}).get("quoteVolume") or 0) >= MIN_VOL_24H
    ]
    turno = asyncio.Semaphore(8)
    errores = []

    async def una(simbolo):
        async with turno:
            try:
                velas = await ex.fetch_ohlcv(simbolo, TIMEFRAME, limit=200)
            except Exception as e:
                errores.append(f"{simbolo}: {e}")
                return None
        ahora = ex.milliseconds()
        cerradas = [v for v in velas if v[0] + tf_ms <= ahora]
        if not cerradas or ahora - cerradas[-1][0] > 2 * tf_ms:   # datos viejos
            return None
        senal = analizar(cerradas)
        return (simbolo, senal) if senal else None

    res = [r for r in await asyncio.gather(*map(una, simbolos)) if r]
    log.info("Escaneadas %d monedas · %d extremos · %d errores", len(simbolos), len(res), len(errores))
    if errores:
        log.warning("Primer error: %s", errores[0])
    return sorted(res, key=lambda r: -abs(r[1]["z"]))


async def main():
    if not TOKEN or not CHAT_ID:
        raise SystemExit("Faltan las variables TELEGRAM_TOKEN y TELEGRAM_CHAT_ID")
    ex = ccxt.bingx({"enableRateLimit": True, "options": {"defaultType": "swap"}})
    tf = ex.parse_timeframe(TIMEFRAME)
    enviados = {}
    try:
        async with aiohttp.ClientSession() as http:
            inicio = (f"🤖 Bot activo · BingX futuros · {TIMEFRAME} · ±{BB_MULT:g}σ · "
                      f"RSI {RSI_BAJO:g}/{RSI_ALTO:g}")
            if not await telegram(http, inicio):
                raise SystemExit("No se pudo escribir en Telegram: revisa token y chat id")
            while True:
                try:
                    nuevas = [(s, d) for s, d in await escanear(ex, tf * 1000)
                              if d["t"] - enviados.get((s, d["lado"]), 0) >= ENFRIAMIENTO * tf * 1000]
                    for simbolo, d in nuevas[:MAX_SENALES]:
                        texto = mensaje(ex.market(simbolo)["id"],
                                        ex.price_to_precision(simbolo, d["precio"]), d)
                        if await telegram(http, texto):
                            enviados[(simbolo, d["lado"])] = d["t"]
                        await asyncio.sleep(1.5)
                    if len(nuevas) > MAX_SENALES:
                        await telegram(http, f"…y {len(nuevas) - MAX_SENALES} extremos más "
                                             "(arriba están los más fuertes)")
                except Exception:
                    log.exception("Fallo en el escaneo")
                await asyncio.sleep(tf - time.time() % tf + 5)   # justo tras el cierre
    finally:
        await ex.close()


if __name__ == "__main__":
    asyncio.run(main())
