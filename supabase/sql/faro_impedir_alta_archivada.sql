-- El camino normal y la recuperación comparten el cerrojo por código.
-- La comprobación diferida permite restaurar la ficha y consumir su control
-- en la misma transacción. Un INSERT directo no puede dejar ambos estados.
CREATE FUNCTION public.faro_impedir_alta_archivada()
RETURNS trigger LANGUAGE plpgsql SET search_path TO '' AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended('faro:compra_agil_v2:' || NEW.codigo,0));
  IF EXISTS (SELECT FROM public.faro_control_archivado c
             WHERE (c.fuente,c.codigo)=(NEW.fuente,NEW.codigo) OR c.oportunidad_id=NEW.id)
     AND EXISTS (SELECT FROM public.oportunidades o WHERE o.id=NEW.id
                 AND (o.fuente,o.codigo)=(NEW.fuente,NEW.codigo)) THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='Identidad archivada: usar la RPC FARO de ingesta o recuperación';
  END IF;
  RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION public.faro_impedir_alta_archivada() FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_impedir_alta_archivada() TO service_role;
CREATE CONSTRAINT TRIGGER faro_impedir_alta_archivada
AFTER INSERT OR UPDATE OF id,fuente,codigo ON public.oportunidades
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
WHEN (NEW.fuente='compra_agil_v2')
EXECUTE FUNCTION public.faro_impedir_alta_archivada();
