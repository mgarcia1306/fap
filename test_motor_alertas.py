import unittest
from motor_alertas import detalle_minimo, huella, run

class FakeDB:
    def __init__(self):
        self.saved=[]
        self.raw={"datos_originales":{"codigo":"A"},"fecha_ultimo_cambio":"2026-11-29T12:00:00Z"}
    def request(self,table,params=None):
        if table=="oportunidades_clasificadas":
            return [{"id":i,"codigo":str(i),"titulo":"ferreteria","fecha_cierre":"2026-12-01"} for i in range(1,8)]
        if table=="oportunidades":
            return [self.raw]
        if table=="oportunidades_detalle":
            return [x for x in self.saved if str(x["oportunidad_id"])==params["oportunidad_id"][3:]]
        raise AssertionError(table)
    def upsert(self,table,records,conflict):
        self.saved.extend(records)

def response(ticket,codigo):
    return {"success":"OK","payload":{"codigo":codigo,"productos_solicitados":[{"codigo_producto":"123","cantidad":2}],"proveedores_cotizando":[{"correo":"privado"}]}}

class MotorTest(unittest.TestCase):
    def test_simulacion(self):
        db=FakeDB()
        r=run(db,fetch=lambda *a:self.fail("API llamada"))
        self.assertEqual(r["consultas"],0)
        self.assertEqual(r["pendientes"],7)
        self.assertFalse(db.saved)
    def test_limite_y_cache(self):
        db=FakeDB()
        self.assertEqual(run(db,ejecutar=True,ticket="fake",fetch=response)["guardados"],5)
        self.assertEqual(run(db,ejecutar=True,ticket="fake",fetch=response)["consultas"],2)
        self.assertEqual(run(db)["cache"],7)
    def test_error_detiene(self):
        db=FakeDB()
        def fail(*a): raise RuntimeError("504")
        r=run(db,ejecutar=True,ticket="fake",fetch=fail)
        self.assertEqual((r["consultas"],r["errores"]),(1,1))
    def test_minimizacion(self):
        self.assertNotIn("proveedores_cotizando",detalle_minimo(response("", "A"),"A"))
        self.assertEqual(huella({"a":1,"b":2}),huella({"b":2,"a":1}))
    def test_codigo_incorrecto(self):
        with self.assertRaises(ValueError):
            detalle_minimo(response("","A"),"B")

if __name__=="__main__":
    unittest.main()
