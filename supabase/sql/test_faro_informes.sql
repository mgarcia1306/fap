-- Base efímera exclusivamente. Roles y tabla mínima del esquema real.
create role anon;
create role authenticated;
create role service_role bypassrls;
create table public.clientes(rut_empresa text primary key);
grant usage on schema public to service_role;
grant select,update on public.clientes to service_role;
insert into public.clientes values ('A'),('B'),('C');
\ir faro_informes_propuesto.sql
set role service_role;
do $$
declare a jsonb; b jsonb; s boolean;
begin
 a:=public.faro_informe_reservar('A','<a1>', repeat('a',64),3,'PRO');
 b:=public.faro_informe_reservar('B','<b1>', repeat('a',64),1,'BASICO');
 assert (a->>'numero')::int=1 and (b->>'numero')::int=1;
 assert public.faro_informe_reservar('A','<a1>',repeat('a',64),3,'PRO')=a;
 begin
   perform public.faro_informe_reservar('A','<duplicado>',repeat('a',64),3,'PRO');
   raise exception 'Debió bloquearse el lote duplicado';
 exception when unique_violation then null;
 end;
 assert (public.faro_informe_reservar('A','<a2>',repeat('b',64),4,'PREMIUM')->>'numero')::int=2;
 s:=public.faro_informe_iniciar('<a1>','00000000-0000-0000-0000-000000000001');
 assert s;
 assert not public.faro_informe_iniciar('<a1>','00000000-0000-0000-0000-000000000001');
 assert not public.faro_informe_iniciar('<a1>','00000000-0000-0000-0000-000000000002',true);
 assert public.faro_informe_finalizar('<a1>','00000000-0000-0000-0000-000000000001','fallido');
 assert not public.faro_informe_iniciar('<a1>','00000000-0000-0000-0000-000000000002');
 assert public.faro_informe_iniciar('<a1>','00000000-0000-0000-0000-000000000002',true);
 assert public.faro_informe_finalizar('<a1>','00000000-0000-0000-0000-000000000002','aceptado');
 assert public.faro_informe_finalizar('<a1>','00000000-0000-0000-0000-000000000002','aceptado');
 assert not public.faro_informe_iniciar('<a1>','00000000-0000-0000-0000-000000000003',true);
 assert (select count(*) from public.faro_informes where rut_cliente='A' and estado='aceptado')=1;
 assert (select count(*) from public.faro_informe_intentos where mensaje_id='<a1>')=2;
end $$;
reset role;
do $$
begin
 assert not has_function_privilege('anon','public.faro_informe_reservar(text,text,text,integer,text)','EXECUTE');
 assert not has_function_privilege('authenticated','public.faro_informe_iniciar(text,uuid,boolean)','EXECUTE');
 assert not has_table_privilege('anon','public.faro_informes','SELECT');
end $$;
