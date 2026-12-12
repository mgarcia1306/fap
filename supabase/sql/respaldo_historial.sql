-- Exportador temporal de filas canónicas. La migración final retira esta RPC.
CREATE FUNCTION public.faro_exportar_historial(p_desde bigint)
RETURNS TABLE(id bigint, fila text) LANGUAGE sql STABLE SECURITY INVOKER
SET search_path='' SET timezone='UTC' AS $$
  SELECT h.id,to_jsonb(h)::text FROM public.cambios_oportunidad h
  WHERE h.id > p_desde ORDER BY h.id LIMIT 1000
$$;
REVOKE ALL ON FUNCTION public.faro_exportar_historial(bigint) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.faro_exportar_historial(bigint) TO service_role;
NOTIFY pgrst,'reload schema';
