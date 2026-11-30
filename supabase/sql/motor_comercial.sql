-- Bestia 2. Sólo datos vigentes de la fuente clasificada.
create view public.faro_candidatos with (security_invoker=true) as
select c.id,c.codigo,c.titulo,c.fecha_cierre,c.region_codigo,c.elegible_alerta,
 c.fecha_ultimo_cambio, md5(o.datos_originales::text) as version,
 o.datos_originales#>>'{convocatoria,estado_convocatoria}' as convocatoria,
 d.productos_solicitados,d.descripcion
from public.oportunidades_clasificadas c join public.oportunidades o using(id)
left join public.oportunidades_detalle d on d.oportunidad_id=c.id
 and d.huella_fuente=md5(o.datos_originales::text) and d.fecha_cambio_fuente=c.fecha_ultimo_cambio
where c.elegible_alerta;

create table public.faro_intentos_detalle (
 oportunidad_id bigint primary key references public.oportunidades(id), reservado_at timestamptz not null
);
create index faro_intentos_tiempo on public.faro_intentos_detalle(reservado_at);
create table public.faro_alertas (
 cliente_id text not null, oportunidad_id bigint not null references public.oportunidades(id),
 convocatoria smallint not null check(convocatoria in (1,2)), plan text not null,
 disponible_at timestamptz not null, creada_at timestamptz not null default now(),
 primary key(cliente_id,oportunidad_id,convocatoria)
);
alter table public.faro_alertas enable row level security;
alter table public.faro_intentos_detalle enable row level security;
create function public.faro_reservar(p_id bigint,p_version text) returns boolean
language plpgsql security invoker set search_path='' as $$
declare instante timestamptz;
begin
 perform pg_advisory_xact_lock(630111,2);
 instante := clock_timestamp();
 if (select count(*) from public.faro_intentos_detalle where reservado_at > instante-interval '15 minutes') >= 5
 or exists(select from public.faro_intentos_detalle where oportunidad_id=p_id and reservado_at > instante-interval '15 minutes')
 or not exists(select from public.faro_candidatos where id=p_id and version=p_version and productos_solicitados is null)
 then return false; end if;
 insert into public.faro_intentos_detalle values(p_id,instante)
 on conflict(oportunidad_id) do update set reservado_at=excluded.reservado_at;
 return true;
end $$;
create function public.faro_encolar(p_cliente text,p_id bigint,p_llamado smallint,p_version text,p_plan text,p_fecha timestamptz)
returns boolean language plpgsql security invoker set search_path='' as $$
begin
 insert into public.faro_alertas(cliente_id,oportunidad_id,convocatoria,plan,disponible_at)
 select p_cliente,id,p_llamado,p_plan,p_fecha from public.faro_candidatos
 where id=p_id and version=p_version and convocatoria=p_llamado::text and productos_solicitados is not null
 and fecha_cierre>p_fecha on conflict do nothing;
 return found;
end $$;
revoke all on public.faro_candidatos,public.faro_intentos_detalle,public.faro_alertas from public,anon,authenticated;
grant select on public.faro_candidatos to service_role;
grant select,insert,update on public.faro_intentos_detalle to service_role;
grant select,insert on public.faro_alertas to service_role;
revoke all on function public.faro_reservar(bigint,text),public.faro_encolar(text,bigint,smallint,text,text,timestamptz) from public,anon,authenticated;
grant execute on function public.faro_reservar(bigint,text),public.faro_encolar(text,bigint,smallint,text,text,timestamptz) to service_role;
