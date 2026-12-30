"""Ejecutar únicamente con PG* apuntando a la base efímera creada por CI."""
import concurrent.futures
import subprocess
def sql(query):
    return subprocess.check_output(["psql","-XAt","-v","ON_ERROR_STOP=1","-c",query],text=True).strip()
def reserva(i):
    return int(sql(f"select (public.faro_informe_reservar('C','<c{i}>',lpad(to_hex({i}),64,'0'),1,'PRO')->>'numero')::bigint"))
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    numeros=list(pool.map(reserva,range(1,17)))
assert sorted(numeros)==list(range(1,17)), numeros
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    repetidos=list(pool.map(reserva,[17]*8))
assert repetidos==[17]*8, repetidos
assert sql("select count(*) from public.faro_informes where rut_cliente='C'")=='17'
print("Concurrencia: 16 reservas independientes + 8 repeticiones de una misma reserva OK")
