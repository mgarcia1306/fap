begin;
do $test$
declare i int; ids bigint[]:='{}'; v text; ok boolean;
begin
 for i in 1..6 loop
 insert into public.oportunidades(id,fuente,codigo,titulo,region_codigo,estado_codigo,fecha_cierre,fecha_ultimo_cambio,datos_originales)
 overriding system value values(-901000-i,'compra_agil_v2','FARO-TEST-'||i,'Materiales Los Ríos',14,'publicada',now()+interval '2 days',now(),'{"convocatoria":{"estado_convocatoria":1}}');
 select version into strict v from public.faro_candidatos where id=-901000-i;
 ok:=public.faro_reservar(-901000-i,v);
 if ok is distinct from (i<=5) then raise exception 'presupuesto %',i; end if;
 end loop;
 if public.faro_reservar(-901001,v) then raise exception 'repetida'; end if;
 if not public.faro_guardar_detalle(-901001,v,now(),'{"productos_solicitados":[{"codigo_producto":"30111601"}],"documentos":[]}') then raise exception 'cache escritura'; end if;
 if not public.faro_encolar('FICTICIA',-901001,1::smallint,v,'premium',now()) or public.faro_encolar('FICTICIA',-901001,1::smallint,v,'premium',now()) then raise exception 'dedup'; end if;
 update public.oportunidades set datos_originales='{"convocatoria":{"estado_convocatoria":2}}' where id=-901001;
 if exists(select from public.faro_candidatos where id=-901001 and productos_solicitados is not null) then raise exception 'cache'; end if;
 select version into strict v from public.faro_candidatos where id=-901001;
 update public.oportunidades_detalle set huella_fuente=v where oportunidad_id=-901001;
 if not public.faro_encolar('FICTICIA',-901001,2::smallint,v,'premium',now()) then raise exception 'segundo'; end if;
end $test$;
rollback;
