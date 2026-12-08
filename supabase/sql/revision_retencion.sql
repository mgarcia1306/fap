-- Simulación. «verificar_en_origen» solo habilita una consulta de la ficha oficial.
create or replace view public.faro_revision_retencion with (security_invoker = true) as
with historia as (
  select h.oportunidad_id, count(*) as cambios, sum(pg_column_size(h)) as bytes_historial,
         max(h.fecha_cambio_fuente) as ultimo_en_fuente, max(h.detectado_at) as ultima_deteccion,
         bool_or(h.fecha_cambio_fuente is null or h.estado_nuevo is null) as incompleta,
         bool_or(h.datos_cambio #>> '{convocatoria,estado_convocatoria}' = '2') as hubo_segundo
  from public.cambios_oportunidad h group by h.oportunidad_id
), fichas as (
  select o.id,o.codigo,o.estado_codigo,o.fecha_cierre,o.fecha_ultimo_cambio,
         o.datos_originales,o.datos_originales #>> '{convocatoria,estado_convocatoria}' as llamado,
         o.datos_originales #>> '{orden_compra,id_orden_compra}' as id_oc,
         o.datos_originales #>> '{fechas,fecha_publicacion}' as publicada_api,
         o.datos_originales #>> '{fechas,fecha_cierre_segundo_llamado}' as cierre_segundo_api,
         h.cambios,h.hubo_segundo,h.incompleta,
         greatest(o.fecha_ultimo_cambio,h.ultimo_en_fuente,h.ultima_deteccion,o.detectada_at) as ultimo_relevante,
         (pg_column_size(o)::bigint + coalesce(h.bytes_historial,0)) as bytes_filas,
         exists(select from public.faro_alertas a where a.oportunidad_id=o.id) as con_alerta,
         exists(select from public.faro_intentos_detalle i where i.oportunidad_id=o.id) as con_reserva,
         exists(select from public.oportunidades_detalle d where d.oportunidad_id=o.id) as con_detalle
  from public.oportunidades o left join historia h on h.oportunidad_id=o.id
  where o.fuente='compra_agil_v2'
)
select id,codigo,estado_codigo,llamado,id_oc,fecha_cierre,ultimo_relevante,cambios,
       bytes_filas,con_alerta,con_reserva,con_detalle,hubo_segundo,
       case
         -- El piloto interpreta esta fecha como hora de pared de Chile, incluso si trae Z.
         when publicada_api is null or not pg_input_is_valid(publicada_api,'timestamp')
           then 'publicacion_incierta'
         when publicada_api::timestamp < timestamp '2026-11-20 18:51' then 'anterior_al_piloto'
         when estado_codigo='publicada' then 'publicada'
         when estado_codigo='cerrada' then 'pendiente_resolucion'
         when estado_codigo is null or estado_codigo not in ('proveedor_seleccionado','desierta','cancelada')
           then 'estado_incierto'
         when con_alerta or con_reserva or con_detalle then 'dependencia_comercial'
         when cambios is null or incompleta or fecha_ultimo_cambio is null
           or (datos_originales #>> '{estado,codigo}') is distinct from estado_codigo
           or llamado is null or llamado not in ('1','2') or (hubo_segundo and llamado='1')
           then 'historia_incierta'
         when ultimo_relevante > now()-interval '14 days' then 'en_retencion'
         when estado_codigo='proveedor_seleccionado' and (id_oc is null or id_oc !~ '^[1-9][0-9]*$')
           then 'seleccion_sin_oc_verificada'
         when estado_codigo='desierta' and llamado='1' then 'posible_segundo_llamado'
         when fecha_cierre is null or fecha_cierre >= now() then 'cierre_incierto'
         when cierre_segundo_api is not null and not pg_input_is_valid(cierre_segundo_api,'timestamp')
           then 'cierre_incierto'
         when (cierre_segundo_api::timestamp at time zone 'America/Santiago') >= now() then 'posible_segundo_llamado'
         when (select h.datos_cambio = f.datos_originales and h.estado_nuevo = f.estado_codigo
                      and h.fecha_cambio_fuente = f.fecha_ultimo_cambio
               from public.cambios_oportunidad h where h.oportunidad_id=f.id
               order by h.fecha_cambio_fuente desc, h.id desc limit 1) is not true then 'historia_incierta'
         else 'verificar_en_origen'
       end as decision
from fichas f;

revoke all on public.faro_revision_retencion from public, anon, authenticated, service_role;
grant select on public.faro_revision_retencion to service_role;
