-- Ensayo transaccional. Todas las filas y las alertas de la prueba se revierten.
begin;
do $test$
declare
  codigo text := 'FARO-ENSAYO-' || txid_current()::text;
  uno jsonb;
  dos jsonb;
  tarde jsonb;
  finalizada jsonb;
  id_ficha bigint;
  version_actual text;
  fila tid;
  actualizado timestamptz;
  historial text[];
  marca timestamptz := now()-interval '1 hour';
  hora1 timestamptz := now()-interval '3 hours';
  hora2 timestamptz := now()-interval '2 hours';
begin
  uno := jsonb_build_object('codigo',codigo,'fuente','compra_agil_v2','titulo','Ensayo',
    'estado_codigo','publicada','estado_nombre','Publicada','fecha_ultimo_cambio',hora1,
    'fecha_publicacion',now()-interval '1 day','fecha_cierre',now()+interval '2 days',
    'datos_originales',jsonb_build_object('codigo',codigo,'estado',jsonb_build_object('codigo','publicada'),
      'fechas',jsonb_build_object('fecha_publicacion','2026-12-01 12:00'),
      'convocatoria',jsonb_build_object('estado_convocatoria',1)));
  id_ficha := public.faro_guardar_oportunidad(uno,'huella-legada');
  select ctid,actualizada_at into strict fila,actualizado from public.oportunidades where id=id_ficha;
  if public.faro_guardar_oportunidad(uno,'otra-huella') <> id_ficha or not exists (
    select from public.oportunidades where id=id_ficha and ctid=fila and actualizada_at=actualizado
  ) or (select count(*) from public.cambios_oportunidad where oportunidad_id=id_ficha) <> 1 then
    raise exception 'El reintento escribió una versión física o historial';
  end if;

  select version into strict version_actual from public.faro_candidatos where id=id_ficha;
  if not public.faro_guardar_detalle(id_ficha,version_actual,hora1,'{"productos_solicitados":[],"documentos":[]}') or
     not public.faro_encolar('ENSAYO',id_ficha,1::smallint,version_actual,'premium',now()) or
     public.faro_encolar('ENSAYO',id_ficha,1::smallint,version_actual,'premium',now()) then
    raise exception 'Error al encolar/deduplicar primer llamado';
  end if;

  dos := jsonb_set(uno,'{datos_originales,convocatoria,estado_convocatoria}','2');
  perform public.faro_guardar_oportunidad(dos,'huella-legada');
  perform public.faro_guardar_oportunidad(uno,'huella-legada');
  if not exists (select from public.faro_candidatos where id=id_ficha and convocatoria='2'
                 and productos_solicitados is null) then raise exception 'Reversión de variante o caché obsoleta'; end if;
  select version into strict version_actual from public.faro_candidatos where id=id_ficha;
  if not public.faro_guardar_detalle(id_ficha,version_actual,hora1,'{"productos_solicitados":[],"documentos":[]}') or
     not public.faro_encolar('ENSAYO',id_ficha,2::smallint,version_actual,'premium',now()) or
     public.faro_encolar('ENSAYO',id_ficha,2::smallint,version_actual,'premium',now()) then
    raise exception 'Error al encolar/deduplicar segundo llamado';
  end if;

  finalizada := dos || jsonb_build_object('fecha_ultimo_cambio',marca,'estado_codigo','proveedor_seleccionado',
    'datos_originales',dos->'datos_originales' || '{"estado":{"codigo":"proveedor_seleccionado"},"orden_compra":{"id_orden_compra":123}}'::jsonb);
  perform public.faro_guardar_oportunidad(finalizada,'huella-legada');
  tarde := dos || jsonb_build_object('fecha_ultimo_cambio',hora2,'estado_codigo','cerrada',
    'datos_originales',dos->'datos_originales' || '{"estado":{"codigo":"cerrada"}}'::jsonb);
  perform public.faro_guardar_oportunidad(tarde,'huella-legada');
  perform public.faro_guardar_oportunidad(tarde,'nuevo-normalizador');
  if not exists (select from public.oportunidades_clasificadas where id=id_ficha
      and estado_codigo='proveedor_seleccionado' and ciclo_vida='oc_informada' and not elegible_alerta) then
    raise exception 'Evento tardío sobrescribió la ficha u OC anidada ignorada';
  end if;
  select array_agg(coalesce(estado_anterior,'NULL')||'/'||estado_nuevo order by fecha_cambio_fuente,id)
  into historial from public.cambios_oportunidad where oportunidad_id=id_ficha;
  if historial is distinct from array['NULL/publicada','publicada/publicada','publicada/cerrada',
                                        'cerrada/proveedor_seleccionado'] then
    raise exception 'Transiciones incorrectas %',historial;
  end if;
  if (select count(*) from public.faro_alertas where oportunidad_id=id_ficha) <> 2 then
    raise exception 'Cantidad incorrecta de alertas';
  end if;
