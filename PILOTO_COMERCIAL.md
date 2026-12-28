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

Las dos huellas SHA-256 autorizadas en entrega_piloto.py coinciden con las de faro-web. Se descartan alias y terceros. FARO_PILOT_EMAIL y SMTP_USER mantienen el buzón original de FARO. Las direcciones proceden de public.clientes del proyecto FARO y se validan por su huella antes de consultar el perfil completo por RUT. La protección del perfil ficticio original (empresa y cobertura) se vincula a su RUT. La activación, el consentimiento, la vigencia de cualquiera de los tres planes y la cobertura son individuales. La ausencia de una segunda alta no bloquea el primer perfil.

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

## Candidato local: encolado de coincidencias por lotes (28-12-2026)

La opción FARO_ENCOLAR_LOTE=1 habilita envíos de hasta 100 coincidencias
por llamada a faro_encolar_lote; una coincidencia aislada conserva la RPC
individual. Por defecto la opción está desactivada y no se requiere el
SQL nuevo. El contador llamadas_encolar separa las llamadas a Supabase
de las coincidencias y las nuevas reservas. Se vacían lotes antes de
consultar fichas sin caché y al terminar la evaluación; una respuesta
incierta no dispara un reintento individual en el mismo ciclo.

La propuesta SQL no crea tablas. Conserva las validaciones de versión,
convocatoria, detalle y cierre de faro_encolar y calcula la reapertura
vigente en la misma sentencia. Excluye alertas ya existentes por su
clave completa sin modificar estados, planes ni horarios y conserva
ON CONFLICT DO NOTHING como protección concurrente. Solo service_role
recibe EXECUTE. No se cambian los procesos de entrega ni de retención.

Validación Python: 128 pruebas aprobadas sin red. Simulación con 210
coincidencias: 210 llamadas individuales frente a 3 agrupadas; mismos
registros nuevos, duplicados y segundos llamados. Reutilizando el
benchmark de 5.000 candidatas, 100 perfiles variados y 12% de detalle
en caché: 4.022 coincidencias, 4.022 llamadas frente a 41. En la
repetición no se crearon nuevas alertas en ninguno de los motores.
La base fue simulada, por lo que la reducción de llamadas no demuestra
tiempo de CPU, latencia, rendimiento SQL ni ejecución real de la RPC.

Pendiente obligatorio antes de habilitar: ejecutar
supabase/sql/test_faro_encolar_lote.sql en un PostgreSQL local vacío
con psql, y contrastar en una copia de radar_faro con su vista,
restricciones y roles reales, incluidos cambios concurrentes de versión
y reapertura. En este entorno no hay servidor/cliente PostgreSQL; el
SQL y su prueba no se han ejecutado. No aplicar el SQL de prueba en
producción. Solo después de aprobación: migrar la función en radar_faro,
validar privilegios, habilitar la opción en pruebas y verificar antes
de un despliegue comercial. Deshabilitar FARO_ENCOLAR_LOTE restaura
las llamadas individuales sin modificar ninguna alerta.

## Candidato local: evaluación incremental (28-12-2026)

Activación opcional: FARO_ESTADO_INCREMENTAL=/ruta/privada/estado.json.gz
(en un directorio preexistente). Por defecto no se habilita ni se escribe
estado. No se crean tablas en Supabase. El estado comprimido conserva por
oportunidad una huella del registro completo y dos vectores de bytes
(prioridad y coincidencia, con valor desconocido), nunca el texto original
del perfil o ficha. Se comprueba la huella de las reglas de matching y
del módulo de estado, versión de Python/Unicode y el conjunto ORDENADO
de perfiles completos (incluido catálogo aplicado). Un cambio en cualquier
perfil, alta o regla invalida el conjunto entero por seguridad. Una
oportunidad nueva, modificada, reabierta o con detalle cambiado se evalúa
de nuevo; un detalle aún desconocido sigue entrando al circuito normal de
consulta y no se registra como un resultado negativo definitivo.

