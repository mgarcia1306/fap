-- Transacción 2. Reintentable si falla. El bloqueo se revierte con toda la carga.
SET LOCAL TIME ZONE 'UTC';
SET LOCAL lock_timeout='4s';
SET LOCAL work_mem='32MB';
LOCK TABLE public.oportunidades, public.cambios_oportunidad IN ACCESS EXCLUSIVE MODE;
LOCK TABLE faro_transicion.bloques IN ACCESS EXCLUSIVE MODE;
DO $$ BEGIN
  IF EXISTS(SELECT FROM public.cambios_oportunidad) OR pg_database_size(current_database())>250000000
    THEN RAISE EXCEPTION 'Corte pendiente o margen insuficiente'; END IF;
END $$;
DROP TRIGGER faro_pausa_cambios ON public.cambios_oportunidad;
INSERT INTO public.cambios_oportunidad
  (id,oportunidad_id,fecha_cambio_fuente,detectado_at,estado_anterior,estado_nuevo,huella_cambio,datos_cambio)
  OVERRIDING SYSTEM VALUE SELECT * FROM faro_transicion.eventos;
DO $$
DECLARE huella text;
BEGIN
  SELECT encode(sha256(string_agg(sha256(convert_to(to_jsonb(h)::text,'UTF8')),''::bytea ORDER BY id)),'hex')
  INTO huella FROM public.cambios_oportunidad h;
  IF huella IS DISTINCT FROM '7c9fb61f9e213eb11e169cfb09171021798f2a19c42f3cee41c02d70125ce72d'
    OR (SELECT count(*) FROM public.cambios_oportunidad)<>162276
    OR (SELECT last_value FROM public.cambios_oportunidad_id_seq)<(SELECT max(id) FROM public.cambios_oportunidad)
    THEN RAISE EXCEPTION 'Falló la validación del historial reconstruido'; END IF;
END $$;
DROP TRIGGER faro_pausa_fichas ON public.oportunidades;
DROP FUNCTION faro_transicion.pausa();
DROP VIEW faro_transicion.eventos;
DROP FUNCTION faro_transicion.copiar(integer);
DROP TABLE faro_transicion.bloques;
DROP SCHEMA faro_transicion;
DROP FUNCTION public.faro_exportar_historial(bigint);
ANALYZE public.cambios_oportunidad;