end $test$;
-- Criterios de la simulación. Las fechas se fijan sobre estas fichas ficticias.
do $policy$
declare
  escenario record;
  id_ficha bigint;
  decision_real text;
  fecha_evento timestamptz := now() - interval '20 days';
  datos jsonb;
  registro jsonb;
begin
  for escenario in select * from (values
    ('previa','cancelada',1,'2026-11-20 18:50','anterior_al_piloto'),
    ('vigente','publicada',1,'2026-11-20 18:51','publicada'),
    ('espera','cerrada',1,'2026-11-20 18:51','pendiente_resolucion'),
    ('plana','proveedor_seleccionado',1,'2026-11-20 18:51','seleccion_sin_oc_verificada'),
    ('anidada','proveedor_seleccionado',1,'2026-11-20 18:51','verificar_en_origen'),
    ('primer','desierta',1,'2026-11-20 18:51','posible_segundo_llamado'),
    ('segundo','desierta',2,'2026-11-20 18:51','verificar_en_origen'),
    ('cancel','cancelada',1,'2026-11-20 18:51','verificar_en_origen'),
    ('reciente','cancelada',1,'2026-11-20 18:51','en_retencion'),
    ('alerta','cancelada',1,'2026-11-20 18:51','dependencia_comercial'),
    ('incierto','pendiente',1,'2026-11-20 18:51','estado_incierto'),
    ('futuro','cancelada',1,'2026-11-20 18:51','posible_segundo_llamado'),
    ('malformada','cancelada',1,'sin fecha','publicacion_incierta')
  ) as s(caso,estado,llamado,publicacion,esperada) loop
    datos := jsonb_build_object('estado',jsonb_build_object('codigo',escenario.estado),
      'fechas',jsonb_build_object('fecha_publicacion',escenario.publicacion),
      'convocatoria',jsonb_build_object('estado_convocatoria',escenario.llamado));
    if escenario.caso='anidada' then datos := datos || '{"orden_compra":{"id_orden_compra":123}}'; end if;
    if escenario.caso='plana' then datos := datos || '{"id_orden_compra":123}'; end if;
    if escenario.caso='futuro' then
      datos := jsonb_set(datos,'{fechas,fecha_cierre_segundo_llamado}',to_jsonb(now()+interval '5 days'));
    end if;
    registro := jsonb_build_object('codigo','FARO-RET-'||txid_current()||'-'||escenario.caso,
      'fuente','compra_agil_v2','estado_codigo',escenario.estado,'fecha_cierre',fecha_evento,
      'fecha_ultimo_cambio',fecha_evento,'datos_originales',datos);
    id_ficha := public.faro_guardar_oportunidad(registro,'prueba');
    update public.oportunidades set detectada_at=fecha_evento where id=id_ficha;
    if escenario.caso<>'reciente' then
      update public.cambios_oportunidad set detectado_at=fecha_evento where oportunidad_id=id_ficha;
    end if;
    if escenario.caso='alerta' then
      insert into public.faro_alertas(cliente_id,oportunidad_id,convocatoria,plan,disponible_at)
      values('ENSAYO',id_ficha,1,'premium',fecha_evento);
    end if;
    select decision into strict decision_real from public.faro_revision_retencion where id=id_ficha;
    if decision_real is distinct from escenario.esperada then
      raise exception 'Caso %: esperado %, obtenido %',escenario.caso,escenario.esperada,decision_real;
    end if;
  end loop;
end $policy$;
rollback;
