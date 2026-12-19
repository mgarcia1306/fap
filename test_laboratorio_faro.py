import json
import http.client
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from laboratorio_faro import (catalogo_local, LabInputError, Laboratory, demo_rows, analyze,
                               create_profile, fetch_snapshot, explain)
from admin_faro import make_server, read_table, RADAR, FARO, demo_data
import motor_alertas

NOW=datetime(2026,12,18,17,tzinfo=timezone.utc)
CONF=dict(rubros=["ferreteria"],productos=["pernos"],exclusiones=["usados"],regiones=[14],
          alternativas=["material de fijación","insumos para obras menores"])
# El catálogo real se valida aparte, sin duplicarlo; este fixture reproduce
# el contrato mínimo para ejecutar pruebas incluso sin faro-web al lado.
from perfiles_alertas import construir_catalogo
CAT=construir_catalogo(json.dumps({"grupos":[{"rubros":[{"id":"ferreteria","nombre":"Ferretería",
    "categorias_onu":["31161600","31201500"],"productos_onu":[],
    "equivalencias":["artículos de ferretería"],"senales_busqueda":["pernería y fijaciones","insumos de ferretería"]}]}]}))

class TestLaboratorio(unittest.TestCase):
    def result(self,config=None):
        return analyze(demo_rows(NOW),config or CONF,CAT,NOW,demo=True)
    def test_partition_counts(self):
        r=self.result()
        self.assertEqual(sum(r["conteos"].values()),r["total"])
        self.assertEqual(len(r["resultados"]),r["total"])
        self.assertEqual(r["conteos"]["coincidencia"],2)
        self.assertEqual(r["comparacion"]["nuevas_priorizadas"],2)
        self.assertEqual(r["comparacion"]["cache_sin_titulo"],1)
    def test_motor_parity(self):
        profile,_,_=create_profile(CONF,CAT,NOW)
        with patch.object(motor_alertas,"candidatos",return_value=demo_rows(NOW)):
            m=motor_alertas.run(Mock(request=Mock(side_effect=AssertionError("Escritura/lectura no permitida"))),
                               perfiles=[profile],ejecutar=False,persistir=False,ahora=NOW,inmediato=True)
        r=self.result()
        self.assertEqual(m["coincidencias"],r["conteos"]["coincidencia"])
        self.assertEqual(m["sin_senal"],r["conteos"]["sin_senal"])
        self.assertEqual(m["consultas"],0);self.assertEqual(m["encoladas"],0)
    def test_compare_only_changes_title_priority(self):
        p,v,_=create_profile(CONF,CAT,NOW)
        self.assertEqual({k:x for k,x in p.items() if k!="senales_rubro"},{k:x for k,x in v.items() if k!="senales_rubro"})
        r=self.result()
        self.assertEqual(r["comparacion"]["coincidencias_antes"],r["comparacion"]["coincidencias_despues"])
        self.assertEqual(r["comparacion"]["sin_senal_antes"]-r["comparacion"]["sin_senal_despues"],2)
        for row in r["resultados"]:
            if row["recuperada"]:
                self.assertEqual((row["antes"]["estado"],row["despues"]["estado"]),("sin_senal","pendiente_detalle"))
                self.assertFalse(row["antes"]["detalle"])
    def test_exclusions_region_amount_and_close(self):
        r=self.result(dict(CONF,monto_max=200000))
        by={x["codigo"]:x for x in r["resultados"]}
        self.assertEqual(by["DEMO-008"]["antes"]["estado"],"descartada")
        self.assertIn("Sin exclusiones en título",[x["label"] for x in by["DEMO-008"]["antes"]["checks"] if not x["ok"]])
        self.assertEqual(by["DEMO-009"]["antes"]["estado"],"descartada")
        self.assertEqual(by["DEMO-004"]["antes"]["estado"],"descartada")
        self.assertEqual(by["DEMO-023"]["antes"]["estado"],"descartada")
        self.assertEqual(by["DEMO-001"]["antes"]["estado"],"coincidencia")
    def test_audit_is_deterministic_and_no_false_negative_claim(self):
        r=self.result()
        r2=analyze(list(reversed(demo_rows(NOW))),CONF,CAT,NOW,demo=True)
        self.assertEqual(r["muestra"],r2["muestra"])
        self.assertLessEqual(len(r["muestra"]),30)
        for x in r["muestra"]:
            if x["grupo_muestra"]=="cache":self.assertTrue(x["antes"]["detalle"])
            else:self.assertFalse(x["antes"]["detalle"])
    def test_bad_inputs(self):
        for invalid in [dict(CONF,regiones=[17]),dict(CONF,regiones=[True]),dict(CONF,monto_min=500,monto_max=20),
                        dict(CONF,productos=[]),dict(CONF,alternativas=["x"*121]),dict(CONF,refresh="true"),
                        dict(CONF,productos=[3]),dict(CONF,contacto="never"),dict(CONF,monto_min=-1)]:
            with self.subTest(invalid=invalid):
                with self.assertRaises(LabInputError):create_profile(invalid,CAT,NOW)
    def test_evidence_phrases_are_candidates_only(self):
        r=self.result()
        suggestion=next(x for x in r["sugerencias"] if x["termino"]=="anclajes industriales")
        self.assertEqual((suggestion["cache_compatibles"],suggestion["sin_detalle_sin_senal"]),(1,1))
        self.assertNotIn("anclajes industriales",r["alternativas"])
        r2=self.result(dict(CONF,alternativas=CONF["alternativas"]+["anclajes industriales"]))
        self.assertEqual(r2["comparacion"]["nuevas_priorizadas"],3)
        self.assertEqual(r2["comparacion"]["coincidencias_antes"],r2["comparacion"]["coincidencias_despues"])
    def test_coverage_absence_not_no_demand(self):
        r=self.result(dict(CONF,regiones=[14,12]))
        self.assertEqual(r["regiones_sin_filas"],[12])
        self.assertIn(14,r["regiones_muestra"])
    def test_empty_detail_and_missing_not_equivalent(self):
        r=self.result()
        by={x["codigo"]:x for x in r["resultados"]}
        self.assertEqual(by["DEMO-020"]["antes"]["estado"],"detalle_vacio")
        self.assertEqual(by["DEMO-005"]["antes"]["estado"],"sin_senal")
    def test_same_line_category_contract(self):
        p,_,_=create_profile(CONF,CAT,NOW)
        row=demo_rows(NOW)[0]
        row["productos_solicitados"]=[dict(nombre_producto="Pernos",codigo_producto="99999999"),dict(nombre_producto="Cinta",codigo_producto="31201501")]
        self.assertEqual(explain(p,row,NOW)["estado"],"no_coincide")
    def test_catalog_check(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"bad.json";p.write_text("{}")
            with self.assertRaisesRegex(LabInputError,"no coincide"):catalogo_local(p)
            with self.assertRaises(LabInputError):catalogo_local(p.with_name("absent.json"))
    def test_snapshot_limit_and_pagination(self):
        calls=[]
        rows=demo_rows(NOW)
        def reader(url,key,table,params):
            calls.append((url,key,table,params))
            first=int(params["id"][3:]);return [r for r in rows if r["id"]>first][:params["limit"]]
        selected,limited,_,_=fetch_snapshot(reader,RADAR,"radar",cap=5,clock=lambda:NOW)
        self.assertTrue(limited);self.assertEqual(len(selected),5)
        self.assertEqual([x[2] for x in calls],["faro_candidatos","faro_candidatos"])
        self.assertEqual(calls[1][3]["id"],"gt.5")
        repeated=lambda *a: [{"id":1},{"id":1}]
        with self.assertRaises(RuntimeError):fetch_snapshot(repeated,RADAR,"radar",cap=3)
    def test_lab_caches_same_snapshot_and_refreshes(self):
        reader=Mock(return_value=demo_rows(NOW))
        lab=Laboratory(real=True,reader=reader,url=RADAR,key_provider=lambda:"radar")
        lab._catalog=(CAT,[],"fixture")
        lab.run(CONF);lab.run(CONF);self.assertEqual(reader.call_count,1)
        lab.run(dict(CONF,refresh=True));self.assertEqual(reader.call_count,2)
        with self.assertRaises(LabInputError):lab.run(dict(CONF,regiones=[20]))
        self.assertEqual(reader.call_count,2)
    def test_demo_never_reads_database(self):
        reader=Mock(side_effect=AssertionError("GET no previsto"))
        lab=Laboratory(real=False,reader=reader,url=RADAR,key_provider=Mock(side_effect=AssertionError()))
        lab._catalog=(CAT,[],"fixture");lab.run(CONF);reader.assert_not_called()
    def test_http_lab_private_origin_and_input(self):
        lab=Laboratory(real=False,reader=Mock(),url=RADAR,key_provider=Mock());lab._catalog=(CAT,[],"fixture")
        server=make_server(0,True,loader=lambda:demo_data(NOW),lab=lab)
        th=Thread(target=server.serve_forever,daemon=True);th.start()
        origin="http://"+server.host
        def req(method,path,body=None,headers=None):
            c=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=5)
            c.request(method,path,body,headers or {});r=c.getresponse();out=(r.status,dict(r.getheaders()),r.read());c.close();return out
        try:
            self.assertEqual(req("GET","/api/laboratorio/catalogo")[0],401)
            self.assertEqual(req("POST","/api/laboratorio/simular",json.dumps(CONF),{"Origin":origin,"Content-Type":"application/json"})[0],401)
            s,h,_=req("POST","/login",urlencode({"password":server.password}),{"Origin":origin})
            self.assertEqual(s,303);cookie=h["Set-Cookie"].split(";")[0]
            headers={"Origin":origin,"Content-Type":"application/json","Cookie":cookie}
            self.assertEqual(req("GET","/laboratorio.js",headers={"Cookie":cookie})[0],200)
            self.assertEqual(req("POST","/api/laboratorio/simular",json.dumps(CONF),dict(headers,Origin="https://external.invalid"))[0],403)
            status,hs,body=req("POST","/api/laboratorio/simular",json.dumps(CONF),headers)
            self.assertEqual(status,200);self.assertIn("conteos",json.loads(body));self.assertEqual(hs["Cache-Control"],"no-store")
            self.assertEqual(req("POST","/api/laboratorio/simular",json.dumps(dict(CONF,regiones=[20])),headers)[0],400)
        finally:server.shutdown();server.server_close();th.join(timeout=1)

if __name__=="__main__":unittest.main()
