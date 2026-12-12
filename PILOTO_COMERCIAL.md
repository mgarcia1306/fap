# Bestia 2 · Compra Ágil

## Operación del piloto desde el 12 de diciembre de 2026

El formulario de Firebase llama a las funciones de alta y activación en FARO. El alta, el reenvío y los informes usan Gmail SMTP con TLS implícito en el puerto 465. Resend se conserva como respaldo manual del correo de activación original. Una pérdida de confirmación no conmuta de proveedor. La prueba mantiene el bloqueo de alta y envío a terceros hasta autorización expresa. El cliente ficticio se registró y activó el 9 de diciembre. Se confirmó la recepción del informe del 12 de diciembre en INBOX por Message-ID en modo de lectura.

El flujo manual `motor_comercial.yml` funciona sin disparadores por publicación. Con `entrega_piloto` se admite evaluar sin enviar, entregar desde caché sin consumir consultas o ejecutar el ciclo completo para los perfiles autorizados y activos. Si el resultado de SMTP es incierto, revisar la reserva antes de actuar. Una entrega aceptada no se reintenta por falta de confirmación en INBOX.

Sin `entrega_piloto`, la opción `enriquecer` permite evaluar perfiles activos y encolar sin transporte de correo. Para la revisión privada de la prueba gratuita, ejecutar localmente `python motor_alertas.py --borradores <directorio_privado>` con las dos credenciales independientes. Se preparan borradores de alertas pendientes desde las 09:00 de Chile, sin destinatario. Los archivos temporales del runner se descartan. Los datos de clientes no se incluyen en artefactos públicos.

El orden de consulta privilegia productos, rubros y señales parciales, alternando regiones a igualdad de prioridad. El presupuesto compartido es de cinco consultas por 15 minutos. Se comprueban vigencia, exclusiones, monto y cobertura antes de reservar. Las compras sin señal en el título o sin cupo quedan pendientes. Las categorías del catálogo de faro-web están fijadas por commit y SHA-256. Para un rubro reconocido y un producto textual se exige coincidencia de ambos en una misma línea. Los informes identifican la línea pertinente y advierten cuando existen otros productos.

## Fuente operativa de perfiles

Bestia 2 lee exclusivamente `public.clientes` del proyecto **FARO**
(`hgffemxgrfpmavwrijwf`) por GET al API REST. Usa la clave primaria
`rut_empresa` como identificador y pagina por esa clave. Omite correo, teléfono y
persona de contacto. **radar_faro** (`kqoxbbhazxlnqifzvfzh`) conserva oportunidades,
reservas, caché y cola de alertas. La aplicación relaciona ambos proyectos mediante
el identificador en la cola. El esquema y los permisos de las bases se conservan.

La selección requiere estado activo, ambos consentimientos verdaderos y vigencia al
instante de lectura. Prueba requiere fecha de término. REGIONAL usa el arreglo de regiones
y NACIONAL requiere un arreglo vacío. Las fichas antiguas con cobertura o consentimiento
indeterminados quedan fuera. Los códigos numéricos explícitos de rubros o productos
y los nombres declarados en productos_estrella permiten matching. Un rubro descriptivo
por sí solo no acredita un producto. Se aplican exclusiones y límites de monto en CLP.

## Ejecución manual

Con Python 3.12 y openpyxl 3.1.5:

    python -m unittest discover -v
    python motor_alertas.py --region 14

La simulación utiliza FARO_CLIENTES_SECRET_KEY para FARO. SUPABASE_URL debe ser
https://kqoxbbhazxlnqifzvfzh.supabase.co y SUPABASE_SECRET_KEY corresponde al radar.
La configuración del flujo manual referencia esos dos secretos por separado.
La ausencia o el rechazo de la credencial de clientes interrumpe la ejecución.
Con cero perfiles elegibles la ejecución termina antes de leer candidatas.
Para enriquecer usar --enriquecer y CHILECOMPRA_TICKET. Para registrar coincidencias
usar --encolar. El flujo manual incluye ambas acciones sólo al marcar enriquecer.

## Antecedentes del registro (30 de noviembre de 2026)

