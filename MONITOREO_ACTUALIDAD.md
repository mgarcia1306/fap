# FARO · Actualidad y cobertura regional

Cloudflare invoca `.github/workflows/actualidad.yml` por `workflow_dispatch` aproximadamente cada 15 minutos. El flujo consulta publicaciones y cambios de Compra Ágil v2. Si falla la lectura de FARO o alguna página, o si la base llega a 425.000.000 bytes, el monitor no confirma esa ventana.

## Actualidad

`python monitor_supabase.py --modo actualidad` revisa los últimos 90 minutos. Lee de FARO.public.clientes la unión de coberturas activas con ambos consentimientos e inicio cumplido. La vigencia para enviar se aplica aparte. Una cobertura nacional habilita las 16 regiones. Sin cobertura se mantienen al día las fichas existentes y se omiten altas.

La región es la del organismo comprador en `institucion.region`. Por código se elige la versión más reciente de la ventana. Una contradicción de estado, región, llamado o cierre impide dar de alta la publicación ambigua. Las compras existentes siguen recibiendo cierres y cambios. La fecha de publicación puede ser anterior al piloto.

En radar_faro, `faro_guardar_seleccion` valida lotes de hasta 50 bajo bloqueo por código antes de llamar a `faro_guardar_oportunidad`. El cursor `compra_agil_v2_reciente` solo avanza tras confirmar las escrituras y registrar las regiones.

## Recuperación y alertas

Tras un ciclo reciente correcto, el flujo invoca por separado la recuperación y el piloto comercial. Ambas tareas tienen control de concurrencia propio.

- `--modo regiones` recupera siete días por región nueva o reactivada, con hasta cuatro ventanas de una hora por ejecución. Comparte las consultas cuando los intervalos coinciden. En `sincronizaciones`, cada `faro_region_N` registra hasta dónde se confirmó y su meta `recuperar_hasta`. El estado pendiente significa cobertura incompleta. Una interrupción mayor a 90 minutos amplía la recuperación hasta el retorno del monitor.
- `motor_comercial.yml` procesa los perfiles ficticios autorizados y atiende la cola disponible. Ver [piloto comercial](PILOTO_COMERCIAL.md).
- `--modo historico` conserva su cursor manual independiente `compra_agil_v2`.

Las fechas de origen de v2 representan hora local de Chile aunque vengan marcadas como UTC. Los cursores y las marcas de detección sí representan instantes reales.
