"""Reglas comunes del bot y del backtest, para que los dos hagan exactamente lo mismo."""
import os


def env(nombre, defecto):
    return type(defecto)(os.getenv(nombre, defecto))


TIMEFRAMES   = [t.strip() for t in env("TIMEFRAMES", "3m,5m").split(",") if t.strip()]
BB_LEN       = env("BB_LEN", 20)
BB_MULT      = env("BB_MULT", 3.0)
RSI_LEN      = env("RSI_LEN", 14)
RSI_ALTO     = env("RSI_ALTO", 80.0)
RSI_BAJO     = env("RSI_BAJO", 20.0)
VOL_MIN      = env("VOL_MIN", 1.5)              # volumen del extremo / media de 20 velas
CONFIRMACION = env("CONFIRMACION", "maximo")    # "maximo" o "suave"
VELAS_CONF   = env("VELAS_CONF", 3)
MARGEN_ATR   = env("MARGEN_ATR", 0.2)
RATIO        = env("RATIO", 2.0)                # objetivo = RATIO x riesgo
MIN_VOL_24H  = env("MIN_VOL_24H", 1_000_000.0)  # USDT
# No son cripto: acciones, materias primas, forex, índices
EXCLUIR      = tuple(p for p in env("EXCLUIR", "NCSK,NCCO,NCFX,NCSI").split(",") if p)
INICIO       = max(BB_LEN + 1, RSI_LEN * 4)     # velas de calentamiento


async def monedas(ex):
    """Futuros cripto en USDT con volumen suficiente, de más a menos líquidos."""
    mercados = await ex.load_markets(True)
    tickers = await ex.fetch_tickers(params={"type": "swap"})

    def volumen(s):
        return tickers.get(s, {}).get("quoteVolume") or 0

    lista = [s for s, m in mercados.items()
             if m["swap"] and m["linear"] and m["quote"] == "USDT" and m.get("active") is not False
             and not m["id"].startswith(EXCLUIR) and volumen(s) >= MIN_VOL_24H]
    return sorted(lista, key=volumen, reverse=True)


def indicadores(velas):
    """(z, rsi, atr, volumen relativo) para cada vela [t, o, h, l, c, v]."""
    n = len(velas)
    z, rsi, atr, vol = [0.0] * n, [50.0] * n, [0.0] * n, [0.0] * n
    sube = baja = rango = 0.0
    for i in range(1, n):
        _, _, h, l, c, v = velas[i]
        previo = velas[i - 1][4]
        k = min(i, RSI_LEN)                     # media simple al principio, luego Wilder
        sube += (max(c - previo, 0) - sube) / k
        baja += (max(previo - c, 0) - baja) / k
        rango += (max(h - l, abs(h - previo), abs(l - previo)) - rango) / min(i, 14)
        rsi[i] = 100 * sube / (sube + baja) if sube + baja else 50.0
        atr[i] = rango
        if i >= BB_LEN:
            cierres = [x[4] for x in velas[i - BB_LEN + 1:i + 1]]
            media = sum(cierres) / BB_LEN
            desv = (sum((x - media) ** 2 for x in cierres) / BB_LEN) ** 0.5
            z[i] = (c - media) / desv if desv else 0.0
            media_vol = sum(x[5] for x in velas[i - BB_LEN:i]) / BB_LEN
            vol[i] = v / media_vol if media_vol else 0.0
    return z, rsi, atr, vol


def extremo(ind, i, vol_min=VOL_MIN):
    """+1: extremo abajo (posible long) · -1: extremo arriba (posible short) · 0: nada."""
    z, rsi, _, vol = ind
    if i < INICIO or vol[i] < vol_min:
        return 0
    if z[i] <= -BB_MULT and rsi[i] <= RSI_BAJO:
        return 1
    if z[i] >= BB_MULT and rsi[i] >= RSI_ALTO:
        return -1
    return 0


def entrada(velas, ind, t, modo=CONFIRMACION):
    """Si la vela t es la PRIMERA que confirma un extremo reciente: (lado, vela extrema)."""
    if extremo(ind, t):
        return None
    for k in range(t - 1, max(t - VELAS_CONF, 0) - 1, -1):
        lado = extremo(ind, k)
        if not lado:
            continue
        maximo, minimo = velas[k][2], velas[k][3]
        for j in range(k + 1, t + 1):
            _, o, _, _, c, _ = velas[j]
            if (c < minimo) if lado == 1 else (c > maximo):
                return None                              # el movimiento sigue: anulado
            if modo == "suave":
                giro = (c - o) * lado > 0                # vela a favor
            else:
                giro = c > maximo if lado == 1 else c < minimo
            if giro and ind[0][j] * lado > -BB_MULT:     # y de vuelta dentro de la banda
                return (lado, k) if j == t else None
        return None
    return None


def niveles(velas, ind, k, t, lado):
    """Stop detrás del extremo (mínimo 1 ATR) y objetivo a RATIO veces el riesgo."""
    precio, atr = velas[t][4], ind[2][t]
    if lado == 1:
        stop = min(min(v[3] for v in velas[k:t + 1]) - MARGEN_ATR * atr, precio - atr)
    else:
        stop = max(max(v[2] for v in velas[k:t + 1]) + MARGEN_ATR * atr, precio + atr)
    return stop, precio + (precio - stop) * RATIO
