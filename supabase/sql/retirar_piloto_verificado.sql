-- Sólo para el primer piloto, en una transacción READ COMMITTED con TimeZone UTC.
-- El operador verifica el lote en Neon y la respuesta del verificador oficial.
-- faro.reserva_verificada contiene la marca exacta de la reserva de esa consulta.
-- Sin faro.aplicar_retiro = 'si' comprueba los requisitos sin retirar filas.
DO $piloto$
DECLARE
  codigo_piloto constant text := '2724-1074-COT26';
  lote constant uuid := '8d64aa01-51c9-4c0b-9a12-202612090002';
  raiz constant text := '085cf67860f8c513267a399fcb791ca22bccb3c7b7924b370a32264b56482322';
  o public.oportunidades%rowtype;
  historial jsonb;
  reserva timestamptz := nullif(current_setting('faro.reserva_verificada',true),'')::timestamptz;
  filas integer;
BEGIN
  IF current_setting('transaction_isolation') <> 'read committed' OR current_setting('TimeZone') <> 'UTC' THEN
    RAISE EXCEPTION 'Utilizar READ COMMITTED y UTC';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended('faro:compra_agil_v2:'||codigo_piloto,0));
  SELECT * INTO o FROM public.oportunidades
    WHERE fuente='compra_agil_v2' AND codigo=codigo_piloto AND id=11532 FOR UPDATE;
  IF NOT FOUND THEN
    IF EXISTS (SELECT FROM public.faro_control_archivado WHERE fuente='compra_agil_v2'
               AND codigo=codigo_piloto AND oportunidad_id=11532 AND lote_id=lote
               AND huella_conjunto=raiz AND cantidad_cambios=4 AND destino='neon')
       AND NOT EXISTS (SELECT FROM public.oportunidades WHERE id=11532 OR (fuente='compra_agil_v2' AND codigo=codigo_piloto)) THEN
      RETURN;
    END IF;
    RAISE EXCEPTION 'Identidad inesperada';
  END IF;
  IF NOT EXISTS (SELECT FROM pg_trigger WHERE tgrelid='public.oportunidades'::regclass
      AND tgname='faro_impedir_alta_archivada' AND tgenabled IN ('O','A')) THEN
    RAISE EXCEPTION 'Falta protección contra altas directas';
  END IF;
  IF reserva IS NULL OR reserva < clock_timestamp()-interval '15 minutes' OR reserva > clock_timestamp()
     OR NOT EXISTS (SELECT FROM public.faro_intentos_retencion WHERE oportunidad_id=o.id AND reservado_at=reserva) THEN
    RAISE EXCEPTION 'Verificación oficial vencida o reserva diferente';
  END IF;
  IF (SELECT array_agg(conrelid::regclass ORDER BY conrelid::regclass::text COLLATE "C")
      FROM pg_constraint WHERE contype='f' AND confrelid='public.oportunidades'::regclass)
      IS DISTINCT FROM ARRAY['public.cambios_oportunidad'::regclass,'public.faro_alertas'::regclass,
                             'public.faro_intentos_detalle'::regclass,'public.oportunidades_detalle'::regclass] THEN
    RAISE EXCEPTION 'Revisar cambios en las claves foráneas';
  END IF;
  -- El bloqueo de la ficha impide nuevas FK. Bloquear sus eventos también
  -- serializa las correcciones directas que no pasan por la RPC de ingesta.
  PERFORM 1 FROM public.cambios_oportunidad WHERE oportunidad_id=o.id ORDER BY id FOR UPDATE;
  SELECT jsonb_agg(to_jsonb(h) ORDER BY id) INTO historial FROM public.cambios_oportunidad h WHERE oportunidad_id=o.id;
  IF jsonb_array_length(historial) IS DISTINCT FROM 4 OR public.faro_huella_conjunto(to_jsonb(o),historial) IS DISTINCT FROM raiz
     OR NOT EXISTS (SELECT FROM public.faro_revision_retencion v WHERE v.id=o.id AND v.codigo=codigo_piloto
                    AND v.decision='verificar_en_origen' AND v.estado_codigo='desierta' AND v.llamado='2'
                    AND NOT v.con_alerta AND NOT v.con_reserva AND NOT v.con_detalle)
     OR EXISTS (SELECT FROM public.faro_control_archivado WHERE oportunidad_id=o.id OR (fuente=o.fuente AND codigo=o.codigo))
     THEN RAISE EXCEPTION 'Cambió la versión, la elegibilidad o la identidad'; END IF;
  IF current_setting('faro.aplicar_retiro',true) IS DISTINCT FROM 'si' THEN RETURN; END IF;
  INSERT INTO public.faro_control_archivado(fuente,codigo,oportunidad_id,ultimo_cambio,huella_payload,
                                           destino,lote_id,huella_conjunto,cantidad_cambios)
  VALUES(o.fuente,o.codigo,o.id,o.fecha_ultimo_cambio,encode(sha256(convert_to(o.datos_originales::text,'UTF8')),'hex'),
         'neon',lote,raiz,4);
  DELETE FROM public.oportunidades WHERE id=o.id AND fuente=o.fuente AND codigo=o.codigo;
  GET DIAGNOSTICS filas=ROW_COUNT;
  IF filas<>1 OR EXISTS (SELECT FROM public.cambios_oportunidad WHERE oportunidad_id=o.id) THEN
    RAISE EXCEPTION 'Retiro incompleto';
  END IF;
END $piloto$;
