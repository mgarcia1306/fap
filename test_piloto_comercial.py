import tempfile
import unittest
from datetime import datetime,timezone
from pathlib import Path
from io import BytesIO
from openpyxl import load_workbook
from motor_alertas import run,candidatos
from perfiles_alertas import cargar_perfiles,proxima_entrega
from reporte_alertas import preparar_correo
from test_motor_alertas import FakeDB,response

class Piloto(unittest.TestCase):
    def test_materiales_los_rios(self):
        db=FakeDB()
        db.ids=[1]
        def detalle(ticket,codigo):
            r=response(ticket,codigo)
            r["payload"]["productos_solicitados"]=[{"codigo_producto":"30111601","nombre":"Cemento"}]
            return r
        with tempfile.TemporaryDirectory() as carpeta:
            archivo=Path(carpeta)/"clientes.csv"
            archivo.write_text("ID,ESTADO,PLAN_ACTIVO,REGION,COMPRAS_AGILES,UNSPSC\n"
                               "FICTICIA,ACTIVO,Premium,14,TRUE,3011\n",encoding="utf8")
            perfiles=cargar_perfiles(archivo)
            args=dict(perfiles=perfiles,persistir=True,ejecutar=True,ticket="simulado",fetch=detalle,
                      ahora=datetime(2026,11,30,14,tzinfo=timezone.utc))
            self.assertEqual(run(db,**args)["encoladas"],1)
            repetida=run(db,**args)
            self.assertEqual((repetida["consultas"],repetida["encoladas"]),(0,0))
            db.llamado="2"
            db.saved.clear()  # la vista oculta la caché de la versión anterior
            self.assertEqual(run(db,**args)["encoladas"],1)
            correo=preparar_correo("Materiales Los Ríos",candidatos(db,14))
            adjunto=next(correo.iter_attachments())
            libro=load_workbook(BytesIO(adjunto.get_payload(decode=True)))
            self.assertEqual(libro.active["E2"].value,2)
            self.assertIsNone(correo["To"])
    def test_planes(self):
        ahora=datetime(2026,11,30,15,tzinfo=timezone.utc)
        self.assertEqual(proxima_entrega("pro",ahora).hour,17)
        self.assertEqual(proxima_entrega("prueba",ahora).day,1)
        self.assertEqual(proxima_entrega("premium",ahora),ahora)

class PerfilesFormulario(unittest.TestCase):
    def test_formulario_actual(self):
        from io import StringIO
        from perfiles_alertas import leer_perfiles
        from matching_alertas import evaluar
        ficha=StringIO("RUT,ESTADO,PLAN,REGION,COBERTURA,PRODUCTOS_SERVICIOS,EXCLUSIONES,MONTO_MAX\n"
                       "11.111.111-1,activo,GRATUITO,13,[14],cemento,usado,300000\n")
        p,=leer_perfiles(ficha)
        self.assertEqual((p["id"],p["plan"],p["regiones"]),("111111111","prueba",[14]))
        o=dict(region_codigo=14,elegible_alerta=True,monto=240000,moneda="CLP")
        d=dict(productos_solicitados=[dict(nombre="Cemento Portland")])
        self.assertTrue(evaluar(p,o,d))
        self.assertFalse(evaluar(p,dict(o,monto=300001),d))
        self.assertFalse(evaluar(p,dict(o,moneda="USD"),d))
        self.assertFalse(evaluar(p,o,dict(d,descripcion="Usado")))
    def test_plantilla_y_adjunto(self):
        f=dict(codigo="FICTICIA",titulo="Cemento",region_codigo=14,fecha_cierre="2030-12-01",convocatoria=1)
        m=preparar_correo("<Prueba>",[f])
        html=m.get_body(preferencelist=("html",)).get_content()
        self.assertIn("&lt;Prueba&gt;",html)
        self.assertNotIn("{{",html)
        self.assertEqual({p["Content-ID"] for p in m.walk() if p["Content-ID"]},
                         {"<logo_header>","<faro_footer>"})
