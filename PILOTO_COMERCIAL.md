# Bestia 2 · Compra Ágil

## Operación del piloto

El formulario de Firebase llama a las funciones de alta y activación en FARO. El alta, el reenvío y los informes usan Gmail SMTP con TLS implícito en el puerto 465. Resend se conserva como respaldo manual del correo de activación original. Una pérdida de confirmación no conmuta de proveedor. La prueba mantiene el bloqueo de alta y envío a terceros hasta autorización expresa. El cliente ficticio se registró y activó el 9 de diciembre. Se confirmó la recepción del informe del 12 de diciembre en INBOX por Message-ID en modo de lectura.

El monitor llama a `motor_comercial.yml` en modo programado después de cada ingesta reciente correcta. Si la ingesta queda incompleta, el flujo usa exclusivamente la cola de alertas y su caché vigente. Se evalúan juntos todos los perfiles ficticios activos de los tres planes con buzón autorizado. Las alertas se entregan en el primer ciclo correcto desde su turno, incluso si no hay coincidencias nuevas. Se cotejan el perfil, la versión de la compra, el llamado, la reapertura y el cierre antes de transmitir. Una reapertura acreditada por el historial puede originar una alerta nueva. Un cambio de texto por sí solo no la habilita.

El correo y el Excel separan la región compradora de la dirección declarada en `payload.entrega.direccion_entrega`. Se advierten diferencias explícitas y direcciones inciertas. No se geocodifica ni se descarta por dirección. El proveedor debe revisar las bases y los adjuntos.

El flujo también admite ejecución manual. Con `entrega_piloto` se admite evaluar sin enviar, entregar desde caché sin consumir consultas o ejecutar el ciclo completo para los perfiles autorizados y activos. Si el resultado de SMTP es incierto, revisar la reserva antes de actuar. Una entrega aceptada no se reintenta por falta de confirmación en INBOX.

Sin `entrega_piloto`, la opción `enriquecer` permite evaluar perfiles activos y encolar sin transporte de correo. Para la revisión privada de la prueba gratuita, ejecutar localmente `python motor_alertas.py --borradores <directorio_privado>` con las dos credenciales independientes. Se preparan borradores sin destinatario para alertas pendientes que ya alcanzaron su turno. Los archivos temporales del runner se descartan. Los datos de clientes no se incluyen en artefactos públicos.

El orden de consulta privilegia productos, rubros y señales parciales, alternando regiones a igualdad de prioridad. El presupuesto compartido es de cinco consultas por 15 minutos. Se comprueban vigencia, exclusiones, monto y cobertura antes de reservar. Las compras sin señal en el título o sin cupo quedan pendientes. Las categorías del catálogo de faro-web están fijadas por commit y SHA-256; el motor lee la copia local verificada de fap. Para un rubro reconocido y un producto textual se exige coincidencia de ambos en una misma línea. Los informes identifican la línea pertinente y advierten cuando existen otros productos.

## Restricciones de ChileCompra

El [control compartido](MONITOREO_ACTUALIDAD.md) obtiene el turno y ejecuta la reserva de detalle en la misma transacción. Cada solicitud de detalle, incluso una rechazada, consume una de las cinco reservas compartidas con retención en 15 minutos. Una compra ya reservada espera a otro ciclo tras expirar tanto la pausa común como su propia reserva. No hay reintentos inmediatos de detalle.

Ante un 429 se detienen las solicitudes de detalle restantes. Se mantienen el procesamiento de la caché, la cola y las validaciones antes de SMTP. En Actions una advertencia y el estado parcial distinguen el aplazamiento de un error que requiere intervención. El resumen diferencia consultas, respuestas, detalles guardados, coincidencias, nuevas alertas en cola, alertas y mensajes aceptados por Gmail. La aceptación SMTP y la recepción en bandeja se verifican por separado.

## Horarios de entrega

La migración `20261215054708_faro_planes_horarios_entrega` se aplica exclusivamente en FARO. Su SQL está en [faro_planes.sql](supabase/sql/faro_planes.sql). Bestia 2 lee `public.planes` en cada ejecución. El arreglo opcional `public.clientes.horarios_entrega` reemplaza los horarios del plan solo para ese cliente. NULL vuelve a heredar el plan. Se usan horas locales diarias, sin duplicados y con precisión de minutos. La aplicación detiene la entrega si no puede validar la configuración.

