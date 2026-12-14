# Retención y almacenamiento del radar

## Operación vigente desde el 12 de diciembre de 2026

En `radar_faro`, `oportunidades.datos_originales` conserva el JSON completo vigente. Cada evento `historial_v1` registra el SHA-256 canónico de la versión íntegra, estados, marcas temporales, convocatoria, plazos y montos. Los eventos compactos permiten verificar versiones conocidas. Para recuperar un JSON anterior al corte se necesita el respaldo privado. Los nuevos eventos no contienen el documento íntegro anterior.

El respaldo de la migración está en el bucket privado `faro-respaldo-historial`, carpeta `antes-compactacion-20261211`. Los 163 bloques JSONL comprimidos se releyeron y comprobaron contra el original. `manifiesto.json` identifica las partes, los recuentos y sus SHA-256. El exportador temporal se retiró. La migración puntual ya se ejecutó. Los scripts de corte contienen comprobaciones específicas de esa instantánea y no son tareas periódicas.

La base pasó de 466.447.507 a 290.049.171 bytes al reconstruir 162.276 eventos. El corte conservó secuencia, claves e identidad de tabla. El monitor comprueba el margen antes de consultar. Tres disparadores bloquean escrituras de ingesta, eventos y cola desde 425.000.000 bytes. Si se detiene por almacenamiento, comprobar tamaño y cursor antes de intervenir. Evitar reescrituras sin margen. Un DELETE permite reutilizar páginas y no garantiza una reducción física.

### Retención vigente

Cada diez minutos, `faro_interno.retencion()` retira como máximo 100 fichas conforme a la política de descarte mínimo. Pausa si hay cola o el cursor de actualidad tiene más de 90 minutos. `faro_interno.consumir_cola()` procesa hasta diez recuperaciones cada cinco minutos. El único caso legado de Neon cuenta con copia local validada contra su manifiesto. El consumo ordinario funciona sin acceso a Neon.

El plazo de 14 días se cuenta desde el último cambio o detección real, incluidos los eventos. Se admiten canceladas, desiertas de segundo llamado definitivamente cerrado y seleccionadas tras el cierre sin exigir OC. Se conservan publicadas, cerradas pendientes, inciertas, primeras desiertas y fichas con alertas, reservas o detalles. La RPC vuelve a comprobar dependencias, cierre, huella y estado bajo cerrojo. Cada descarte deja un control mínimo para recuperar el ID si reaparece la compra. No implica archivo íntegro en Neon.

Para operar, consultar `faro_interno.ultima_retencion`, `cron.job_run_details`, `public.sincronizaciones` y `pg_database_size(current_database())` con un rol de administración. Los valores de `bytes_logicos` estiman filas retiradas.

## Escrituras e historial

Bestia 1 selecciona la versión más reciente de cada código dentro de la ventana y verifica las altas según la cobertura vigente. Los empates comerciales incompatibles bloquean la publicación. El cursor reciente informa escrituras confirmadas. Una consulta parcial o una escritura fallida impiden avanzar el cursor.

La RPC interna conserva la firma `(jsonb,text) → bigint`. Serializa las llamadas para el mismo código, compara la fecha de origen y el JSONB completo y conserva la primera huella compatible enviada por el cliente. Una colisión en la huella histórica se resuelve con SHA-256 sobre la fecha binaria y el JSONB. Un reintento idéntico evita tanto el UPDATE de la ficha como el INSERT de historial. Una corrección de los campos normalizados puede actualizar la ficha conservando el evento original. Dos versiones de contenido diferente a la misma hora siguen siendo distintas. Si reaparece una variante conocida con esa misma hora, la ficha conserva la última variante observada por primera vez. Un contenido que vuelve en una hora posterior constituye un evento nuevo.

El estado anterior corresponde al evento precedente en el orden `(fecha_cambio_fuente,id)`. La primera observación carece de estado anterior conocido. Un evento tardío conserva su lugar y corrige el enlace de su sucesor inmediato. No se infiere cronología adicional entre empates ni se reescribe en bloque el historial legado. Para reconstruir retrospectivamente el estado observado se puede usar `lag(estado_nuevo) over (partition by oportunidad_id order by fecha_cambio_fuente,id)`; este orden también resuelve empates por observación.

Bestia 2 conserva las versiones de caché, el límite de detalle y la clave única por cliente, oportunidad, llamado y reapertura. La OC del detalle v2 se lee de `orden_compra.id_orden_compra`. El lector admite el formato plano antiguo para compatibilidad; la vista comercial exige el dato anidado para marcar `oc_informada`. La presencia del ID acredita una OC informada; la política de descarte mínimo vigente figura arriba.

## Simulación