Se conserva la evaluación de turno, vencimiento y cierre en cada ciclo,
la priorización/rotación de solicitudes, la cola de entrega independiente
y el encolado idempotente de coincidencias, aun si ya se conocía el match.
Los resultados de una ficha recién descargada no se reutilizan hasta
confirmar la ficha correspondiente en la vista. El checkpoint sólo se
guarda al terminar sin errores; no se avanza por excepción de encolado.
El archivo se reemplaza de forma atómica con permisos privados, se poda a
las candidatas vigentes del ciclo completo y se limita a 10.000 fichas,
200 perfiles y 16 MiB sin comprimir. Exceder límites, una huella distinta,
un estado ilegible o corrupto, o una ruta no privada conduce a una
evaluación segura sin reutilización (se advierte sin exponer rutas).
El control de integridad protege ante corrupción accidental, no ante
alteraciones deliberadas de un archivo accesible a terceros.

No conservar el checkpoint en Git, artefactos públicos, ni cachés
compartidas. La ruta debe persistir de manera privada entre ejecuciones.
Si desaparece, se hace una evaluación completa. Sigue pendiente decidir
el almacenamiento duradero al migrar de runner; no se ha configurado
ninguno en producción. El mecanismo no guarda ni sustituye alertas
ni resultados de SMTP y no requiere habilitar el RPC por lotes.

Runtime simulado: reusar el benchmark y datos sintéticos de 27-12-2026,
procesos independientes para cada ciclo, sin red, sin escritura en BD,
5.000 fichas iniciales y luego 30 nuevas + 20 modificadas. Una ejecución
por variante. CPU incluye lectura y escritura de checkpoint cuando
corresponde. Los contadores comerciales coincidieron con el barrido
completo. Las consultas a faro_candidatos no disminuyen en este diseño:
se sigue capturando toda la vista para detectar cualquier cambio.

| Perfiles / detalle en caché | CPU completo (s) | CPU primer ciclo (s) | CPU estable (s) | CPU completo tras cambios (s) | CPU incremental tras cambios (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 3 variados / 12% | 0,098 | 0,132 | 0,055 | 0,098 | 0,064 |
| 100 variados / 12% | 3,233 | 3,342 | 0,763 | 3,276 | 0,827 |
| 100 variados / 100% | 11,417 | 11,658 | 0,869 | 11,601 | 0,948 |

Ciclo estable de 100/12%: 500.000 prioridades y 49.696 evaluaciones
reutilizadas, mismo total de 4.022 coincidencias; checkpoint 286.708
bytes y RSS pico 67,10 MiB (completo 57,13 MiB). Con 50 fichas nuevas
o cambiadas se calcularon sólo 5.000 prioridades y 535 evaluaciones,
con el mismo total de 4.046 coincidencias. Con detalle completo el
checkpoint estable ocupa 302.422 bytes y el ciclo estable reutiliza
411.256 evaluaciones; RSS 68,80 MiB frente a 58,88 MiB. El primer ciclo
es algo más costoso por construir el checkpoint. Estas mediciones no
equivalen a tiempos de red, facturación ni consumo real en Render.

137 pruebas Python aprobadas con conexiones de red bloqueadas, incluidas
las nueve pruebas nuevas de equivalencia, reapertura, cambios, horarios,
detalles pendientes, corrupción, permisos, poda y fallo de escritura.
El SQL de la optimización previa permanece pendiente de integración.
No se modificó main ni ninguna base ni automatización activa.

En una comparación adicional con encolado simulado de 100 perfiles
y 5.000 candidatas (12% de detalle), los dos motores produjeron las
4.022 claves de alerta en el mismo orden en el ciclo inicial y estable.
Tras reabrir una ficha conservando su versión de origen, ambos
produjeron exactamente 7 reservas nuevas y el conjunto de alertas
idéntico. El RPC por lotes se simuló; no ejecutó su SQL.
