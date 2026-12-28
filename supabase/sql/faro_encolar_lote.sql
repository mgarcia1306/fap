-- Candidato local. Aplicar solamente tras validar en PostgreSQL aislado
-- y autorizar la migración en radar_faro. No crea tablas ni modifica la cola.
CREATE FUNCTION public.faro_encolar_lote(p_alertas jsonb)
RETURNS integer
LANGUAGE plpgsql SECURITY INVOKER SET search_path=''
AS $$
DECLARE cantidad integer;
BEGIN
 IF jsonb_typeof(p_alertas) IS DISTINCT FROM 'array' THEN
   RAISE EXCEPTION 'Lote de alertas inválido';
 END IF;
 IF jsonb_array_length(p_alertas) NOT BETWEEN 1 AND 100 THEN
   RAISE EXCEPTION 'Tamaño de lote fuera de rango';
 END IF;

 -- Mismos filtros que faro_encolar. La vista determina el episodio
 -- VIGENTE en la misma sentencia; nunca se confía en una reapertura
 -- previamente leída por Python. El anti-join evita intentos duplicados
 -- conocidos; ON CONFLICT protege también las inserciones concurrentes.
 INSERT INTO public.faro_alertas
       (cliente_id,oportunidad_id,convocatoria,plan,disponible_at,reapertura_id)
 SELECT p.p_cliente,c.id,p.p_llamado,p.p_plan,p.p_fecha,c.reapertura_id
 FROM jsonb_array_elements(p_alertas) WITH ORDINALITY AS e(item,pos)
 CROSS JOIN LATERAL jsonb_to_record(e.item) AS p
      (p_cliente text,p_id bigint,p_llamado smallint,p_version text,
       p_plan text,p_fecha timestamptz)
 JOIN public.faro_candidatos c ON c.id=p.p_id
       AND c.version=p.p_version AND c.convocatoria=p.p_llamado::text
 WHERE c.productos_solicitados IS NOT NULL
   AND ((c.fecha_cierre AT TIME ZONE 'UTC') AT TIME ZONE 'America/Santiago')>p.p_fecha
   AND NOT EXISTS (
       SELECT FROM public.faro_alertas a
       WHERE a.cliente_id=p.p_cliente AND a.oportunidad_id=c.id
         AND a.convocatoria=p.p_llamado AND a.reapertura_id=c.reapertura_id
   )
 ORDER BY p.p_cliente,c.id,p.p_llamado,c.reapertura_id,e.pos
 ON CONFLICT DO NOTHING;
 GET DIAGNOSTICS cantidad = ROW_COUNT;
 RETURN cantidad;
END $$;

REVOKE ALL ON FUNCTION public.faro_encolar_lote(jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_encolar_lote(jsonb) TO service_role;
