-- Consumir el único archivo preexistente sin credenciales externas en el cron.
CREATE SCHEMA IF NOT EXISTS faro_interno;
REVOKE ALL ON SCHEMA faro_interno FROM PUBLIC,anon,authenticated,service_role;
CREATE TABLE faro_interno.respaldo_legado (
  oportunidad_id bigint PRIMARY KEY, lote_id uuid NOT NULL, ficha jsonb NOT NULL,
  historial jsonb NOT NULL, raiz text NOT NULL,
  CHECK ((ficha->>'id')::bigint=oportunidad_id AND public.faro_huella_conjunto(ficha,historial)=raiz)
);
REVOKE ALL ON faro_interno.respaldo_legado FROM PUBLIC,anon,authenticated,service_role;
-- Una sola fila de seguimiento, sin códigos ni datos personales.
CREATE TABLE faro_interno.ultima_retencion (
  unica boolean PRIMARY KEY DEFAULT true CHECK (unica),
  ejecutada timestamptz NOT NULL, resultado jsonb NOT NULL
);
REVOKE ALL ON faro_interno.ultima_retencion FROM PUBLIC,anon,authenticated,service_role;

CREATE OR REPLACE FUNCTION faro_interno.consumir_cola() RETURNS integer
LANGUAGE plpgsql SET search_path='' SET lock_timeout='3s' AS $$
DECLARE pendiente record; respaldo faro_interno.respaldo_legado%rowtype; recuperado bigint; total integer:=0;
BEGIN
  IF NOT pg_try_advisory_xact_lock(630111,15) THEN RETURN 0; END IF;
  FOR pendiente IN SELECT * FROM public.faro_pendientes_archivado(NULL,10) LOOP
    IF pendiente.destino='descarte' THEN
      recuperado:=public.faro_reconciliar_descarte(pendiente.codigo);
    ELSE
      SELECT * INTO STRICT respaldo FROM faro_interno.respaldo_legado
      WHERE oportunidad_id=pendiente.oportunidad_id AND lote_id=pendiente.lote_id;
      recuperado:=public.faro_reconciliar_archivado(pendiente.codigo,pendiente.lote_id,
                                                   respaldo.ficha,respaldo.historial);
      IF NOT EXISTS (SELECT FROM public.faro_control_archivado WHERE oportunidad_id=pendiente.oportunidad_id) THEN
        DELETE FROM faro_interno.respaldo_legado WHERE oportunidad_id=pendiente.oportunidad_id;
      END IF;
    END IF;
    IF recuperado IS NOT NULL AND recuperado<>pendiente.oportunidad_id THEN RAISE EXCEPTION 'Identidad distinta'; END IF;
    IF recuperado IS NOT NULL THEN total:=total+1; END IF;
  END LOOP;
  RETURN total;
END $$;

CREATE OR REPLACE FUNCTION faro_interno.retencion() RETURNS jsonb
LANGUAGE plpgsql SET search_path='' SET lock_timeout='3s' AS $$
DECLARE resultado jsonb;
BEGIN
  IF EXISTS (SELECT FROM public.faro_reconciliacion_archivado) THEN
    resultado:=jsonb_build_object('pausa','cola pendiente');
  ELSIF NOT EXISTS (SELECT FROM public.sincronizaciones WHERE fuente='compra_agil_v2_reciente'
    AND estado='correcto' AND ultimo_cambio_procesado_at BETWEEN now()-interval '90 minutes' AND now()) THEN
    resultado:=jsonb_build_object('pausa','ingesta atrasada');
  ELSE
    SELECT to_jsonb(r) INTO resultado FROM public.faro_retirar_lote(100,true) r;
  END IF;
  resultado:=resultado||jsonb_build_object('bd_bytes',pg_database_size(current_database()));
  INSERT INTO faro_interno.ultima_retencion(ejecutada,resultado) VALUES (now(),resultado)
    ON CONFLICT (unica) DO UPDATE SET ejecutada=excluded.ejecutada,resultado=excluded.resultado;
  RETURN resultado;
END $$;
REVOKE ALL ON FUNCTION faro_interno.retencion(),faro_interno.consumir_cola() FROM PUBLIC,anon,authenticated,service_role;
CREATE EXTENSION IF NOT EXISTS pg_cron;
SELECT cron.schedule('faro-recuperar-cola','*/5 * * * *','SELECT faro_interno.consumir_cola()');
SELECT cron.schedule('faro-retencion-14d','3,13,23,33,43,53 * * * *','SELECT faro_interno.retencion()');
