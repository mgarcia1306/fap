-- radar_faro. Una fila privada, sin tickets, clientes ni historial por petición.
SET LOCAL lock_timeout = '4s';
CREATE TABLE faro_interno.cuota_chilecompra (
    unica boolean PRIMARY KEY DEFAULT true CHECK (unica),
    pausa_hasta timestamptz,
    ultimo_429 timestamptz,
    racha int NOT NULL DEFAULT 0,
    turno uuid,
    inicio timestamptz,
    recurso text,
    horas jsonb NOT NULL DEFAULT '{}'
);
ALTER TABLE faro_interno.cuota_chilecompra ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON faro_interno.cuota_chilecompra FROM PUBLIC,anon,authenticated,service_role;
INSERT INTO faro_interno.cuota_chilecompra DEFAULT VALUES;

CREATE FUNCTION public.faro_api_tomar(p_recurso text, p_id bigint DEFAULT NULL, p_version text DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE
  c faro_interno.cuota_chilecompra%ROWTYPE;
  t timestamptz; h bigint; tot int; bloques jsonb; siguiente timestamptz;
  autorizado boolean; token uuid;
BEGIN
  IF p_recurso IS NULL OR p_recurso NOT IN ('publicaciones','cambios','detalle','retencion','diagnostico')
    OR (p_recurso IN ('detalle','retencion')) IS DISTINCT FROM (p_id IS NOT NULL)
    OR (p_recurso='detalle') IS DISTINCT FROM (p_version IS NOT NULL) THEN
    RAISE EXCEPTION 'Parámetros de consulta inválidos';
  END IF;
  SELECT * INTO STRICT c FROM faro_interno.cuota_chilecompra WHERE unica FOR UPDATE;
  t := clock_timestamp();
  IF c.pausa_hasta > t THEN
    RETURN jsonb_build_object('motivo','pausa','hasta',c.pausa_hasta);
  END IF;
  -- Recuperar un turno huérfano si se interrumpe un runner.
  IF c.turno IS NOT NULL AND c.inicio + interval '90 seconds' > t THEN
    RETURN '{"motivo":"ocupado","esperar":2}'::jsonb;
  END IF;
  siguiente := c.inicio + CASE
    WHEN p_recurso IN ('detalle','retencion') AND c.recurso IN ('publicaciones','cambios')
      THEN interval '30 seconds'
    WHEN p_recurso IN ('detalle','retencion') THEN interval '5 seconds'
    ELSE interval '1.25 seconds' END;
  IF siguiente > t THEN
    RETURN jsonb_build_object('motivo','espaciado','esperar',extract(epoch FROM siguiente-t));
  END IF;
  -- Incluye íntegra la hora de hace 24 h para no asumir una hora de reinicio.
  h := floor(extract(epoch FROM t)/3600);
  SELECT coalesce(jsonb_object_agg(key,value),'{}'),coalesce(sum(value::int),0)
    INTO bloques,tot FROM jsonb_each_text(c.horas) WHERE key::bigint >= h-24;
  IF tot >= 10000 THEN
    RETURN '{"motivo":"tope_diario"}'::jsonb;
  END IF;
  IF p_recurso='detalle' THEN
    autorizado := public.faro_reservar(p_id,p_version);
  ELSIF p_recurso='retencion' THEN
    autorizado := public.faro_reservar_retencion(p_id);
  ELSE
    autorizado := true;
  END IF;
  IF autorizado IS NOT TRUE THEN RETURN '{"motivo":"sin_reserva"}'::jsonb; END IF;
  token := gen_random_uuid();
  UPDATE faro_interno.cuota_chilecompra SET turno=token,inicio=t,recurso=p_recurso,
    horas=bloques || jsonb_build_object(h::text,1+coalesce((bloques->>h::text)::int,0))
    WHERE unica;
  RETURN jsonb_build_object('turno',token,'reservadas',tot+1);
END $$;

CREATE FUNCTION public.faro_api_cerrar(p_turno uuid, p_estado integer, p_retry bigint DEFAULT NULL)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE c faro_interno.cuota_chilecompra%ROWTYPE; t timestamptz; espera bigint; n int;
BEGIN
  SELECT * INTO STRICT c FROM faro_interno.cuota_chilecompra WHERE unica FOR UPDATE;
  t := clock_timestamp();
  IF p_turno IS NULL THEN RAISE EXCEPTION 'Turno ausente'; END IF;
  IF p_estado=429 THEN
    n := CASE WHEN c.ultimo_429>t-interval '1 hour' THEN least(5,c.racha+1) ELSE 1 END;
    espera := greatest(2,coalesce(p_retry,least(1800,120*(1<<(n-1)))));
    -- Una respuesta tardía solo puede extender la pausa, nunca liberar otro turno.
    c.pausa_hasta := greatest(c.pausa_hasta,
      CASE WHEN espera>3000000000000 THEN 'infinity'::timestamptz
           ELSE t + make_interval(secs=>espera) END);
    UPDATE faro_interno.cuota_chilecompra SET pausa_hasta=c.pausa_hasta,ultimo_429=t,racha=n
      WHERE unica;
  END IF;
  UPDATE faro_interno.cuota_chilecompra SET turno=NULL WHERE unica AND turno=p_turno;
  RETURN jsonb_build_object('hasta',c.pausa_hasta,'esperar',espera);
END $$;
REVOKE ALL ON FUNCTION public.faro_api_tomar(text,bigint,text), public.faro_api_cerrar(uuid,integer,bigint)
  FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_api_tomar(text,bigint,text), public.faro_api_cerrar(uuid,integer,bigint)
  TO service_role;
NOTIFY pgrst,'reload schema';
