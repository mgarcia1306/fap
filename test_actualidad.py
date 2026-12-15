"""El monitor de actualidad no avanza el cursor del recuperador histórico."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from monitor_supabase import (monitor_actualidad, RECENT_CURSOR,
    api_wallclock_chile_as_utc, RECENT_LOOKBACK, normalize, preparar_regiones, recuperar_regiones, iso)

NOW = datetime(2026, 11, 20, 22, 45, tzinfo=timezone.utc)

def compra(codigo, cambio, publicada):
    return {"codigo": codigo, "nombre": "Prueba",
            "institucion":{"region":5}, "convocatoria":{"estado_convocatoria":1},
            "estado": {"codigo": "publicada", "nombre": "Publicada"},
            "fechas": {"fecha_ultimo_cambio": cambio, "fecha_publicacion": publicada,
                       "fecha_cierre": "2026-12-24T17:00:00Z"}}

class FakeDB:
    def __init__(self):
        self.ingest = []
        self.cursors = []
        self.filas = {}
    def cursor(self,fuente):
        return self.cursors[-1][0] if self.cursors else None
    def upsert(self,table,filas,conflict):
        for f in filas:
            self.filas[f["fuente"]]=f.copy()
    def request(self,table,method="GET",params=None,data=None,prefer=None):
        if table=="sincronizaciones":
            if method=="PATCH":
                self.filas[params["fuente"][3:]].update(data)
                return [self.filas[params["fuente"][3:]].copy()]
            return [f.copy() for f in self.filas.values()]
        if table=="oportunidades":
            return []
        assert table=="rpc/faro_guardar_seleccion"
        self.ingest.extend(dict(p_registro=i["registro"]) for i in data["p_lote"])
        return len(data["p_lote"])
    def save_cursor(self, dt, count, fuente=None):
        self.cursors.append((dt,count,fuente))

class ActualidadTest(unittest.TestCase):
    def setUp(self):
        cobertura = patch("monitor_supabase.cargar_cobertura",return_value={5,13})
        self.cobertura = cobertura.start()
        self.addCleanup(cobertura.stop)

    def test_sin_margen_no_hay_consultas_ni_avance(self):
        from monitor_supabase import main
        with patch("sys.argv", ["monitor_supabase.py", "--modo", "actualidad"]), \
             patch.dict("os.environ", {"CHILECOMPRA_TICKET":"prueba","GITHUB_EVENT_NAME":"workflow_dispatch","SUPABASE_URL":"https://kqoxbbhazxlnqifzvfzh.supabase.co"}), \
             patch("monitor_supabase.Store") as db, patch("monitor_supabase.monitor_actualidad") as monitor:
            for margen in (False, None):
                db.return_value.request.return_value = margen
                with self.assertRaises(RuntimeError):
                    main()
            monitor.assert_not_called()
            db.return_value.save_cursor.assert_not_called()

    def test_normalizacion_anidada_conserva_huella(self):
        item = compra("NORMAL-1-COT26", "2026-11-20T19:30:00Z",
                      "2026-11-20 19:00")
        _, legacy = normalize(item)
        item["institucion"] = {"organismo_comprador": "Municipalidad", "region": 14}
        item["montos"] = {"monto_disponible": 450000, "moneda": "CLP"}
        record, digest = normalize(item)
        self.assertEqual(digest, legacy)
        self.assertEqual(record["organismo"], "Municipalidad")
        self.assertEqual(record["region_codigo"], 14)
        self.assertEqual(record["monto"], 450000)
        self.assertEqual(record["moneda"], "CLP")

    def test_estado_glosa_api_real(self):
        item = compra("GLS-1-COT26", "2026-11-20T19:30:00Z",
                      "2026-11-20 19:00")
        item["estado"] = {"glosa": "Publicada", "codigo": "publicada", "id_estado": 2}
        record, digest = normalize(item)
        self.assertEqual(record["estado_nombre"], "Publicada")
        self.assertEqual(record["estado_codigo"], "publicada")
        self.assertEqual(record["datos_originales"]["estado"]["id_estado"], 2)
        self.assertEqual(len(digest), 64)

    def test_estado_nombre_compatibilidad(self):
        item = compra("LEG-1-COT26", "2026-11-20T19:30:00Z",
                      "2026-11-20 19:00")
        self.assertEqual(normalize(item)[0]["estado_nombre"], "Publicada")
        item["estado"] = {"codigo": 3, "descripcion": "Cerrada"}
        self.assertEqual(normalize(item)[0]["estado_nombre"], "Cerrada")

    def test_estado_glosa_prioridad(self):
        item = compra("PRI-1-COT26", "2026-11-20T19:30:00Z",
                      "2026-11-20 19:00")
        item["estado"] = {"codigo": "publicada", "glosa": "Publicada",
                          "nombre": "Valor anterior"}
        self.assertEqual(normalize(item)[0]["estado_nombre"], "Publicada")

    def test_conversion_reloj_chile_verano_y_invierno(self):
        verano = datetime(2026, 11, 20, 21, 30, tzinfo=timezone.utc)
        invierno = datetime(2026, 7, 20, 21, 30, tzinfo=timezone.utc)
        self.assertEqual(api_wallclock_chile_as_utc(verano).isoformat(),
                         "2026-11-20T18:30:00+00:00")
        self.assertEqual(api_wallclock_chile_as_utc(invierno).isoformat(),
                         "2026-07-20T17:30:00+00:00")

    def test_error_faro_no_consulta_ni_avanza(self):
        db=FakeDB()
        self.cobertura.side_effect=RuntimeError("FARO no disponible")
        with patch("monitor_supabase.listar") as consulta,self.assertRaises(RuntimeError):
            monitor_actualidad(db,"ticket",NOW)
        consulta.assert_not_called()
        self.assertFalse(db.cursors or db.filas)

    def test_siete_dias_interrupcion_reanudacion_y_nueva_region(self):
        db=FakeDB()
        preparar_regiones(db,{5,13},NOW)
        inicio=NOW-timedelta(days=7)
        with patch("monitor_supabase.listar",side_effect=[[],RuntimeError("fallo")]) as consultar:
            with self.assertRaises(RuntimeError):
                recuperar_regiones(db,"ticket",NOW)
            self.assertEqual(consultar.call_args_list[0].args[1],inicio-timedelta(seconds=1))
        preparar_regiones(db,{5,13,14},NOW)
        self.assertEqual(db.filas["faro_region_14"]["ultimo_cambio_procesado_at"],iso(inicio))
        self.assertEqual(db.filas["faro_region_5"]["ultimo_cambio_procesado_at"],iso(inicio+timedelta(hours=1)))
        self.assertEqual(db.filas["faro_region_5"]["estado"],"pendiente")
        for f in db.filas.values():
            f["ultimo_cambio_procesado_at"]=iso(NOW-timedelta(minutes=15))
        self.cobertura.return_value=None
        with patch("monitor_supabase.listar",return_value=[]) as consulta:
            self.assertEqual(recuperar_regiones(db,"ticket",NOW),0)
            preparar_regiones(db,{5,13,14},NOW)
            self.assertEqual(recuperar_regiones(db,"ticket",NOW),0)
            consulta.assert_called_once()
        preparar_regiones(db,set(),NOW)
        self.assertIsNone(db.filas["faro_region_14"]["recuperar_hasta"])
        preparar_regiones(db,{14},NOW)
        self.assertEqual(db.filas["faro_region_14"]["estado"],"pendiente")

    def test_recuperacion_no_reintroduce_publicacion_tras_cambio_de_region(self):
        db=FakeDB()
        preparar_regiones(db,{5},NOW)
        anterior=compra("A", "2026-11-13T20:00:00Z", "2026-11-13 19:15")
        nueva=compra("A", "2026-11-13T20:10:00Z", "2026-11-13 19:15")
        nueva["institucion"]["region"]=14
        with patch("monitor_supabase.listar",return_value=[anterior,nueva]):
            recuperar_regiones(db,"ticket",NOW,max_chunks=1)
        self.assertEqual(db.ingest,[])

    def test_cursor_mas_solapamiento_para_ambas_fuentes(self):
        db=FakeDB()
        db.cursors=[(NOW-timedelta(minutes=15),0,RECENT_CURSOR)]
        with patch("monitor_supabase.fetch_publications",return_value=[]) as pub, \
             patch("monitor_supabase.fetch_changes",return_value=[]) as cambios:
            monitor_actualidad(db,"ticket",NOW)
        self.assertEqual(pub.call_args,cambios.call_args)
        self.assertEqual(pub.call_args.args[1],api_wallclock_chile_as_utc(NOW-timedelta(minutes=35)))
        self.assertEqual(db.cursors[-1][0],NOW)

    def test_brecha_larga_recuperacion_regional_y_cursor_futuro(self):
        db=FakeDB()
        inicio=NOW-timedelta(hours=4)
        preparar_regiones(db,{5,13},inicio)
        for fila in db.filas.values():
            fila.update(estado="correcto",ultimo_cambio_procesado_at=iso(inicio))
        db.cursors=[(inicio,0,RECENT_CURSOR)]
        with patch("monitor_supabase.listar",return_value=[]) as leer:
            monitor_actualidad(db,"ticket",NOW)
            self.assertEqual(leer.call_args_list[0].args[1],NOW-RECENT_LOOKBACK)
            self.assertEqual(leer.call_args_list[-1].args[2],NOW)
            self.assertEqual(db.cursors[-1][0],NOW)
        for fila in db.filas.values():
            self.assertEqual(fila["estado"],"pendiente")
            self.assertEqual(fila["ultimo_cambio_procesado_at"],iso(inicio))
            self.assertEqual(fila["recuperar_hasta"],iso(NOW))
        with patch("monitor_supabase.listar") as leer,self.assertRaises(RuntimeError):
            monitor_actualidad(db,"ticket",NOW-timedelta(minutes=1))
        leer.assert_not_called()

    def test_reanudar_tras_429_conserva_solo_tramos_completos(self):
        from chilecompra import PausaAPI
        db=FakeDB()
        anterior=NOW-timedelta(minutes=30)
        db.cursors=[(anterior,0,RECENT_CURSOR)]
        with patch("monitor_supabase.listar",side_effect=[[],PausaAPI("pausa")]) as leer, self.assertRaises(PausaAPI):
            monitor_actualidad(db,"ticket",NOW)
        hasta=anterior+timedelta(minutes=5)
        self.assertEqual(db.cursors[-1][0],hasta)
        self.assertEqual(leer.call_args_list[0].args[1:],(anterior-timedelta(minutes=20),hasta))
        self.assertEqual(leer.call_args_list[1].args[1],hasta-timedelta(seconds=1))
        with patch("monitor_supabase.listar",return_value=[]) as leer:
            monitor_actualidad(db,"ticket",NOW)
            self.assertEqual(leer.call_args_list[0].args[1],hasta-timedelta(minutes=20))
        self.assertEqual(db.cursors[-1][0],NOW)

    def test_reanudacion_no_abre_dos_listados_para_ocho_segundos(self):
        db=FakeDB()
        anterior=NOW-timedelta(minutes=20,seconds=8)
        db.cursors=[(anterior,0,RECENT_CURSOR)]
        with patch("monitor_supabase.listar",return_value=[]) as leer:
            monitor_actualidad(db,"ticket",NOW)
        self.assertEqual(leer.call_count,2)
        primero,ultimo=[llamada.args for llamada in leer.call_args_list]
        self.assertEqual(primero[1],anterior-timedelta(minutes=20))
        self.assertEqual(ultimo[1],primero[2]-timedelta(seconds=1))
        self.assertEqual(ultimo[2],NOW)
        self.assertEqual(db.cursors[-1][0],NOW)

    def test_429_en_cambios_no_confirma_publicacion_ni_cursor(self):
        from chilecompra import PausaAPI
        db=FakeDB()
        dato=compra("NOT-1", "2026-11-20T19:30:00Z","2026-11-20 19:00")
        with patch("monitor_supabase.fetch_publications",return_value=[dato]), \
             patch("monitor_supabase.fetch_changes",side_effect=PausaAPI("pausa")),self.assertRaises(PausaAPI):
            monitor_actualidad(db,"ticket",NOW)
        self.assertFalse(db.cursors or db.ingest or db.filas)

    def test_ventana_actual_y_cursor_independiente(self):
        db=FakeDB()
        data=[compra("AAA-1-COT26","2026-11-20T19:20:00Z","2026-11-20T19:15:00Z")]
        with patch("monitor_supabase.fetch_publications",return_value=[]) as publications, \
             patch("monitor_supabase.fetch_changes",return_value=data) as fetch:
            n=monitor_actualidad(db,"ticket",NOW)
        self.assertEqual(n,1)
        self.assertEqual(fetch.call_args.args[1],api_wallclock_chile_as_utc(NOW-RECENT_LOOKBACK))
        self.assertEqual(fetch.call_args.args[2],api_wallclock_chile_as_utc(NOW))
        self.assertEqual(db.cursors,[(NOW,1,RECENT_CURSOR)])

    def test_conserva_la_modificacion_mas_reciente(self):
        db=FakeDB()
        old=compra("AAA-1-COT26","2026-11-20T19:00:00Z","2026-11-20T18:55:00Z")
        new=compra("AAA-1-COT26","2026-11-20T19:30:00Z","2026-11-20T18:55:00Z")
        with patch("monitor_supabase.fetch_publications",return_value=[]), \
             patch("monitor_supabase.fetch_changes",return_value=[new,old]):
            n=monitor_actualidad(db,"ticket",NOW)
        self.assertEqual(n,1)
        self.assertEqual([e["p_registro"]["fecha_ultimo_cambio"] for e in db.ingest],
                         ["2026-11-20T19:30:00Z"])

    def test_error_no_mueve_cursor(self):
        db=FakeDB()
        with patch("monitor_supabase.fetch_publications",return_value=[]), \
             patch("monitor_supabase.fetch_changes",side_effect=RuntimeError("504")):
            with self.assertRaises(RuntimeError):
                monitor_actualidad(db,"ticket",NOW)
        self.assertEqual(db.cursors,[])


    def test_publicacion_nueva_sin_cambio_se_guarda(self):
        db = FakeDB()
        item = compra("NUEVA-1-COT26",
                      "2026-11-20T19:30:00Z", "2026-11-20T19:30:00Z")
        with patch("monitor_supabase.fetch_publications", return_value=[item]) as pubs, \
             patch("monitor_supabase.fetch_changes", return_value=[]) as changes:
            n = monitor_actualidad(db, "ticket", NOW)
        self.assertEqual(n, 1)
        self.assertEqual(db.ingest[0]["p_registro"]["codigo"], "NUEVA-1-COT26")
        self.assertEqual(db.cursors, [(NOW, 1, RECENT_CURSOR)])
        pubs.assert_called_once_with("ticket", api_wallclock_chile_as_utc(NOW-RECENT_LOOKBACK), api_wallclock_chile_as_utc(NOW))
        changes.assert_called_once_with("ticket", api_wallclock_chile_as_utc(NOW-RECENT_LOOKBACK), api_wallclock_chile_as_utc(NOW))

    def test_ambas_fuentes_deduplicadas_y_prevalece_cambio_reciente(self):
        db = FakeDB()
        pub = compra("A-1-COT26",
                     "2026-11-20T19:00:00Z", "2026-11-20T19:00:00Z")
        mod = compra("A-1-COT26",
                     "2026-11-20T19:30:00Z", "2026-11-20T19:00:00Z")
        other = compra("B-1-COT26",
                       "2026-11-20T19:31:00Z", "2026-11-20T19:31:00Z")
        with patch("monitor_supabase.fetch_publications", return_value=[pub, other]), \
             patch("monitor_supabase.fetch_changes", return_value=[mod]):
            n = monitor_actualidad(db, "ticket", NOW)
        self.assertEqual(n, 2)
        self.assertEqual([e["p_registro"]["codigo"] for e in db.ingest],
                         ["A-1-COT26", "B-1-COT26"])
        self.assertEqual(db.ingest[0]["p_registro"]["fecha_ultimo_cambio"],
                         "2026-11-20T19:30:00Z")

    def test_variantes_misma_hora_y_reintento_entre_listados(self):
        db = FakeDB()
        item = compra("VAR-1-COT26", "2026-11-20T19:30:00Z", "2026-11-20 19:00")
        primera = dict(item, convocatoria={"estado_convocatoria": 1})
        segunda = dict(item, convocatoria={"estado_convocatoria": 2})
        with patch("monitor_supabase.fetch_publications", return_value=[primera]), \
             patch("monitor_supabase.fetch_changes", return_value=[primera, segunda, segunda]):
            self.assertEqual(monitor_actualidad(db, "ticket", NOW), 0)
        self.assertEqual(db.ingest,[])
        self.assertEqual(db.cursors,[(NOW,0,RECENT_CURSOR)])

    def test_error_publicaciones_no_guarda_cursor_ni_llama_cambios(self):
        db = FakeDB()
        with patch("monitor_supabase.fetch_publications",
                   side_effect=RuntimeError("publicaciones 504")), \
             patch("monitor_supabase.fetch_changes") as changes:
            with self.assertRaisesRegex(RuntimeError, "publicaciones 504"):
                monitor_actualidad(db, "ticket", NOW)
        self.assertEqual(db.cursors, [])
        changes.assert_not_called()

    def test_error_modificaciones_no_guarda_publicaciones_ni_cursor(self):
        db = FakeDB()
        item = compra("NUEVA-1-COT26",
                      "2026-11-20T19:30:00Z", "2026-11-20T19:30:00Z")
        with patch("monitor_supabase.fetch_publications", return_value=[item]), \
             patch("monitor_supabase.fetch_changes",
                   side_effect=RuntimeError("cambios 504")):
            with self.assertRaisesRegex(RuntimeError, "cambios 504"):
                monitor_actualidad(db, "ticket", NOW)
        self.assertEqual(db.cursors, [])
        self.assertEqual(db.ingest, [])



class PersistenciaRetryTests(unittest.TestCase):
    """Pruebas aisladas: no consultan ChileCompra ni escriben en Supabase."""

    def setUp(self):
        cobertura = patch("monitor_supabase.cargar_cobertura",return_value={5,13})
        self.cobertura = cobertura.start()
        self.addCleanup(cobertura.stop)

    @staticmethod
    def error_http(code):
        from io import BytesIO
        from urllib.error import HTTPError
        return HTTPError("https://ejemplo.test/rest/v1/rpc/faro_guardar_oportunidad",
                         code, "simulado", {}, BytesIO(b"error simulado"))

    def test_http_522_reintenta_y_recupera(self):
        from unittest.mock import MagicMock
        from monitor_supabase import http_json
        respuesta = MagicMock()
        respuesta.__enter__.return_value.read.return_value = b"123"
        with patch("monitor_supabase.urlopen",
                   side_effect=[self.error_http(522), respuesta]) as abrir, \
             patch("monitor_supabase.time.sleep") as esperar:
            self.assertEqual(http_json("https://ejemplo.test"), 123)
        self.assertEqual(abrir.call_count, 2)
        esperar.assert_called_once()

    def test_http_522_agota_reintentos(self):
        from monitor_supabase import http_json, MAX_ATTEMPTS
        with patch("monitor_supabase.urlopen",
                   side_effect=[self.error_http(522) for _ in range(MAX_ATTEMPTS)]) as abrir, \
             patch("monitor_supabase.time.sleep") as esperar:
            with self.assertRaisesRegex(RuntimeError, "HTTP 522"):
                http_json("https://ejemplo.test")
        self.assertEqual(abrir.call_count, MAX_ATTEMPTS)
        self.assertEqual(esperar.call_count, MAX_ATTEMPTS - 1)

    def test_http_400_no_reintenta(self):
        from monitor_supabase import http_json
        with patch("monitor_supabase.urlopen",
                   side_effect=self.error_http(400)) as abrir, \
             patch("monitor_supabase.time.sleep") as esperar:
            with self.assertRaisesRegex(RuntimeError, "HTTP 400"):
                http_json("https://ejemplo.test")
        abrir.assert_called_once()
        esperar.assert_not_called()

    def test_lote_fallido_no_avanza_cursor(self):
        class FallaSegundaCompra(FakeDB):
            def request(self,table,method="GET",**kwargs):
                if table=="rpc/faro_guardar_seleccion":
                    raise RuntimeError("HTTP 522 simulado")
                return super().request(table,method,**kwargs)

        db = FallaSegundaCompra()
        items = [
            compra("OK-1-COT26", "2026-11-20T19:30:00Z", "2026-11-20 19:00"),
            compra("FALLA-2-COT26", "2026-11-20T19:31:00Z", "2026-11-20 19:00"),
            compra("PEND-3-COT26", "2026-11-20T19:32:00Z", "2026-11-20 19:00"),
        ]
        with patch("monitor_supabase.fetch_publications", return_value=items), \
             patch("monitor_supabase.fetch_changes", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "HTTP 522"):
                monitor_actualidad(db, "ticket", NOW)
        self.assertEqual([x["p_registro"]["codigo"] for x in db.ingest],
                         [])
        self.assertEqual(db.cursors, [])


class SeleccionComercialTests(unittest.TestCase):
    def seleccionar(self, items, regiones, existentes=()):
        from monitor_supabase import seleccionar_versiones_comerciales
        return seleccionar_versiones_comerciales(items, regiones, existentes, datetime(2026,12,14,tzinfo=timezone.utc))

    def ficha(self, codigo, region, estado="publicada", cambio="2026-12-13T20:00:00Z"):
        item = compra(codigo, cambio, "2026-11-01T12:00:00Z")
        item["institucion"] = {"region": region}
        item["estado"] = {"codigo": estado}
        return item

    def test_cobertura_y_reapertura_anterior_al_piloto(self):
        a, b = self.ficha("A", 5), self.ficha("B", 14)
        self.assertEqual(set(self.seleccionar([a,b], {5})), {"A"})
        self.assertEqual(set(self.seleccionar([a,b], None)), {"A","B"})
        self.assertEqual(self.seleccionar([a,b], set()), {})

    def test_segundo_llamado_vencido_o_incoherente(self):
        f=self.ficha("A",13)
        f["convocatoria"]["estado_convocatoria"]=2
        f["fechas"]["fecha_cierre_segundo_llamado"]="2026-12-24T17:00:42Z"
        self.assertIn("A",self.seleccionar([f],{13}))
        f["fechas"]["fecha_cierre"]="2026-12-13 10:00"
        self.assertFalse(self.seleccionar([f],{13}))
        self.assertEqual(self.seleccionar([f],set(),{"A"})["A"][0]["estado_codigo"],"en_revision")

    def test_cierre_solo_si_existe(self):
        a, b = self.ficha("A", 5, "cerrada"), self.ficha("B", 14, "cancelada")
        self.assertEqual(set(self.seleccionar([a,b], {5}, {"B"})), {"B"})

    def test_ultima_version_y_empate_conservador(self):
        a = self.ficha("A", 5)
        b = self.ficha("A", 5, "cerrada")
        self.assertEqual(self.seleccionar([a,b], {5}), {})
        self.assertEqual(self.seleccionar([b,a], {5}), {})
        c = self.ficha("A", 5, cambio="2026-12-13T21:00:00Z")
        self.assertEqual(set(self.seleccionar([c,b,a], {5})), {"A"})


class CoberturaActivaTests(unittest.TestCase):
    def test_union_y_paginacion(self):
        from perfiles_alertas import cargar_cobertura
        paginas = iter([[{"rut_empresa":"A","cobertura_tipo":"REGIONAL","cobertura":[5,13]}],
                        [{"rut_empresa":"B","cobertura_tipo":"REGIONAL","cobertura":[13,14]}], []])
        self.assertEqual(cargar_cobertura(lambda _: next(paginas)), {5,13,14})

    def test_nacional_y_vacia(self):
        from perfiles_alertas import cargar_cobertura
        paginas = iter([[{"rut_empresa":"A","cobertura_tipo":"NACIONAL","cobertura":[]}], []])
        self.assertIsNone(cargar_cobertura(lambda _: next(paginas)))
        self.assertEqual(cargar_cobertura(lambda _: []), set())

    def test_error_no_es_cobertura_vacia(self):
        from perfiles_alertas import cargar_cobertura
        with self.assertRaises(RuntimeError):
            cargar_cobertura(lambda _: (_ for _ in ()).throw(RuntimeError("HTTP 503")))
        with self.assertRaises(ValueError):
            cargar_cobertura(lambda _: [{"rut_empresa":"A","cobertura_tipo":"REGIONAL","cobertura":[99]}])


if __name__=="__main__":
    unittest.main()
