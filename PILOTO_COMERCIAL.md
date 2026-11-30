# Bestia 2 · Compra Ágil

Piloto manual, Los Ríos, independiente del monitor de actualidad. La empresa ficticia
FICTICIA-MATERIALES usa el segmento UNSPSC 30 y la familia 3116. El flujo manual existente en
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
una vista de las alertas vigentes disponibles. La plantilla de faro-web y sus imágenes CID están incluidas. Los borradores no constituyen
un historial de entregas. Usar un directorio nuevo por lote. El formato de tabla,
enlaces y alineación proceden del reporte de Compra Ágil del repositorio original.

## Controles y decisiones del piloto

La vista une candidatas elegibles y caché válida. La lectura avanza por ID en
páginas de 200. La prioridad léxica original de ferretería decide el orden de
enriquecimiento. Para perfiles con UNSPSC, se exige un producto con código coincidente. Para fichas del formulario de faro-web sin códigos se exige el término literal en una línea de producto. Se respetan exclusiones y los límites de monto en CLP.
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

El commit inicial 5855fadd pasó CI. La primera ejecución en vivo (53337806,
Actions 46350570552) consumió cinco solicitudes: cuatro detalles guardados, un error
de detalle cuya causa no quedó registrada. Ese error detuvo las consultas; el motor
ahora informa la clase de excepción y el estado HTTP si existe, y continúa procesando
las coincidencias disponibles en caché.

Se localizó el formulario y la plantilla original en mgarcia1306/faro-web. Se integró
su HTML con sus dos imágenes y se corrigió la referencia al tipo de adjunto.
Los perfiles actuales permiten PRODUCTOS_SERVICIOS, EXCLUSIONES, COBERTURA y
plan GRATUITO. El lector conserva compatibilidad con las fichas basadas en UNSPSC.
Se aplicó la migración faro_motor_montos. Se verificaron los permisos anónimos de la
cola y la reserva: ambos denegados.

El perfil ficticio inicial sólo ofrecía el segmento 30. Para probar el catálogo de
ferretería se agregó explícitamente la familia 3116. La ejecución 46350852528
(commit 46476a69) procesó 202 candidatas, 4 detalles en caché y 198 pendientes,
sin llamadas de detalle. Registró 2 alertas y generó un borrador. La repetición
confirmó cero consultas y cero inserciones. Se consultó la cola real: 4777-1063-COT26
(primer llamado) y 4777-1055-COT26 (segundo). El SQL y la prueba local verifican
también ambos llamados sobre una misma oportunidad. Se conservaron la caché, las
reservas y las alertas del piloto. El flujo definitivo sólo acepta workflow_dispatch.
Las pruebas finales locales suman 54.

Pendiente contrastar con una lectura privada de la hoja real faro_db. La prueba
de perfiles utilizó entradas ficticias de los formatos de ambos formularios.
El parámetro SELLO_MUJER no se utiliza para inferir requisitos de participación.
El piloto genera borradores, sin entregas SMTP ni acuses. No se modificó Bestia 1.
