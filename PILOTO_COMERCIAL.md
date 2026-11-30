# Bestia 2 · Compra Ágil

Piloto manual, Los Ríos, independiente del monitor de actualidad. La empresa ficticia
FICTICIA-MATERIALES usa el segmento UNSPSC 30. El flujo manual existente en
motor_comercial.yml empieza en simulación. Con el indicador enriquecer habilitado
reserva solicitudes, actualiza la caché y crea alertas para esa empresa. No tiene cron,
transporte SMTP ni publicación de los borradores.

## Ejecutar

Con Python 3.12 y openpyxl 3.1.5, ejecutar python -m unittest discover -v.
Para una simulación con datos actuales, usar:

    python motor_alertas.py --region 14 --perfiles /ruta/privada/clientes.csv

SUPABASE_URL y SUPABASE_SECRET_KEY se leen del entorno. Para obtener hasta cinco
detalles usar --enriquecer y CHILECOMPRA_TICKET. Para registrar coincidencias usar
--encolar. Para leer directamente CLIENTES sustituir --perfiles por --sheets y
configurar FARO_SHEET_ID y FARO_SHEETS_TOKEN (OAuth de lectura, renovado por el operador).
El CSV admite las columnas de CLIENTES y omite correos y teléfonos.
La ausencia de perfiles permite auditar la caché regional. Un CSV sin perfiles
vigentes evita los gastos de detalle.

Para generar archivos .eml locales utilizar --borradores /directorio/privado y
opcionalmente --plantilla /ruta/correo_oportunidades.html. Los .eml carecen de
destinatario y contienen el XLSX. Cada ejecución revalida el matching y prepara
una vista de las alertas vigentes disponibles. Los borradores no constituyen
un historial de entregas. Usar un directorio nuevo por lote. El formato de tabla,
enlaces y alineación proceden del reporte de Compra Ágil del repositorio original.

## Controles y decisiones del piloto

La vista une candidatas elegibles y caché válida. La lectura avanza por ID en
páginas de 200. La prioridad léxica original de ferretería decide el orden de
enriquecimiento. El reconocimiento comercial exige un producto UNSPSC coincidente.
La RPC de reserva serializa por bloqueo transaccional las solicitudes de Bestia 2
y concede hasta cinco en una ventana móvil de 15 minutos entre procesos.
Los intentos fallidos consumen cupo. Bestia 1 conserva su presupuesto y sus cursores.
La escritura de detalle verifica versión y fecha bajo bloqueo compartido de fila.
La cola aplica unicidad por cliente, oportunidad y llamado, y comprueba vigencia
antes de insertar. Prueba queda disponible a las 09:00, Pro a las 09:00 y 17:00,
Premium inmediatamente (America/Santiago). Se omiten las que cierran antes del turno.

## Verificación del 30 de noviembre de 2026

50 pruebas originales en main, incluidas las ocho comerciales. Tras integrar los
cambios, 52 pruebas locales. Una empresa ficticia recorre CSV, enriquecimiento simulado,
matching, caché, reintento, segundo llamado y XLSX recuperado de un mensaje MIME.
En radar_faro se aplicaron faro_motor_comercial_piloto y faro_motor_cache_atomica.
La prueba SQL transaccional con rollback verificó cinco reservas, rechazo de la sexta,
deduplicación, invalidación de caché y segundo llamado. Consultar la vista mostró
166 primeros y 36 segundos llamados vigentes en Los Ríos en esa lectura.

La plantilla HTML original y el acceso privado a la hoja real no estaban en los
repositorios revisados. Pendientes la validación contra la hoja real y su plantilla,
el transporte de producción y la confirmación de entrega. No se habilitó distribución
a clientes ni se modificó el monitor.
