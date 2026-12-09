-- Validado en Neon: ocho conexiones independientes, vencimiento y cupos.
-- Comparte el cerrojo y presupuesto de Bestia 2.
-- Conserva dos cupos para consultas comerciales.
-- La reserva de retención no crea dependencias comerciales permanentes.
CREATE TABLE IF NOT EXISTS public.faro_intentos_retencion (
  oportunidad_id bigint PRIMARY KEY,
  reservado_at timestamptz NOT NULL
);
ALTER TABLE public.faro_intentos_retencion ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.faro_intentos_retencion FROM public, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.faro_intentos_retencion TO service_role;

CREATE OR REPLACE FUNCTION public.faro_reservar_retencion(p_id bigint)
RETURNS boolean LANGUAGE plpgsql SET search_path TO '' AS $$
DECLARE instante timestamptz;
BEGIN
  PERFORM pg_advisory_xact_lock(630111,2);
  instante := clock_timestamp();
  IF (SELECT count(*) FROM public.faro_intentos_detalle WHERE reservado_at > instante - interval '15 minutes')
   + (SELECT count(*) FROM public.faro_intentos_retencion WHERE reservado_at > instante - interval '15 minutes') >= 3
   OR EXISTS (SELECT 1 FROM public.faro_intentos_retencion WHERE oportunidad_id=p_id AND reservado_at > instante - interval '15 minutes')
   OR NOT EXISTS (SELECT 1 FROM public.faro_revision_retencion WHERE id=p_id AND decision='verificar_en_origen')
  THEN RETURN false; END IF;
  INSERT INTO public.faro_intentos_retencion VALUES(p_id,instante)
  ON CONFLICT(oportunidad_id) DO UPDATE SET reservado_at=excluded.reservado_at;
  RETURN true;
END $$;
REVOKE ALL ON FUNCTION public.faro_reservar_retencion(bigint) FROM public, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.faro_reservar_retencion(bigint) TO service_role;

-- Obligatorio: desplegar ambas funciones juntas, en una transacción.
CREATE OR REPLACE FUNCTION public.faro_reservar(p_id bigint,p_version text)
RETURNS boolean LANGUAGE plpgsql SET search_path TO '' AS $$
DECLARE instante timestamptz;
BEGIN
  PERFORM pg_advisory_xact_lock(630111,2);
  instante := clock_timestamp();
  IF (SELECT count(*) FROM public.faro_intentos_detalle WHERE reservado_at > instante-interval '15 minutes')
   + (SELECT count(*) FROM public.faro_intentos_retencion WHERE reservado_at > instante-interval '15 minutes') >= 5
   OR EXISTS(SELECT 1 FROM public.faro_intentos_detalle WHERE oportunidad_id=p_id AND reservado_at > instante-interval '15 minutes')
   OR NOT EXISTS(SELECT 1 FROM public.faro_candidatos WHERE id=p_id AND version=p_version AND productos_solicitados IS NULL)
  THEN RETURN false; END IF;
  INSERT INTO public.faro_intentos_detalle VALUES(p_id,instante)
  ON CONFLICT(oportunidad_id) DO UPDATE SET reservado_at=excluded.reservado_at;
  RETURN true;
END $$;
REVOKE ALL ON FUNCTION public.faro_reservar(bigint,text) FROM public, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.faro_reservar(bigint,text) TO service_role;

CREATE OR REPLACE VIEW public.faro_cupos_detalle WITH (security_invoker=true) AS
SELECT greatest(0::bigint,5-(SELECT count(*) FROM public.faro_intentos_detalle WHERE reservado_at>now()-interval '15 minutes')-(SELECT count(*) FROM public.faro_intentos_retencion WHERE reservado_at>now()-interval '15 minutes')) AS libres;
REVOKE ALL ON public.faro_cupos_detalle FROM public, anon, authenticated;
GRANT SELECT ON public.faro_cupos_detalle TO service_role;
CREATE INDEX IF NOT EXISTS faro_intentos_retencion_reservado_idx ON public.faro_intentos_retencion(reservado_at);