| Configuración | Horarios de Chile, todos los días |
|---|---|
| Gratuito (prueba) | 09:00 |
| Pro | 09:00 y 17:00 |
| Premium | Inmediato |
| Dos perfiles ficticios autorizados | 01:00, 09:00 y 17:00 |

El cron de `motor_comercial.yml` revisa la cola a cada hora en America/Santiago, con dos revisiones adicionales a la 01:20 y 01:40. No activa Bestia 1 ni solicita detalles. Reutiliza la caché vigente y comparte el bloqueo de concurrencia del piloto. El monitor sigue evaluando y despachando en sus ciclos habituales. GitHub puede demorar el inicio de un trabajo. Si un turno ya venció y sigue siendo válido, la siguiente revisión lo atiende sin aplazarlo.

El modo programado consulta las reservas pendientes por RUT sin limitar al plan anterior. Si cambió el plan y la oportunidad sigue siendo compatible, mueve la misma reserva al plan vigente y recalcula su próximo turno (inmediato si no hay horario). Si no cambió el plan, conserva la entrega debida de un turno válido. La actualización compara cliente, plan anterior, oportunidad, llamado, reapertura, estado pendiente y hora anterior. Si la oportunidad cierra, ya no coincide o el perfil vence para el turno, se omite. No se crean duplicados: la clave de la reserva no incluye el plan. Las reservas preparadas, aceptadas, fallidas o inciertas no se modifican. El envío exige plan vigente y relectura del perfil antes de SMTP; la ejecución manual no fuerza reservas de un plan anterior. Los cambios de plan u horario no autorizan destinatarios nuevos.

## Fuente operativa de perfiles

Bestia 2 lee exclusivamente `public.clientes` del proyecto **FARO**
(`hgffemxgrfpmavwrijwf`) por GET al API REST. Usa la clave primaria
`rut_empresa` como identificador y pagina por esa clave. La evaluación general omite correo, teléfono y persona de contacto. El piloto autoriza únicamente los dos correos mediante huellas, pero identifica y pagina clientes por `rut_empresa`; varios RUT pueden compartir un correo sin compartir sus alertas. **radar_faro** (`kqoxbbhazxlnqifzvfzh`) conserva oportunidades,
reservas, caché y cola de alertas. La aplicación relaciona ambos proyectos mediante
el identificador en la cola. La cola usa una clave que distingue reaperturas.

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

## Borradores privados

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
La cola aplica unicidad por cliente, oportunidad, llamado y reapertura, y comprueba vigencia
antes de insertar. Se omiten las compras que cierran antes del turno o en el instante de entrega.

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
reservas y las alertas del piloto. El flujo original sólo aceptaba workflow_dispatch.
Las pruebas finales locales suman 54.

La revisión posterior sustituyó ese adaptador y su CSV ficticio en el flujo manual.
Las 58 pruebas locales incluyen lectura paginada, separación de credenciales, vigencia,
consentimiento y salida con cero perfiles. La validación SQL en FARO fue de solo lectura.
La ejecución 49203972697 verificó la credencial en el runner con dos perfiles elegibles.

## Entrega a dos perfiles

Las dos huellas SHA-256 autorizadas en entrega_piloto.py coinciden con las de faro-web. Se descartan alias y terceros. FARO_PILOT_EMAIL y SMTP_USER mantienen el buzón original de FARO. Las direcciones proceden de public.clientes del proyecto FARO y se validan por su huella antes de consultar el perfil completo por RUT. La protección del perfil ficticio original (nombre de empresa y buzón original) se vincula a su RUT. La cobertura, los rubros, los productos y los horarios pueden cambiar desde FARO, sujetos a las validaciones comerciales y a la relectura previa a SMTP. La activación, el consentimiento, la vigencia de cualquiera de los tres planes y la cobertura son individuales. La ausencia de una segunda alta no bloquea el primer perfil.

En Actions elegir **FARO - Piloto comercial**, marcar entrega_piloto y seleccionar el modo.

- **evaluar** consulta una sola vez la unión de las regiones y reserva hasta cinco detalles en total por cada 15 minutos. Persiste la caché y muestra recuentos, sin enviar.
- **entregar** usa únicamente la caché vigente compartida. Cada cliente recibe un mensaje independiente y un Excel con sus coincidencias.
- **completo** combina ambas operaciones en ese orden.

