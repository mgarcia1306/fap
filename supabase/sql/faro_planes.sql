-- Solo en FARO (clientes), nunca en radar_faro.
SET LOCAL lock_timeout = '5s';

CREATE FUNCTION public.faro_horarios_validos(h time[])
RETURNS boolean LANGUAGE sql IMMUTABLE STRICT SET search_path = '' AS $$
  SELECT cardinality(h)>0 AND array_ndims(h)=1
     AND cardinality(h)=(SELECT count(DISTINCT t) FROM unnest(h) t
                          WHERE t<time '24:00' AND extract(second FROM t)=0)
$$;
REVOKE ALL ON FUNCTION public.faro_horarios_validos(time[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.faro_horarios_validos(time[]) TO service_role;

CREATE TABLE public.planes (
  codigo text PRIMARY KEY,
  inmediato boolean NOT NULL,
  horarios_entrega time[],
  CONSTRAINT planes_modalidad CHECK (
    (inmediato AND horarios_entrega IS NULL)
    OR (NOT inmediato AND horarios_entrega IS NOT NULL
        AND public.faro_horarios_validos(horarios_entrega)))
);
ALTER TABLE public.planes ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.planes FROM PUBLIC, anon, authenticated, service_role;
GRANT SELECT ON public.planes TO service_role;

INSERT INTO public.planes(codigo,inmediato,horarios_entrega) VALUES
  ('gratuito',false,'{09:00}'), ('pro',false,'{09:00,17:00}'), ('premium',true,NULL);

ALTER TABLE public.clientes ADD COLUMN horarios_entrega time[]
  CONSTRAINT clientes_horarios_validos CHECK (public.faro_horarios_validos(horarios_entrega));
COMMENT ON COLUMN public.clientes.horarios_entrega IS
  'Horas diarias en America/Santiago. NULL hereda el horario del plan.';

DO $$
DECLARE n int;
BEGIN
  UPDATE public.clientes SET horarios_entrega='{01:00,09:00,17:00}'
   WHERE plan='gratuito' AND estado='activo' AND acepta_terminos AND acepta_alertas
     AND fecha_inicio<=now() AND fecha_fin>now()
     AND encode(sha256(convert_to(correo,'UTF8')),'hex') IN (
       'a746f66b525d9f5180b2760834811a83ca17a11d7fc7a5c994b2e76decbbc78f',
       '017035a8332236a45482f99ba9d7fd3dbce705ad4cd6e313677a40dd6a3720ec');
  GET DIAGNOSTICS n = ROW_COUNT;
  IF n<>2 OR (SELECT count(DISTINCT correo) FROM public.clientes
              WHERE horarios_entrega IS NOT NULL)<>2 THEN
    RAISE EXCEPTION 'No se identificaron exactamente los dos pilotos';
  END IF;
END $$;
NOTIFY pgrst, 'reload schema';
