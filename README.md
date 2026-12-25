# Bot de súper extremos (BingX → Telegram)

Escanea los futuros USDT cripto de BingX en cada cierre de vela y avisa cuando:

- **LONG:** cierre por debajo de la banda de Bollinger de 3σ **y** RSI ≤ 20
- **SHORT:** cierre por encima de la banda de 3σ **y** RSI ≥ 80

Solo envía señales. No opera ni necesita claves de BingX. Un extremo no garantiza un giro.

## 1. Telegram
1. Habla con **@BotFather**, envía `/newbot` y copia el token.
2. Escribe cualquier mensaje a tu bot nuevo.
3. Abre `https://api.telegram.org/bot<TOKEN>/getUpdates` y copia el número de `"chat":{"id": ...}`.

## 2. GitHub
Crea un repositorio **privado** y sube todos estos archivos. Nunca subas el token.

## 3. Railway
1. **New Project → Deploy from GitHub repo** y elige el repositorio.
2. En **Variables** añade `TELEGRAM_TOKEN` y `TELEGRAM_CHAT_ID`, y despliega.
3. Te llegará «Bot activo» a Telegram. En los logs verás `Escaneadas N monedas`.

No necesita dominio público. Si los logs muestran errores 403/451, cambia la región del servicio a Europa.

## Ajustes (variables opcionales)
| Variable | Por defecto | Para qué |
|---|---|---|
| `TIMEFRAME` | `15m` | `5m`, `15m`, `1h`, `4h`… |
| `BB_MULT` | `3.0` | Más alto = menos señales (con `BB_LEN` 20 no puede pasar de 4,3) |
| `BB_LEN` | `20` | Velas de la banda |
| `RSI_ALTO` / `RSI_BAJO` | `80` / `20` | Filtro de RSI |
| `MIN_VOL_24H` | `1000000` | Volumen mínimo en USDT (descarta monedas muertas) |
| `MAX_SENALES` | `10` | Máximo de avisos por escaneo |
| `ENFRIAMIENTO_VELAS` | `4` | No repetir moneda y lado durante N velas |
| `EXCLUIR` | `NCSK,NCCO,NCFX,NCSI` | Vacío para incluir acciones, forex, etc. |
