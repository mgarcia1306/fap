-- El techo operativo deja 75 MB de margen sobre una cuota conservadora de 500 MB.
CREATE OR REPLACE FUNCTION public.faro_margen_ingesta() RETURNS boolean
LANGUAGE sql VOLATILE SET search_path='' AS $$
  SELECT pg_database_size(current_database()) < 425000000
$$;
REVOKE ALL ON FUNCTION public.faro_margen_ingesta() FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_margen_ingesta() TO service_role;

CREATE FUNCTION public.faro_limitar_ingesta() RETURNS trigger
LANGUAGE plpgsql SET search_path='' AS $$
BEGIN
  IF NOT public.faro_margen_ingesta() THEN
    RAISE EXCEPTION USING ERRCODE='53000', MESSAGE='FARO: ingesta pausada por el límite de espacio';
  END IF;
  RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION public.faro_limitar_ingesta() FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_limitar_ingesta() TO service_role;
CREATE TRIGGER faro_limite_ingesta BEFORE INSERT OR UPDATE ON public.oportunidades
FOR EACH STATEMENT EXECUTE FUNCTION public.faro_limitar_ingesta();
CREATE TRIGGER faro_limite_eventos BEFORE INSERT OR UPDATE ON public.cambios_oportunidad
FOR EACH STATEMENT EXECUTE FUNCTION public.faro_limitar_ingesta();
CREATE TRIGGER faro_limite_cola BEFORE INSERT ON public.faro_reconciliacion_archivado
FOR EACH STATEMENT EXECUTE FUNCTION public.faro_limitar_ingesta();

-- Los escritores anteriores que enviaban el objeto íntegro también producen un evento ligero.
CREATE FUNCTION public.faro_compactar_cambio() RETURNS trigger
LANGUAGE plpgsql SET search_path='' AS $$
BEGIN
  NEW.datos_cambio:=public.faro_evento_compacto(NEW.datos_cambio);
  RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION public.faro_compactar_cambio() FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_compactar_cambio() TO service_role;
CREATE TRIGGER faro_evento_ligero BEFORE INSERT OR UPDATE OF datos_cambio ON public.cambios_oportunidad
FOR EACH ROW EXECUTE FUNCTION public.faro_compactar_cambio();