La clave única combina cliente, oportunidad, llamado y reapertura. Solo se reservan alertas pendientes. Se relee cada cliente por RUT y se comprueba que su correo autorizado y su perfil continúen siendo los mismos antes de transmitir y se cambia la reserva a incierta antes de DATA. Ante interrupciones, verificar el estado de ese cliente antes de cualquier intervención manual. La aceptación de Gmail queda registrada por separado de la recepción. La comprobación IMAP se limita al mensaje enviado al propio buzón de FARO. El segundo buzón confirma su recepción de manera independiente.

## Candidato de desarrollo: términos alternativos de rubro v4 (18-12-2026)

El catálogo de faro-web añade equivalencias confirmables en el registro y
señales de búsqueda. Bestia 2 carga ambas como señales de título **solo**
para los rubros canónicos ya declarados, con prioridad 1. Los niveles
4/3/2, los códigos anteriores, las exclusiones, cobertura, monto, vigencia,
categorías y `evaluar()` no cambian. No se normaliza automáticamente un rubro
manual no confirmado. No se cambia la cuota compartida ni la cola.

La comparación del candidato con la versión anterior sobre 2.338 candidatas
de la madrugada del 18/12, mismos perfiles/turnos y mismo conjunto de filas,
en simulación sin escrituras ni consultas de detalle, cambió 27 títulos de
prioridad 0 a 1. Las 56 fichas en caché y seis pares perfil/oportunidad
coincidentes fueron idénticos. Las 27 son candidatas a detalle, no matches.
El presupuesto de 5 por 15 minutos es compartido con retención; no se
garantizan fechas de consulta o entrega. La muestra no es una transacción
atómica (se obtuvo por particiones en una ventana de 38 segundos).

No fusionar ni ejecutar en producción sin autorización. Para validar:
`python -m unittest discover -v`. El pin inmutable del catálogo y su SHA-256
se cambian juntos. Para revertir, revertir el cambio completo del motor
(incluido el pin), no alterar la cola ni revertir registros de clientes.

## Impresión del correo (20-12-2026)

La plantilla de alertas utiliza estilos en línea y bloques fluidos (sin tablas que encierren todo el contenido), con dimensiones HTML explícitas para ambas imágenes CID. Las imágenes de `templates/` se optimizan físicamente (cabecera a 240 px y pie a 90 px) para que no ocupen la página si el cliente de correo elimina estilos o atributos. Los originales de mayor resolución no se requieren en el reporte. El archivo Excel y los datos comerciales se mantienen. La prueba automatizada elimina la hoja CSS y comprueba dimensiones intrínsecas, atributos HTML, enlace y adjunto. La vista de impresión exacta de cada cliente debe comprobarse con un correo real; no se garantiza que Gmail mantenga los saltos de página.


## Catálogo local verificado (25-12-2026)

El catálogo oficial sigue siendo `faro-web/data/rubros_faro.json` en el
commit indicado por `CATALOGO_COMMIT` de `perfiles_alertas.py`. En fap
se incluye una copia exacta, `rubros_faro_v4.json`, idéntica a la del
Laboratorio del Centro de Control. Bestia 2 la carga desde el directorio
del módulo, comprueba su tamaño y SHA-256, y conserva el resultado en
caché durante cada proceso. No hace descargas en tiempo de ejecución ni
recurre a un catálogo sin verificar si el archivo falta o está alterado.

Al cambiar la versión oficial, copiar sus bytes exactos (sin reformatear)
a `rubros_faro_v4.json`, actualizar `CATALOGO_COMMIT` y
`CATALOGO_SHA256` en el mismo commit y ejecutar
`python -m unittest discover -b -v`. Comprobar también que el catálogo
del Laboratorio coincide. `.gitattributes` preserva los bytes al hacer
checkout en Windows y Linux. No se modifican el algoritmo de coincidencias,
los perfiles, las alertas ni las bases de datos.

## Candidato local: despacho dirigido por la cola (28-12-2026)

