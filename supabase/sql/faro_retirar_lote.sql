DO $$ BEGIN
 IF EXISTS (SELECT FROM public.oportunidades WHERE fecha_publicacion < '2026-11-20 18:51+00'
   AND (estado_codigo IN ('cancelada','proveedor_seleccionado') OR
    (estado_codigo='desierta' AND datos_originales#>>'{convocatoria,estado_convocatoria}'='2'))
   AND greatest(fecha_ultimo_cambio,detectada_at)<now()-interval '14 days') THEN
     RAISE EXCEPTION 'El cambio ampliaría el lote actual de retiro'; END IF;
 END $$;
CREATE OR REPLACE FUNCTION public.faro_retirar_lote(p_limite integer DEFAULT 100, p_aplicar boolean DEFAULT false)
 RETURNS TABLE(fichas bigint, eventos bigint, bytes_logicos bigint)
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
DECLARE o public.oportunidades%rowtype; k record; n bigint; b bigint; f bigint;
BEGIN
IF NOT pg_try_advisory_xact_lock(630111,14) THEN RAISE EXCEPTION 'Retención en curso'; END IF;
IF p_limite IS NULL OR p_limite NOT BETWEEN 1 AND 500 THEN RAISE EXCEPTION 'Limite invalido'; END IF;
IF NOT EXISTS(SELECT FROM pg_trigger WHERE tgrelid='public.oportunidades'::regclass AND tgname='faro_impedir_alta_archivada' AND tgenabled IN ('O','A')) THEN RAISE EXCEPTION 'Proteccion ausente'; END IF;
IF (SELECT array_agg(conrelid::regclass ORDER BY conrelid::regclass::text COLLATE "C") FROM pg_constraint WHERE contype='f' AND confrelid='public.oportunidades'::regclass) IS DISTINCT FROM ARRAY['public.cambios_oportunidad'::regclass,'public.faro_alertas'::regclass,'public.faro_intentos_detalle'::regclass,'public.oportunidades_detalle'::regclass] THEN RAISE EXCEPTION 'FK modificadas'; END IF;
fichas:=0; eventos:=0; bytes_logicos:=0;
FOR k IN SELECT x.id,x.codigo FROM public.oportunidades x WHERE x.fuente='compra_agil_v2' AND x.estado_codigo IN ('cancelada','desierta','proveedor_seleccionado') AND greatest(x.fecha_ultimo_cambio,x.detectada_at)<now()-interval '14 days' AND NOT EXISTS (SELECT FROM public.cambios_oportunidad h WHERE h.oportunidad_id=x.id
       AND greatest((h.fecha_cambio_fuente AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago',h.detectado_at)>=now()-interval '14 days')
  AND NOT EXISTS (SELECT FROM public.faro_alertas a WHERE a.oportunidad_id=x.id)
  AND NOT EXISTS (SELECT FROM public.faro_intentos_detalle a WHERE a.oportunidad_id=x.id)
  AND NOT EXISTS (SELECT FROM public.oportunidades_detalle d WHERE d.oportunidad_id=x.id)
  AND (x.estado_codigo<>'desierta' OR x.datos_originales#>>'{convocatoria,estado_convocatoria}'='2')
  ORDER BY x.id LOOP
EXIT WHEN fichas>=p_limite;
PERFORM pg_advisory_xact_lock(hashtextextended('faro:compra_agil_v2:'||k.codigo,0));
SELECT * INTO o FROM public.oportunidades x WHERE x.id=k.id AND x.codigo=k.codigo AND x.fuente='compra_agil_v2' FOR UPDATE;
IF NOT FOUND THEN CONTINUE; END IF;
IF (o.datos_originales#>>'{convocatoria,estado_convocatoria}' IN ('1','2')) IS NOT TRUE
   OR NOT coalesce(pg_input_is_valid(o.datos_originales#>>'{fechas,fecha_publicacion}','timestamp'),false)
   THEN CONTINUE; END IF;
IF (o.datos_originales#>>'{convocatoria,estado_convocatoria}'='1'
       AND EXISTS(SELECT FROM public.cambios_oportunidad h WHERE h.oportunidad_id=o.id
                  AND h.datos_cambio#>>'{convocatoria,estado_convocatoria}'='2'))
   THEN CONTINUE; END IF;
IF o.fecha_ultimo_cambio IS NULL OR greatest((o.fecha_ultimo_cambio AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago',o.detectada_at)>=now()-interval '14 days' OR (o.datos_originales#>>'{estado,codigo}') IS DISTINCT FROM o.estado_codigo OR NOT coalesce(CASE o.estado_codigo WHEN 'cancelada' THEN true WHEN 'proveedor_seleccionado' THEN (o.fecha_cierre AT TIME ZONE 'UTC') < (now() AT TIME ZONE 'America/Santiago') WHEN 'desierta' THEN (o.fecha_cierre AT TIME ZONE 'UTC') < (now() AT TIME ZONE 'America/Santiago') AND o.datos_originales#>>'{convocatoria,estado_convocatoria}'='2' AND CASE WHEN pg_input_is_valid(o.datos_originales#>>'{fechas,fecha_cierre_segundo_llamado}','timestamp') THEN (o.datos_originales#>>'{fechas,fecha_cierre_segundo_llamado}')::timestamp < now() AT TIME ZONE 'America/Santiago' ELSE false END ELSE false END,false) THEN CONTINUE; END IF;
IF EXISTS(SELECT FROM public.faro_alertas a WHERE a.oportunidad_id=o.id) OR EXISTS(SELECT FROM public.faro_intentos_detalle a WHERE a.oportunidad_id=o.id) OR EXISTS(SELECT FROM public.oportunidades_detalle a WHERE a.oportunidad_id=o.id) OR EXISTS(SELECT FROM public.faro_control_archivado a WHERE a.oportunidad_id=o.id OR (a.fuente=o.fuente AND a.codigo=o.codigo)) THEN CONTINUE; END IF;
PERFORM 1 FROM public.cambios_oportunidad h WHERE h.oportunidad_id=o.id ORDER BY h.id FOR UPDATE;
IF EXISTS(SELECT FROM public.cambios_oportunidad h WHERE h.oportunidad_id=o.id AND (h.fecha_cambio_fuente IS NULL OR h.estado_nuevo IS NULL OR greatest((h.fecha_cambio_fuente AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago',h.detectado_at)>=now()-interval '14 days')) OR (SELECT (h.datos_cambio->>'sha256')=encode(sha256(convert_to(o.datos_originales::text,'UTF8')),'hex') AND h.estado_nuevo=o.estado_codigo AND h.fecha_cambio_fuente=o.fecha_ultimo_cambio FROM public.cambios_oportunidad h WHERE h.oportunidad_id=o.id ORDER BY h.fecha_cambio_fuente DESC,h.id DESC LIMIT 1) IS NOT TRUE THEN CONTINUE; END IF;
SELECT count(*),coalesce(sum(pg_column_size(h)),0) INTO n,b FROM public.cambios_oportunidad h WHERE h.oportunidad_id=o.id;
IF p_aplicar THEN
IF EXISTS (SELECT FROM public.faro_reconciliacion_archivado) THEN RAISE EXCEPTION 'Cola de recuperación pendiente'; END IF;
INSERT INTO public.faro_control_archivado(fuente,codigo,oportunidad_id,ultimo_cambio,huella_payload,destino) VALUES(o.fuente,o.codigo,o.id,o.fecha_ultimo_cambio,encode(sha256(convert_to(o.datos_originales::text,'UTF8')),'hex'),'descarte');
DELETE FROM public.oportunidades x WHERE x.id=o.id;
GET DIAGNOSTICS f=ROW_COUNT;
IF f<>1 OR EXISTS(SELECT FROM public.cambios_oportunidad h WHERE h.oportunidad_id=o.id) THEN RAISE EXCEPTION 'Retiro incompleto'; END IF;
END IF;
fichas:=fichas+1; eventos:=eventos+n; bytes_logicos:=bytes_logicos+b+pg_column_size(o);
END LOOP;
RETURN NEXT;
END $function$;

REVOKE ALL ON FUNCTION public.faro_retirar_lote(integer,boolean) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_retirar_lote(integer,boolean) TO service_role;