La migración aplicada 20261127021935 en FARO agregó los campos de consentimiento,
cobertura y flexibilidad, activó RLS y retiró los permisos públicos de clientes.
La consulta de selección ejecutada bajo service_role devolvió cero filas elegibles.
El único registro estaba inactivo. El formulario de faro-web/main envía por POST
a Apps Script. El desarrollo local de develop documenta registrar-cliente,
activar-cliente y la migración propuesta 20261127_registro_confirmacion_faro.sql.
El proyecto FARO tenía cero Edge Functions desplegadas y no tenía las RPC de registro
pendiente y activación. La conexión de ese desarrollo con la tabla queda pendiente de
despliegue y prueba desde la copia local original. No se probó un alta de cliente real.

Para generar archivos .eml locales utilizar --borradores /directorio/privado y
opcionalmente --plantilla /ruta/correo_oportunidades.html. Los .eml carecen de
destinatario y contienen el XLSX. Cada ejecución revalida el matching y prepara
una vista de las alertas vigentes disponibles. La plantilla de faro-web y sus imágenes CID están incluidas. Los borradores no constituyen
un historial de entregas. Usar un directorio nuevo por lote. El formato de tabla,
enlaces y alineación proceden del reporte de Compra Ágil del repositorio original.

## Controles y decisiones del piloto

La vista une candidatas elegibles y caché válida. La lectura avanza por ID en
páginas de 200. La prioridad por productos y rubros del conjunto de perfiles decide el orden de
enriquecimiento. La RPC de reserva serializa por bloqueo transaccional las solicitudes de Bestia 2
y concede hasta cinco en una ventana móvil de 15 minutos entre procesos.
Los intentos fallidos consumen cupo. Bestia 1 conserva su presupuesto y sus cursores.
La escritura de detalle verifica versión y fecha bajo bloqueo compartido de fila.
La cola aplica unicidad por cliente, oportunidad y llamado, y comprueba vigencia
antes de insertar. Prueba queda disponible a las 09:00, Pro a las 09:00 y 17:00,
Premium inmediatamente (America/Santiago). Se omiten las que cierran antes del turno.

## Historial del piloto anterior a la corrección de fuente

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
El adaptador anterior admitía PRODUCTOS_SERVICIOS, EXCLUSIONES, COBERTURA y
plan GRATUITO. 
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

La revisión posterior sustituyó ese adaptador y su CSV ficticio en el flujo manual.
Las 58 pruebas locales incluyen lectura paginada, separación de credenciales, vigencia,
consentimiento y salida con cero perfiles. La validación SQL en FARO fue de solo lectura.
Queda pendiente verificar la credencial de clientes desde el runner operativo.

## Entrega a dos perfiles

Las dos huellas SHA-256 autorizadas en entrega_piloto.py coinciden con las de faro-web. Se descartan alias y terceros. FARO_PILOT_EMAIL y SMTP_USER mantienen el buzón original de FARO. La segunda dirección procede de public.clientes del proyecto FARO y se valida por su huella antes de consultar el perfil completo. La activación, el consentimiento, la prueba vigente y la cobertura son individuales. La ausencia de una segunda alta no bloquea el primer perfil.

En Actions elegir **Piloto comercial manual**, marcar entrega_piloto y seleccionar el modo.

- **evaluar** consulta una sola vez la unión de las regiones y reserva hasta cinco detalles en total por cada 15 minutos. Persiste la caché y muestra recuentos, sin enviar.
- **entregar** usa únicamente la caché vigente compartida. Cada cliente recibe un mensaje independiente y un Excel con sus coincidencias.
- **completo** combina ambas operaciones en ese orden.

La clave única combina cliente, oportunidad y llamado. Solo se reservan alertas pendientes. Se revalida cada destinatario antes de transmitir y se cambia la reserva a incierta antes de DATA. Ante interrupciones, verificar el estado de ese cliente antes de cualquier intervención manual. La aceptación de Gmail queda registrada por separado de la recepción. La comprobación IMAP se limita al mensaje enviado al propio buzón de FARO. El segundo buzón confirma su recepción de manera independiente.
