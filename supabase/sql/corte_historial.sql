-- Transacción 1. Requiere respaldo privado releído y SHA-256 del manifiesto
-- contrastado. La confirmación del TRUNCATE libera los archivos anteriores
-- antes de reconstruir, manteniendo la identidad, las FK y los índices.
SET LOCAL TIME ZONE 'UTC';
SET LOCAL lock_timeout='4s';
SET LOCAL work_mem='32MB';
LOCK TABLE public.oportunidades, public.cambios_oportunidad IN ACCESS EXCLUSIVE MODE;
LOCK TABLE faro_transicion.bloques IN ACCESS EXCLUSIVE MODE;
DO $$
DECLARE fuente text; compacta text;
BEGIN
  IF NOT EXISTS (SELECT FROM storage.objects o JOIN storage.buckets b ON b.id=o.bucket_id
    WHERE NOT b.public AND o.bucket_id='faro-respaldo-historial'
      AND o.name='antes-compactacion-20261211/manifiesto.json') THEN RAISE EXCEPTION 'Sin respaldo privado'; END IF;
  IF (SELECT count(*) FROM public.oportunidades)<>60092 OR
     (SELECT count(*) FROM public.cambios_oportunidad)<>162276 OR
     EXISTS(SELECT FROM public.faro_reconciliacion_archivado) THEN RAISE EXCEPTION 'Cambió la base'; END IF;
  SELECT encode(sha256(string_agg(sha256(convert_to(to_jsonb(h)::text,'UTF8')),''::bytea ORDER BY id)),'hex')
    INTO fuente FROM public.cambios_oportunidad h;
  SELECT encode(sha256(string_agg(sha256(convert_to(to_jsonb(e)::text,'UTF8')),''::bytea ORDER BY id)),'hex')
    INTO compacta FROM faro_transicion.eventos e;
  IF fuente IS DISTINCT FROM '99c6dc10b51a81d1c62d146cef518670077350de5db5d75c9b751179250011ae'
    OR compacta IS DISTINCT FROM '7c9fb61f9e213eb11e169cfb09171021798f2a19c42f3cee41c02d70125ce72d' THEN
      RAISE EXCEPTION 'Origen o proyección sin verificar';
  END IF;
END $$;
CREATE FUNCTION faro_transicion.pausa() RETURNS trigger LANGUAGE plpgsql SET search_path='' AS $$
BEGIN RAISE EXCEPTION 'Migración de historial en curso'; END $$;
CREATE TRIGGER faro_pausa_fichas BEFORE INSERT OR UPDATE OR DELETE ON public.oportunidades
FOR EACH STATEMENT EXECUTE FUNCTION faro_transicion.pausa();
CREATE TRIGGER faro_pausa_cambios BEFORE INSERT OR UPDATE OR DELETE ON public.cambios_oportunidad
FOR EACH STATEMENT EXECUTE FUNCTION faro_transicion.pausa();
TRUNCATE TABLE public.cambios_oportunidad CONTINUE IDENTITY;
