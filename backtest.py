"""Compara en el historial de BingX las formas de entrar.
Uso: python backtest.py [días] [monedas]   (en Railway: variable BACKTEST_DIAS)"""
import asyncio
import logging
import sys

import ccxt.async_support as ccxt

import estrategia as est

COMISION  = est.env("COMISION", 0.05)    # % por lado, como en tu script
MAX_VELAS = est.env("MAX_VELAS", 48)     # cierre por tiempo
# None = entrar en el propio extremo, como el bot anterior
VERSIONES = {"actual": None, "confirmada": "maximo", "suave": "suave"}
log = logging.getLogger("backtest")


async def historial(ex, simbolo, tf, tf_ms, dias):
    ahora = ex.milliseconds()
    desde = ahora - dias * 86_400_000
    velas = {}
    while desde < ahora:
        hasta = desde + 1000 * tf_ms
        lote = await ex.fetch_ohlcv(simbolo, tf, since=desde, limit=1000, params={"until": hasta})
        velas.update((v[0], v) for v in lote)
        desde = hasta
    return [velas[t] for t in sorted(velas) if t + tf_ms <= ahora]


def simular(velas, ind, modo):
    """[(R sin comisiones, R con comisiones), ...]; una operación abierta como máximo."""
    ops, t, n = [], est.INICIO, len(velas)
    while t < n:
        if modo is None:
            lado, k = est.extremo(ind, t, 0.0), t          # sin filtro de volumen
        else:
            lado, k = est.entrada(velas, ind, t, modo) or (0, t)
        if not lado:
            t += 1
            continue
        precio = velas[t][4]
        stop, objetivo = est.niveles(velas, ind, k, t, lado)
        riesgo = abs(precio - stop)
        for j in range(t + 1, n):
            _, o, h, l, c, _ = velas[j]
            if (l <= stop) if lado == 1 else (h >= stop):  # ante la duda, primero el stop
                salida = min(o, stop) if lado == 1 else max(o, stop)
            elif (h >= objetivo) if lado == 1 else (l <= objetivo):
                salida = max(o, objetivo) if lado == 1 else min(o, objetivo)
            elif j - t >= MAX_VELAS:
                salida = c
            else:
                continue
            bruto = (salida - precio) * lado / riesgo
            ops.append((bruto, bruto - (precio + salida) * COMISION / 100 / riesgo))
            break
        else:
            break                                          # sigue abierta: no cuenta
        t = j
    return ops


async def informe(ex, dias=30, n_monedas=50):
    simbolos = (await est.monedas(ex))[:n_monedas]
    texto = [f"<b>BACKTEST {dias} días · {len(simbolos)} monedas</b>"]
    turno = asyncio.Semaphore(4)
    for tf in est.TIMEFRAMES:
        tf_ms = ex.parse_timeframe(tf) * 1000
        ops = {nombre: [] for nombre in VERSIONES}
        fallos = []

        async def una(simbolo):
            async with turno:
                try:
                    velas = await historial(ex, simbolo, tf, tf_ms, dias)
                except Exception as error:
                    fallos.append(f"{simbolo}: {error}")
                    return
                ind = est.indicadores(velas)
                for nombre, modo in VERSIONES.items():
                    ops[nombre] += simular(velas, ind, modo)

        await asyncio.gather(*map(una, simbolos))
        filas = [f"{'versión':<11}{'ops':>5}{'%gan':>5}{'bruto':>6}{'neto':>6}"]
        for nombre, lista in ops.items():
            if not lista:
                filas.append(f"{nombre:<11}{0:>5}")
                continue
            gana = 100 * sum(x > 0 for _, x in lista) / len(lista)
            bruto = sum(b for b, _ in lista) / len(lista)
            neto = sum(x for _, x in lista) / len(lista)
            filas.append(f"{nombre:<11}{len(lista):>5}{gana:>5.0f}{bruto:>+6.2f}{neto:>+6.2f}")
        texto.append(f"\n<b>{tf}</b>\n<pre>" + "\n".join(filas) + "</pre>")
        if fallos:
            log.warning("%d monedas sin historial. Primer error: %s", len(fallos), fallos[0])
            texto.append(f"⚠️ {len(fallos)} monedas sin datos")
    texto.append("\nbruto/neto: R media por operación sin/con comisiones. Si «neto» es negativo, "
                 "pierde. Con menos de 100 operaciones puede ser azar.")
    return "\n".join(texto)


async def principal():
    ex = ccxt.bingx({"enableRateLimit": True, "options": {"defaultType": "swap"}})
    try:
        print(await informe(ex, *map(int, sys.argv[1:3])))
    finally:
        await ex.close()


if __name__ == "__main__":
    asyncio.run(principal())
