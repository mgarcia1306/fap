-- Ejecutar exclusivamente con psql en una base de pruebas VACÍA.
-- No usar en radar_faro. El fixture y las funciones se revierten.
\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
 IF to_regclass('public.faro_alertas') IS NOT NULL
    OR to_regclass('public.faro_candidatos') IS NOT NULL
    OR to_regprocedure('public.faro_encolar_lote(jsonb)') IS NOT NULL THEN
   RAISE EXCEPTION 'La base no está vacía; ensayo cancelado';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN CREATE ROLE anon; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN CREATE ROLE authenticated; END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='service_role') THEN CREATE ROLE service_role; END IF;
END $$;
CREATE TABLE public.faro_candidatos (
 id bigint PRIMARY KEY, version text NOT NULL, convocatoria text NOT NULL,
 reapertura_id bigint NOT NULL, productos_solicitados jsonb, fecha_cierre timestamptz NOT NULL
);
CREATE TABLE public.faro_alertas (
 cliente_id text NOT NULL, oportunidad_id bigint NOT NULL, convocatoria smallint NOT NULL,
 plan text NOT NULL, disponible_at timestamptz NOT NULL, reapertura_id bigint NOT NULL,
 estado_entrega text NOT NULL DEFAULT 'pendiente',
 PRIMARY KEY(cliente_id,oportunidad_id,convocatoria,reapertura_id)
);
\ir faro_encolar_lote.sql
INSERT INTO public.faro_candidatos VALUES
 (1,'v1','1',0,'[{}]',((now() AT TIME ZONE 'America/Santiago') AT TIME ZONE 'UTC')+interval '2 days'),
 (2,'v2','1',0,NULL,((now() AT TIME ZONE 'America/Santiago') AT TIME ZONE 'UTC')+interval '2 days'),
 (3,'v3','1',0,'[{}]',((now() AT TIME ZONE 'America/Santiago') AT TIME ZONE 'UTC')-interval '2 days');
DO $test$
DECLARE a jsonb; b jsonb; lote jsonb;
BEGIN
 IF has_function_privilege('anon','public.faro_encolar_lote(jsonb)','EXECUTE')
 OR has_function_privilege('authenticated','public.faro_encolar_lote(jsonb)','EXECUTE')
 OR NOT has_function_privilege('service_role','public.faro_encolar_lote(jsonb)','EXECUTE') THEN
   RAISE EXCEPTION 'Permisos incorrectos';
 END IF;
 a:=jsonb_build_object('p_cliente','TEST-A','p_id',1,'p_llamado',1,'p_version','v1','p_plan','pro','p_fecha',now());
 b:=a||'{"p_cliente":"TEST-B","p_plan":"premium"}';
 lote:=jsonb_build_array(a,a,b,
        a||'{"p_version":"antigua"}',a||'{"p_llamado":2}',
        a||'{"p_id":2,"p_version":"v2"}',a||'{"p_id":3,"p_version":"v3"}');
 IF public.faro_encolar_lote(lote)<>2 THEN RAISE EXCEPTION 'Filtro inicial'; END IF;
 IF public.faro_encolar_lote(lote)<>0 THEN RAISE EXCEPTION 'Repetición'; END IF;
 UPDATE public.faro_alertas SET estado_entrega='incierta' WHERE cliente_id='TEST-A';
 IF public.faro_encolar_lote(jsonb_build_array(a||'{"p_plan":"premium"}'))<>0
 OR NOT EXISTS(SELECT FROM public.faro_alertas WHERE cliente_id='TEST-A'
              AND plan='pro' AND estado_entrega='incierta') THEN
   RAISE EXCEPTION 'Alteración de alerta existente';
 END IF;
 UPDATE public.faro_candidatos SET reapertura_id=42 WHERE id=1;
 IF public.faro_encolar_lote(jsonb_build_array(a,b))<>2 THEN RAISE EXCEPTION 'Reapertura'; END IF;
 UPDATE public.faro_candidatos SET convocatoria='2',version='v4' WHERE id=1;
 IF public.faro_encolar_lote(jsonb_build_array(a,b))<>0 THEN RAISE EXCEPTION 'Versión y llamado obsoletos'; END IF;
 IF public.faro_encolar_lote(jsonb_build_array(a||'{"p_llamado":2,"p_version":"v4"}'))<>1 THEN
   RAISE EXCEPTION 'Segundo llamado';
 END IF;
 IF (SELECT count(*) FROM public.faro_alertas)<>5 THEN RAISE EXCEPTION 'Total de alertas'; END IF;
 BEGIN
   PERFORM public.faro_encolar_lote('[]');
   RAISE EXCEPTION 'El lote vacío fue aceptado' USING ERRCODE='check_violation';
 EXCEPTION WHEN raise_exception THEN NULL;
 END;
END $test$;
-- Verificar también que el rol de ejecución real puede usar la función
-- sin privilegios de actualización sobre las alertas existentes.
GRANT SELECT ON public.faro_candidatos,public.faro_alertas TO service_role;
GRANT INSERT ON public.faro_alertas TO service_role;
SET LOCAL ROLE service_role;
DO $$
BEGIN
 IF public.faro_encolar_lote(jsonb_build_array(jsonb_build_object(
    'p_cliente','TEST-C','p_id',1,'p_llamado',2,'p_version','v4',
    'p_plan','pro','p_fecha',now())))<>1 THEN
   RAISE EXCEPTION 'Invocación del rol service_role fallida';
 END IF;
END $$;
RESET ROLE;
ROLLBACK;
