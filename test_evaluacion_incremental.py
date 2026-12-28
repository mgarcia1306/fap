import copy
import gzip
import json
import tempfile
import unittest
from datetime import datetime,time,timezone
from pathlib import Path

from motor_alertas import run
from test_motor_alertas import FakeDB,response

AHORA=datetime(2026,12,28,11,55,tzinfo=timezone.utc)
METRICAS={"prioridades_calculadas","prioridades_reutilizadas",
          "evaluaciones_calculadas","evaluaciones_reutilizadas"}


def ficha(i,**cambios):
    return dict(dict(id=i,codigo=f"TEST-{i}",titulo="Aseo",version="v1",convocatoria="1",
                     reapertura_id=0,elegible_alerta=True,region_codigo=5,
                     fecha_cierre="2026-12-28T20:00:00Z",moneda="CLP",monto=10000,
                     productos_solicitados=[dict(nombre="aseo")]),**cambios)


def perfil(i,**cambios):
    return dict(dict(id=f"FICTICIO-{i}",activo=True,regiones=[5],horarios=None,
                     plan="premium",terminos=["aseo"],excluir=[]),**cambios)


class DB:
    def __init__(self,rows):
        self.rows=copy.deepcopy(rows)
        self.alertas=set()
        self.fallo=False
    def request(self,tabla,method="GET",params=None,data=None):
        if tabla=="faro_candidatos":
            return [r for r in self.rows if r["id"]>int(params["id"][3:])][:params["limit"]]
        assert tabla in ("rpc/faro_encolar","rpc/faro_encolar_lote")
        if self.fallo:
            raise TimeoutError("simulado")
        lote=data["p_alertas"] if tabla.endswith("_lote") else [data]
        n=len(self.alertas)
        for a in lote:
            r=next(x for x in self.rows if x["id"]==a["p_id"])
            assert a["p_version"]==r["version"]
            self.alertas.add((a["p_cliente"],r["id"],a["p_llamado"],r["reapertura_id"]))
        return len(self.alertas)-n if tabla.endswith("_lote") else len(self.alertas)>n


class IncrementalTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.estado=Path(self.tmp.name)/"privado.json.gz"
        self.a=DB([ficha(1),ficha(2,productos_solicitados=[dict(nombre="cemento")])])
        self.b=DB(self.a.rows)
        self.perfiles=[perfil(1),perfil(2,terminos=["cemento"])]
    def comparacion(self,**cambios):
        args=dict(perfiles=self.perfiles,ahora=AHORA,persistir=True,encolar_por_lotes=True)
        args.update(cambios)
        a=run(self.a,**args)
        b=run(self.b,**args,estado_incremental=self.estado)
        self.assertEqual({k:v for k,v in a.items() if k not in METRICAS},
                         {k:v for k,v in b.items() if k not in METRICAS})
        self.assertEqual(self.a.alertas,self.b.alertas)
        return b
    def actualizar(self,i,**cambios):
        for db in (self.a,self.b):
            db.rows[i].update(copy.deepcopy(cambios))
    def test_repeticion_recupera_prioridades_y_matching(self):
        inicial=self.comparacion()
        self.assertEqual((inicial["prioridades_calculadas"],inicial["evaluaciones_calculadas"]),(4,4))
        anterior=self.estado.read_bytes()
        segundo=self.comparacion()
        self.assertEqual((segundo["prioridades_reutilizadas"],segundo["evaluaciones_reutilizadas"]),(4,4))
        self.assertEqual((segundo["prioridades_calculadas"],segundo["evaluaciones_calculadas"]),(0,0))
        self.assertEqual(segundo["encoladas"],0)
        self.assertEqual(anterior,self.estado.read_bytes())
        with gzip.open(self.estado,"rb") as f:
            self.assertNotIn(b"FICTICIO",f.read())
    def test_nuevas_versiones_reaperturas_y_detalle_modificado(self):
        self.comparacion()
        self.actualizar(0,version="v2",reapertura_id=8)
        for db in (self.a,self.b):
            db.rows.append(ficha(3))
        siguiente=self.comparacion()
        self.assertEqual(siguiente["prioridades_calculadas"],4)
        self.assertEqual(siguiente["prioridades_reutilizadas"],2)
        self.assertEqual(siguiente["encoladas"],2)
        # Cambios de detalle aunque la versión de origen sea la misma.
        self.actualizar(1,productos_solicitados=[dict(nombre="aseo")])
        siguiente=self.comparacion()
        self.assertEqual(siguiente["evaluaciones_calculadas"],2)
        self.assertEqual(siguiente["encoladas"],1)
    def test_cambio_perfil_o_alta_invalida_estado(self):
        self.comparacion()
        self.perfiles[0]["terminos"]=["cemento"]
        r=self.comparacion()
        self.assertEqual(r["prioridades_reutilizadas"],0)
        self.assertEqual(r["encoladas"],1)
        self.perfiles.append(perfil(3))
        r=self.comparacion()
        self.assertEqual(r["prioridades_calculadas"],6)
        self.assertEqual(r["encoladas"],1)
    def test_turno_de_entrega_recalculado_aunque_la_ficha_no_cambie(self):
        self.perfiles=[perfil(1,plan="pro",horarios=(time(9),time(17)))]
        self.actualizar(0,fecha_cierre="2026-12-28T10:00:00Z")
        self.comparacion()
        r=self.comparacion(ahora=datetime(2026,12,28,12,5,tzinfo=timezone.utc))
        self.assertEqual(r["prioridades_reutilizadas"],2)
        self.assertEqual(r["descartadas"],2)
        self.assertEqual(r["coincidencias"],0)
    def test_checkpoint_corrupto_o_alterado_recalcula(self):
        self.comparacion()
        self.estado.write_bytes(b"estado corrupto")
        r=self.comparacion()
        self.assertEqual(r["prioridades_reutilizadas"],0)
        datos=json.loads(gzip.decompress(self.estado.read_bytes()))
        datos["filas"][0][3]="0000"
        self.estado.write_bytes(gzip.compress(json.dumps(datos).encode()))
        r=self.comparacion()
        self.assertEqual(r["prioridades_reutilizadas"],0)
        self.assertGreater(self.comparacion()["prioridades_reutilizadas"],0)
    def test_error_no_avanza_checkpoint(self):
        self.comparacion()
        anterior=self.estado.read_bytes()
        self.b.rows[0]["version"]="v2"
        self.b.fallo=True
        with self.assertRaises(TimeoutError):
            run(self.b,perfiles=self.perfiles,ahora=AHORA,persistir=True,
                estado_incremental=self.estado,encolar_por_lotes=True)
        self.assertEqual(anterior,self.estado.read_bytes())
    def test_detalles_pendientes_se_siguen_consultando(self):
        db=FakeDB()
        db.ids=[1]
        p=perfil(1,regiones=[14],terminos=["ferreteria"])
        args=dict(perfiles=[p],ahora=AHORA,estado_incremental=self.estado)
        inicial=run(db,**args)
        self.assertEqual(inicial["pendientes"],1)
        def detalle(ticket,codigo):
            r=response(ticket,codigo)
            r["payload"].update(estado={"codigo":"publicada"},convocatoria={"estado_convocatoria":"1"},
                fechas={"fecha_cierre":"2030-12-01T12:00:00Z","fecha_ultimo_cambio":"2026-11-29T12:00:00Z"},
                productos_solicitados=[dict(nombre="ferreteria")])
            return r
        segundo=run(db,**args,ejecutar=True,ticket="simulado",fetch=detalle)
        self.assertEqual((segundo["consultas"],segundo["guardados"],segundo["coincidencias"]),(1,1,1))
        self.assertEqual(segundo["prioridades_reutilizadas"],1)
        tercero=run(db,**args)
        self.assertEqual((tercero["coincidencias"],tercero["evaluaciones_calculadas"]),(1,1))
        self.assertEqual(run(db,**args)["evaluaciones_reutilizadas"],1)
    def test_ruta_publica_no_se_utiliza(self):
        self.estado.write_bytes(b"no modificar")
        self.estado.chmod(0o644)
        r=self.comparacion()
        self.assertEqual(r["prioridades_reutilizadas"],0)
        self.assertEqual(self.estado.read_bytes(),b"no modificar")
    def test_prune_oportunidades_ausentes(self):
        self.comparacion()
        for db in (self.a,self.b):
            db.rows.pop()
        self.comparacion()
        datos=json.loads(gzip.decompress(self.estado.read_bytes()))
        self.assertEqual(len(datos["filas"]),1)