Base de referencia: main 9e854c748b13c2111189320f0498c132ba695403.
En los modos programado y cola, leer primero las alertas pendientes de
cada perfil y consultar solamente sus oportunidades en faro_candidatos,
en lotes de hasta 100 identificadores. Compartir las fichas (también las
ausentes) entre perfiles durante el despacho; no persistir otra caché.
Sin pendientes no se consulta faro_candidatos durante el despacho.
Conservar la clave completa de convocatoria y reapertura, filtros
comerciales, reprogramación por cambios de plan/horario, verificación
de vigencia antes de SMTP, reservas y estados de entrega. Los modos
manuales conservan su barrido de caché, y la evaluación comercial
previa sigue sin cambios. Una etapa cache_entrega se registra por perfil
programado; deben sumarse sus duraciones al comparar ciclos.

Ensayo aislado: 120 pruebas en la base y 121 en el candidato, aprobadas
con conexiones de red bloqueadas. Comparación simulada con 5.000 fichas
vigentes y tres perfiles: 26 consultas a faro_candidatos en el despacho
anterior frente a 0 con cola vacía, 1 con 10 fichas compartidas, 3 con
30 fichas distintas; idénticos lotes seleccionados. No incluye consultas
de la evaluación comercial, del resto de la cola ni la verificación
final de SMTP. No representa minutos facturados ni medición en Render.
Sin despliegue, migración de datos ni cambios en producción.

## Candidato local: reutilizar transformaciones de matching (28-12-2026)

Sobre el candidato de despacho por cola, el módulo matching_alertas.py
reutiliza normalizaciones Unicode, conjuntos inmutables de palabras
y comparaciones de prefijos UNSPSC mediante cachés LRU acotadas por
proceso (2.048 normalizaciones, 2.048 conjuntos de palabras, 4.096 pares
de códigos). Textos de más de 512 caracteres se calculan sin retenerse
en las cachés. La función pública palabras() sigue devolviendo un
conjunto mutable independiente. No se guardan decisiones de matching
ni perfiles, ni se cambia una regla de exclusión, monto, cobertura,
prioridad, categoría o producto. No requiere inventar un estado
persistente ni modificar la base.

Pruebas locales: 124 aprobadas con red bloqueada. Comparación directa
con el original de 9.000 pares perfil/oportunidad, con exclusiones,
montos y cambios de textos: mismas prioridades, decisiones y 426
listas de productos coincidentes. Otra prueba de 25.000 pares con
títulos únicos y descripciones largas: resultados idénticos; CPU
4,732 s frente a 2,504 s. Las cifras sólo corresponden a los escenarios
sintéticos del motor, no a latencia real de GitHub/Render.

Repetición del benchmark del 27-12-2026 con el mismo script, fixture
verificado de laboratorio (606d30c54d2d2322fc10a1e131e2c5c73786094f),
y ambos motores ejecutados nuevamente en procesos independientes:
5.000 oportunidades por escenario, sin red ni escrituras. Una ejecución
por variante. Todos los contadores funcionales coinciden.

| Perfiles | Caché de detalle | CPU anterior (s) | CPU nuevo (s) | RSS pico anterior (MiB) | RSS pico nuevo (MiB) | Coincidencias idénticas |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 3 variados | 12% | 0,583 | 0,097 | 28,29 | 29,64 | 243 |
| 100 variados | 12% | 18,330 | 3,296 | 55,58 | 56,95 | 4.022 |
| 100 similares | 12% | 16,685 | 2,667 | 55,63 | 56,05 | 9.366 |
| 100 variados | 100% | 56,031 | 11,276 | 57,42 | 58,70 | 33.212 |

RSS es el máximo del proceso, no del contenedor. Los datos repetidos
del fixture favorecen la reutilización de texto; el escenario con títulos
únicos muestra un ahorro menor. Ningún porcentaje se extrapola a la
facturación ni a las consultas reales. No se desplegó ni modificó main.

## Numeración comercial (despliegue controlado)
- `supabase/sql/faro_informes_propuesto.sql` se destina a FARO, no a radar_faro.
  Registro por cliente, folio creciente, identificador SMTP único y huella de las claves
  de oportunidad/llamado/reapertura; los intentos se registran por separado.
  El contador de aceptados es el número de informes con estado aceptado, no el máximo
  folio. No reutilizar folios fallidos. El número se imprime en HTML y texto plano.
