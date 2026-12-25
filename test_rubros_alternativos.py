import json
import os
import tempfile
from pathlib import Path
import unittest
from datetime import datetime, timezone, time
from unittest.mock import patch
from perfiles_alertas import construir_catalogo, aplicar_catalogo, perfil_comercial
from perfiles_alertas import catalogo_faro, CATALOGO_LOCAL, CATALOGO_SHA256
from matching_alertas import prioridad, evaluar
from motor_alertas import run

AHORA = datetime(2026,12,18,12,tzinfo=timezone.utc)
MAPA = {"grupos":[{"rubros":[
    {"id":"insumos-medicos","nombre":"Insumos médicos","categorias_onu":["42132200"],"productos_onu":[],
     "equivalencias":["insumos clínicos"],"senales_busqueda":["primeros auxilios"]},
    {"id":"ferreteria","nombre":"Ferretería","categorias_onu":["31161500"],"productos_onu":[],
     "equivalencias":["artículos de ferretería"],"senales_busqueda":["pernería y fijaciones"]}
]}]}

def perfil(rubros=["Insumos médicos"],productos=["guantes de latex"],**kw):
    fila = dict(rut_empresa="SIMULADO",estado="activo",acepta_alertas=True,acepta_terminos=True,
                fecha_inicio="2026-12-01T00:00:00Z",fecha_fin=None,plan="premium",
                cobertura_tipo="REGIONAL",cobertura=[13],rubros_macro=rubros,productos_estrella=productos,
                exclusiones=["veterinaria"],monto_max=5000000,horarios_entrega=None)
    fila.update(kw)
    return aplicar_catalogo(perfil_comercial(fila,AHORA,{"premium":None}),
                            construir_catalogo(json.dumps(MAPA)))

def oportunidad(titulo="Adquisición de insumos clínicos",**kw):
    return dict(id=1,codigo="SIM",titulo=titulo,region_codigo=13,elegible_alerta=True,
                convocatoria="1",fecha_cierre="2026-12-20T12:00:00Z",monto=100000,moneda="CLP",
                productos_solicitados=None,**kw)

class CatalogoLocalTest(unittest.TestCase):
    def setUp(self):
        catalogo_faro.cache_clear()
        self.addCleanup(catalogo_faro.cache_clear)

    def test_carga_real_sin_red_y_misma_logica(self):
        import hashlib
        datos = CATALOGO_LOCAL.read_bytes()
        self.assertEqual(hashlib.sha256(datos).hexdigest(), CATALOGO_SHA256)
        esperado = construir_catalogo(datos)
        with patch("urllib.request.urlopen", side_effect=AssertionError("No usar red")), \
             patch("socket.create_connection", side_effect=AssertionError("No usar red")):
            catalogo = catalogo_faro()
        self.assertTrue(catalogo)
        self.assertEqual(catalogo, esperado)
        self.assertEqual(catalogo.senales, esperado.senales)
        self.assertIs(catalogo_faro(), catalogo)

    def test_independiente_del_directorio_de_trabajo(self):
        anterior = os.getcwd()
        with tempfile.TemporaryDirectory() as directorio:
            try:
                os.chdir(directorio)
                self.assertTrue(catalogo_faro())
            finally:
                os.chdir(anterior)

    def test_falta_archivo_falla_sin_descargar(self):
        with tempfile.TemporaryDirectory() as directorio:
            ruta = Path(directorio) / "faltante.json"
            with patch("perfiles_alertas.CATALOGO_LOCAL", ruta), \
                 patch("urllib.request.urlopen", side_effect=AssertionError("No usar red")):
                with self.assertRaisesRegex(ValueError, "No se pudo leer"):
                    catalogo_faro()

    def test_archivo_alterado_no_se_usa(self):
        with tempfile.TemporaryDirectory() as directorio:
            ruta = Path(directorio) / "alterado.json"
            ruta.write_bytes(CATALOGO_LOCAL.read_bytes() + b" ")
            with patch("perfiles_alertas.CATALOGO_LOCAL", ruta):
                with self.assertRaisesRegex(ValueError, "sin verificar"):
                    catalogo_faro()

    def test_archivo_demasiado_grande_no_se_usa(self):
        with tempfile.TemporaryDirectory() as directorio:
            ruta = Path(directorio) / "grande.json"
            ruta.write_bytes(b" " * 100001)
            with patch("perfiles_alertas.CATALOGO_LOCAL", ruta):
                with self.assertRaisesRegex(ValueError, "sin verificar"):
                    catalogo_faro()


class RubrosAlternativosTest(unittest.TestCase):
    def test_prioridad_baja_y_match_final_inalterado(self):
        p=perfil()
        o=oportunidad()
        self.assertEqual(prioridad(p,o),1)
        self.assertFalse(evaluar(p,o,{"productos_solicitados":[{"nombre":"Mascarilla","codigo_producto":"42132201"}]}))
        self.assertTrue(evaluar(p,o,{"productos_solicitados":[{"nombre":"Guantes de latex","codigo_producto":"42132201"}]}))
        self.assertFalse(evaluar(p,o,{"productos_solicitados":[{"nombre":"Guantes de latex","codigo_producto":"31161501"}]}))
        self.assertEqual(prioridad(p,oportunidad("Insumos médicos")),3)
        self.assertEqual(prioridad(p,oportunidad("Guantes de latex")),4)

    def test_exclusiones_monto_region(self):
        p=perfil()
        for o in (dict(oportunidad(),region_codigo=5),dict(oportunidad(),monto=5000001),
                  dict(oportunidad(),moneda="USD"),oportunidad("Insumos clínicos veterinaria")):
            self.assertEqual(prioridad(p,o),-1)

    def test_otro_rubro_legacy_y_codigo_explicito(self):
        p=perfil(["ferreteria"],["perno"])
        self.assertEqual(prioridad(p,oportunidad("Pernería y fijaciones")),1)
        self.assertEqual(prioridad(p,oportunidad("Insumos clínicos")),0)
        p=perfil(["421322"],["42132201"])
        self.assertEqual(prioridad(p,oportunidad("Solicitud genérica")),1)

    def test_v3_sin_nuevos_campos(self):
        v3={"grupos":[{"rubros":[{"id":"x","nombre":"X","categorias_onu":["42132200"],"productos_onu":[]}]}]}
        c=construir_catalogo(json.dumps(v3))
        self.assertEqual(c["x"],{"421322"})
        self.assertEqual(c.senales["x"],())

    def test_texto_original_no_autoconfirma(self):
        p=perfil(["insumos clínicos"])
        self.assertFalse(p["categorias"])
        self.assertEqual(p["senales_rubro"],())
        p=perfil(["Artículos hospitalarios","Insumos médicos"])
        self.assertEqual(p["categorias"],{"421322"})
        self.assertEqual(prioridad(p,oportunidad()),1)

    def test_run_en_simulacion_no_escribe_ni_consulta_api(self):
        class SoloLectura:
            def request(self,*a,**k): raise AssertionError("No debe escribir o llamar servicios")
        p=perfil()
        o=oportunidad()
        with patch("motor_alertas.candidatos",return_value=[o]):
            r=run(SoloLectura(),perfiles=[p],ahora=AHORA,persistir=False,ejecutar=False,
                  fetch=lambda *args: self.fail("API llamada"))
        self.assertEqual((r["sin_senal"],r["pendientes"],r["encoladas"],r["consultas"]),(0,1,0,0))

if __name__=="__main__": unittest.main()
