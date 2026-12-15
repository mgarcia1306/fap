# FARO · Actualidad y cobertura regional

Cloudflare invoca `.github/workflows/actualidad.yml` por `workflow_dispatch` aproximadamente cada 15 minutos. El flujo consulta publicaciones y cambios de Compra Ágil v2. Si falla la lectura de FARO o alguna página, o si la base llega a 425.000.000 bytes, el monitor no confirma esa ventana.

## Actualidad

`python monitor_supabase.py --modo actualidad` lee desde el cursor confirmado menos 20 minutos de solapamiento. Con ciclos separados por 15 minutos, consulta 35 minutos de ambas fuentes. Mantiene 90 minutos al iniciar, al cambiar el desfase horario y como máximo en actualidad. Una brecha más larga se registra para recuperación regional. Un cursor futuro detiene el ciclo.

Cuando el cursor lleva más de 20 minutos de atraso se confirman tramos consecutivos. Se aplica el solapamiento largo una vez al inicio y un segundo en los límites internos. Un remanente inferior a dos minutos se incluye en el último tramo para evitar dos consultas adicionales. Si se interrumpe un tramo, el cursor queda al final del último que confirmó ambas fuentes y su escritura. La recuperación de brechas y nuevas regiones se registra antes del primer avance. Se evita partir una ventana que cruza el cambio horario. Lee de FARO.public.clientes la unión de coberturas activas con ambos consentimientos e inicio cumplido. La vigencia para enviar se aplica aparte. Una cobertura nacional habilita las 16 regiones. Sin cobertura se mantienen al día las fichas existentes y se omiten altas.

La región es la del organismo comprador en `institucion.region`. Por código se elige la versión más reciente de la ventana. Una contradicción de estado, región, llamado o cierre impide dar de alta la publicación ambigua. Las compras existentes siguen recibiendo cierres y cambios. La fecha de publicación puede ser anterior al piloto.

En radar_faro, `faro_guardar_seleccion` valida lotes de hasta 50 bajo bloqueo por código antes de llamar a `faro_guardar_oportunidad`. El cursor `compra_agil_v2_reciente` solo avanza tras confirmar las escrituras y registrar las regiones.

## Recuperación y alertas

El flujo ejecuta primero actualidad, luego el piloto comercial y finalmente las ventanas regionales pendientes. Si actualidad falla o se aplaza, el piloto puede atender la cola con detalles vigentes, sin pedir nuevas fichas. La recuperación regional exige una ventana reciente confirmada. Un fallo comercial no cancela la recuperación.

- `--modo regiones` recupera siete días por región nueva o reactivada, con hasta cuatro ventanas de una hora por ejecución. Comparte las consultas cuando los intervalos coinciden. En `sincronizaciones`, cada `faro_region_N` registra hasta dónde se confirmó y su meta `recuperar_hasta`. El estado pendiente significa cobertura incompleta. Una interrupción mayor a 90 minutos amplía la recuperación hasta el retorno del monitor.
- `motor_comercial.yml` procesa los perfiles ficticios autorizados y atiende la cola disponible. Ver [piloto comercial](PILOTO_COMERCIAL.md).
- `--modo historico` conserva su cursor manual independiente `compra_agil_v2`.

Las fechas de origen de v2 representan hora local de Chile aunque vengan marcadas como UTC. Los cursores y las marcas de detección sí representan instantes reales.

## Límite compartido de ChileCompra

La [política de ChileCompra](https://www.chilecompra.cl/api/) publica 10.000 solicitudes por ticket al día y contempla restricciones por IP. El uso de un mismo ticket en otros sistemas queda fuera del conteo de FARO. Se desconoce la hora de reinicio y la cuota por minuto o endpoint.

La migración `20261215195952_faro_cuota_chilecompra` en radar_faro guarda una fila privada con hasta 25 acumulados horarios. Se incluye la hora completa que contiene el inicio de las últimas 24 horas. El contador comienza al desplegar los clientes actualizados. Usa permisos concedidos, por lo que una interrupción antes de transmitir puede consumir un permiso de forma conservadora. Las cifras de los trabajos registran por separado los intentos de red. El ticket nunca llega a la base.

Las llamadas pasan por `faro_api_tomar` y `faro_api_cerrar`, solo para service_role. El turno exclusivo caduca tras 90 segundos en caso de interrupción. La separación mínima entre inicios es una decisión local de FARO. Se aplican 1,25 segundos para listados, 5 segundos entre detalles y 30 segundos al pasar de un listado a detalle. La consulta manual de diagnóstico y la verificación de retención comparten el control.

Una respuesta 429 persiste una pausa global. Se admite Retry-After en segundos o fecha HTTP. Sin indicación válida, FARO espera 2, 4, 8, 16 o 30 minutos según los 429 recientes. Los listados permiten un único reintento por proceso ante un 429 en el primer intento de una página. Se espera la pausa completa y se solicita un turno nuevo. Si la pausa supera 120 segundos, se aplaza al próximo ciclo. Los errores transitorios de conexión o servidor permiten hasta tres intentos en total. Cada intento vuelve a pasar por el control de cuota. Las páginas parciales nunca adelantan el cursor.

En Actions, los eventos JSON `ventana`, `etapa`, `http_429`, `reintento` y `aplazada` registran duración, consultas por recurso, páginas, subdivisiones, esperas y pausas. Cada etapa incluye las subetapas. Para totalizar, usar solo actualidad, bestia_2 y regiones. Un estado parcial deja trabajo pendiente para otro ciclo.