- `FARO_INFORMES=1` habilita la integración, solo después de la migración, comprobación
  de permisos de service_role, y del cierre de la medición de rendimiento.
  El workflow de entrega lo habilita al integrar este cambio, exclusivamente después de aplicar y verificar el SQL. Para revertir, desactivar FARO_INFORMES en ese paso; conservar ambas tablas y conciliar reservas previas.
- No existe transacción distribuida entre FARO y radar_faro. Desde que se intenta reservar
  el folio, nunca devolver automáticamente a pendiente las alertas del lote; si se
  pierde la respuesta o cae el proceso, quedan preparadas/inciertas para revisión.
  Antes de SMTP se comprueba la vigencia, se registra un intento incierto y se
  exige la transición de todas las alertas. Tras SMTP, primero se finaliza el registro
  comercial y luego se actualiza radar. Un resultado incierto jamás se reenvía
  automáticamente.
- Conciliación: consultar ambos sistemas por el mismo `mensaje_id` y contrastar
  evidencia de SMTP/INBOX. No contar un reintento como otro informe. Los fallos
  definitivos admiten el mismo folio con un nuevo intento explícito en SQL; NO se
  añade un reenvío automático ni se autoriza reconstruir lotes parcialmente.
  El correlativo comienza en 000001 para cada cliente al entrar en vigor; los correos
  históricos sin folio no se renumeran ni se importan desde un historial potencialmente
  incompleto. No se habilita el reenvío automático.
- La utilidad `conciliacion_informes.py --mensaje '<Message-ID>'` es de lectura por
  defecto; `--aplicar` permite propagar aceptado/fallido desde el registro comercial
  al radar solo si cantidad, huella, cliente, plan y Message-ID coinciden exactamente
  y toda alerta está incierta o en el estado terminal correspondiente. Usar en una
  ventana sin envío/reintento activo del mismo informe. Si no hay registro, el lote
  está incompleto, se perdió la confirmación, o está reservado/incierto, no modifica
  nada ni autoriza un reenvío. La investigación debe consultar evidencia SMTP/INBOX;
  no relajar reservas ni asignar un número nuevo automáticamente.

### Candidato: diseño del informe y valoración por informe

- El nuevo HTML conserva ambas imágenes CID, el folio, el Excel, la advertencia de región compradora/lugar de entrega y la protección de duplicados. El nombre de la región, moneda y fechas se presentan en formato chileno. El Excel conserva el código de región y agrega una columna de requisitos confirmados.
- Los avisos social/económico y medioambiental solo aparecen ante booleanos verdaderos de `payload.flags`. La migración propuesta `supabase/sql/faro_requisitos_social_ambiental_propuesto.sql` añade dos booleanos anulables al detalle en **radar_faro**, sin actualizar el histórico ni forzar consultas. Antes de aplicarla comparar el SQL con las definiciones vivas, verificar permisos de vista/RPC y probar en copia. Aplicar primero la migración, después el cambio del motor; no ejecutar el SQL en FARO.
- El semáforo por informe se habilitó el 30-12-2026 mediante `FARO_VALORACION_INFORMES=1` en el workflow, después de aplicar la migración en FARO, comprobar permisos, desplegar `registrar-valoracion-informe` y verificar la página publicada en Firebase con un token ficticio rechazado sin registrar votos. La entrega real con token queda pendiente de observar en el próximo informe elegible del piloto. Para desactivar los enlaces futuros, volver la variable a `0`; no eliminar tokens ya emitidos ni alterar los folios o las reservas.
- Cada token se genera aleatoriamente por informe, se guarda solo su SHA-256 en FARO y el enlace contiene el token original y la opción seleccionada en el fragmento URL. La visita no registra una valoración; el usuario confirma explícitamente. Si no se confirma la reserva del token, se omite el semáforo y la entrega comercial continúa sin afectar la numeración. No imprimir tokens en logs.
- Antes de activar los enlaces, verificar la prueba integral con informe ficticio aceptado, los tres valores, comentario opcional, rechazo de token inválido/expirado y que ninguna visita automática ni repetición duplique informes o valoraciones. Revisar Gmail en móvil y escritorio. Conservar la valoración por oportunidad del panel como funcionalidad distinta. No aplicar migraciones, activar envíos ni ampliar destinatarios como parte de este candidato.
