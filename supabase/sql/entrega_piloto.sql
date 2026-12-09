alter table public.faro_alertas
  add column estado_entrega text not null default 'pendiente'
    check (estado_entrega in ('pendiente','preparada','aceptada','fallida','incierta')),
  add column mensaje_id text,
  add column resultado_at timestamptz;
grant update (estado_entrega,mensaje_id,resultado_at) on public.faro_alertas to service_role;
-- Bestia 2. Sólo datos vigentes de la fuente clasificada.
create or replace view public.faro_candidatos with (security_invoker=true) as
select c.id,c.codigo,c.titulo,c.fecha_cierre,c.region_codigo,c.elegible_alerta,
 c.fecha_ultimo_cambio, md5(o.datos_originales::text) as version,
 o.datos_originales#>>'{convocatoria,estado_convocatoria}' as convocatoria,
 d.productos_solicitados,d.descripcion,c.monto,c.moneda,o.organismo,o.fecha_publicacion
from public.oportunidades_clasificadas c join public.oportunidades o using(id)
left join public.oportunidades_detalle d on d.oportunidad_id=c.id
 and d.huella_fuente=md5(o.datos_originales::text) and d.fecha_cambio_fuente=c.fecha_ultimo_cambio
where c.elegible_alerta;