```sql
select estado_codigo, decision,
       case when ultimo_relevante > now()-interval '14 days' then '<14'
            when ultimo_relevante > now()-interval '16 days' then '14–<16'
            when ultimo_relevante > now()-interval '21 days' then '16–<21'
            else '21+' end as dias,
       count(*) as oportunidades, sum(cambios) as eventos,
       sum(bytes_filas) as bytes_de_filas
from public.faro_revision_retencion
group by 1,2,3 order by 1,2,3;
```

La vista y el retiro usan el último cambio y la detección real, sin fecha fija de inicio del piloto. Los cierres y cambios de v2 se interpretan en hora de Chile. La fecha del piloto solo aparece en la comprobación previa de la migración. Una fecha ausente o ilegible excluye el registro. Se protegen todas las publicadas, las cerradas pendientes, los estados inciertos, los primeros llamados desiertos con opción de reapertura y las compras con alertas, reservas o detalle comercial. La ventana de 14 días se cuenta desde la marca más reciente entre la fuente y la detección de versiones reales. Una relectura técnica no inicia otro plazo. Se contrastan la convocatoria, los plazos del segundo llamado, el último evento y la ficha vigente. El tamaño estimado suma filas de la oportunidad e historial. Los índices, el espacio libre por página y el espacio físico efectivamente devuelto requieren una medición distinta.

## Cobertura histórica aceptada

El 10 de diciembre de 2026 Mónica aceptó como incompleta la cobertura del 30 de noviembre entre las 09:38:01 y las 12:08:00 de Chile (12:38:01 a 15:08:00 UTC). El intervalo queda registrado sin recuperación retrospectiva. Para cada código siguen siendo obligatorios la verificación reciente en origen, la revisión de dependencias y la comprobación de identidad, versión, respaldo y restauración. La excepción se limita a ese intervalo.

Para el piloto `2724-1074-COT26`, Mónica autorizó el 10 de diciembre aceptar también las brechas adicionales documentadas, exclusivamente para ese código y con verificación oficial individual y todas las demás protecciones. El 9 de diciembre la última ventana completa llegó a las 09:38:05 y la siguiente empezó a las 12:08:02 (Chile). Los 15 intentos intermedios no confirmaron una ventana completa. Ejecuciones que delimitan el intervalo: [anterior](https://github.com/mgarcia1306/fap/actions/runs/48303584370) y [siguiente](https://github.com/mgarcia1306/fap/actions/runs/48351472277). El monitor de actualidad fue deshabilitado manualmente el 10 de diciembre. La excepción no autoriza aplicar este criterio a otros códigos.

## Procedimiento histórico del piloto Neon, sustituido por la política vigente

1. Obtener los códigos con `decision='verificar_en_origen'`. Verificar en la ficha y el historial oficiales estado, último acto, llamados y plazos. Un seleccionado exige una OC identificada y una resolución efectiva. Una desierta de segundo llamado exige cierre definitivo. Una discrepancia, un proceso asociado pendiente o una ventana de cobertura incierta impide borrar. Si se usa la API autenticada, compartir el presupuesto del piloto de cinco consultas de detalle por 15 minutos con Bestia 2.
2. Construir fuera de la base un respaldo recuperable que incluya las filas completas, historial, dependencias y un manifiesto de IDs y SHA-256. Restaurar en una base aislada y comparar cada huella, los recuentos y las claves. Conservar los indicadores por fuente, código y llamado, incluyendo organismo, región, monto, moneda, cierre, estado, ofertas y OC. Registrar las verificaciones y el lote autorizado.
3. Antes de escribir, releer la fuente oficial, las claves foráneas y los lectores. En una transacción corta tomar el mismo cerrojo de código de la RPC y el bloqueo de fila, repetir la simulación y cotejar el manifiesto, la identidad y las dependencias. Cualquier variación excluye ese código. Mantener los registros de alertas y sus identidades para ambos llamados. Un reintento del lote debe reconocer los códigos ya procesados y conservar sus indicadores.
4. Tras aprobación y validación del primer lote, se puede habilitar una tarea independiente de la vigilancia diaria. Separar preparación, verificación de origen, archivado comprobado y ejecución por lote con lista exacta. Registrar filas y bytes antes y después, detener el lote ante errores, una reapertura, demora de ingesta o falta de respaldo verificable. La automatización de borrado requiere aprobación propia para pasar de simulación a ejecución periódica.
5. Monitorear `pg_database_size(current_database())`, `pg_total_relation_size` de ambas tablas, `pg_stat_user_tables` y el cursor de actualidad. Autovacuum permite reutilizar páginas. Antes de una reescritura física se necesita capacidad temporal real, estimación de tabla/TOAST/índices, bloqueos y ventana de mantenimiento. El margen de cuota de la base no mide el disco temporal del servicio.
