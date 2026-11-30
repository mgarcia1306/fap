create function public.faro_guardar_detalle(p_id bigint,p_version text,p_cambio timestamptz,p_detalle jsonb)
returns boolean language plpgsql security invoker set search_path='' as $$
begin
 perform 1 from public.oportunidades where id=p_id and fecha_ultimo_cambio=p_cambio
 and md5(datos_originales::text)=p_version for share;
 if not found or not exists(select from public.faro_candidatos where id=p_id) then return false; end if;
 insert into public.oportunidades_detalle(oportunidad_id,descripcion,productos_solicitados,
 direccion_entrega,plazo_entrega_dias,id_orden_compra,documentos,fecha_consulta,fecha_cambio_fuente,huella_fuente)
 select p_id,x.descripcion,x.productos_solicitados,x.direccion_entrega,x.plazo_entrega_dias,
 x.id_orden_compra,x.documentos,now(),p_cambio,p_version
 from jsonb_to_record(p_detalle) as x(descripcion text,productos_solicitados jsonb,direccion_entrega text,
 plazo_entrega_dias integer,id_orden_compra bigint,documentos jsonb)
 on conflict(oportunidad_id) do update set (descripcion,productos_solicitados,direccion_entrega,
 plazo_entrega_dias,id_orden_compra,documentos,fecha_consulta,fecha_cambio_fuente,huella_fuente)=
 (excluded.descripcion,excluded.productos_solicitados,excluded.direccion_entrega,excluded.plazo_entrega_dias,
 excluded.id_orden_compra,excluded.documentos,excluded.fecha_consulta,excluded.fecha_cambio_fuente,excluded.huella_fuente);
 return true;
end $$;
create view public.faro_cupos_detalle with (security_invoker=true) as
select greatest(0,5-count(*)) as libres from public.faro_intentos_detalle where reservado_at>now()-interval '15 minutes';
revoke all on public.faro_cupos_detalle from public,anon,authenticated;
grant select on public.faro_cupos_detalle to service_role;
revoke all on function public.faro_guardar_detalle(bigint,text,timestamptz,jsonb) from public,anon,authenticated;
grant execute on function public.faro_guardar_detalle(bigint,text,timestamptz,jsonb) to service_role;
