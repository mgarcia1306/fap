import unittest
from motor_alertas import detalle_minimo, huella, run

class FakeDB:
    def __init__(self):
        self.saved=[]
        self.llamado="1"
        self.alertas=set()
        self.ids=range(1,8)
    def request(self,table,method="GET",params=None,data=None):
        if table=="faro_candidatos":
            rows=[]
            for i in self.ids:
                cache=next((x for x in self.saved if x["oportunidad_id"]==i),{})
                rows.append(dict(id=i,codigo=str(i),titulo="ferreteria",fecha_cierre="2030-12-01T12:00:00Z",
                                 fecha_ultimo_cambio="2026-11-29T12:00:00Z",version=self.llamado,
                                 convocatoria=self.llamado,elegible_alerta=True,region_codigo=14,
                                 productos_solicitados=cache.get("productos_solicitados")))
            return rows
        if table=="rpc/faro_api_tomar":
            return {"turno":"prueba"}
        if table=="rpc/faro_api_cerrar":
            return {"esperar":120,"hasta":"2026-12-15T20:02:00Z"}
        if table=="rpc/faro_guardar_detalle":
            self.saved.append(dict(data["p_detalle"],oportunidad_id=data["p_id"]))
            return True
        if table=="rpc/faro_encolar":
            key=data["p_cliente"],data["p_id"],data["p_llamado"]
            anterior=len(self.alertas)
            self.alertas.add(key)
            return len(self.alertas)>anterior
        raise AssertionError(table)
    def upsert(self,table,records,conflict):
        self.saved.extend(records)

def response(ticket,codigo):
    return {"success":"OK","payload":{"codigo":codigo,"productos_solicitados":[{"codigo_producto":"123","cantidad":2}],"proveedores_cotizando":[{"correo":"privado"}]}}

class MotorTest(unittest.TestCase):
    def test_turnos_de_detalle(self):
        from datetime import datetime, timezone
        from motor_alertas import alternar_regiones
        filas = [{"region_codigo":r} for r in [5]*20+[13]*20]
        for minuto in (0, 15):
            turno = datetime(2026,12,9,0,minuto,tzinfo=timezone.utc)
            regiones = [f["region_codigo"] for f in alternar_regiones(filas, turno)]
            self.assertEqual(set(regiones[:2]), {5,13})
            self.assertLessEqual(abs(regiones[:5].count(5)-regiones[:5].count(13)),1)

    def test_union_de_coberturas(self):
        from motor_alertas import candidatos
        from unittest.mock import Mock
        db = Mock()
        db.request.return_value = []
        perfiles = [dict(activo=True, regiones=[5, 13]), dict(activo=True, regiones=[13, 8])]
        candidatos(db, perfiles=perfiles)
        self.assertEqual(db.request.call_args.kwargs["params"]["region_codigo"], "in.(5,8,13)")
        perfiles.append(dict(activo=True, regiones=[]))
        candidatos(db, perfiles=perfiles)
        self.assertNotIn("region_codigo", db.request.call_args.kwargs["params"])
        db.reset_mock()
        candidatos(db, region=2, perfiles=perfiles[:2])
        db.request.assert_not_called()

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

    def test_orden_compra_detalle_v2_y_compatibilidad(self):
        item = response("", "A")
        item["payload"]["id_orden_compra"] = 11
        self.assertEqual(detalle_minimo(item, "A")["id_orden_compra"], 11)
        item["payload"]["orden_compra"] = {"id_orden_compra": "22"}
        self.assertEqual(detalle_minimo(item, "A")["id_orden_compra"], 22)
        for valor in (None, {}, {"id_orden_compra": 0}, {"id_orden_compra": "pendiente"}):
            item["payload"]["orden_compra"] = valor
            self.assertIsNone(detalle_minimo(item, "A")["id_orden_compra"])


class DetallesLimitados(unittest.TestCase):
    def test_429_en_detalle_consume_un_cupo_y_preserva_cache(self):
        from unittest.mock import Mock,patch
        from urllib.error import HTTPError
        db=FakeDB()
        db.saved=[dict(oportunidad_id=2,productos_solicitados=[{"nombre":"Cemento"}])]
        fetch=Mock(side_effect=HTTPError("test",429,"",{},None))
        with patch("chilecompra.esperar") as pausa:
            r=run(db,ejecutar=True,ticket="test",fetch=fetch)
            pausa.assert_not_called()
        self.assertEqual((r["cache"],r["consultas"],r["aplazadas"],r["errores"]),(1,1,1,0))
        fetch.assert_called_once()

    def test_sin_cupo_no_se_solicita_detalle(self):
        from unittest.mock import Mock
        db=FakeDB()
        antes=db.request
        def consulta(tabla,*a,**kwargs):
            if tabla=="rpc/faro_api_tomar":
                return {"motivo":"sin_reserva"}
            if tabla=="faro_cupos_detalle":
                return [{"libres":0}]
            return antes(tabla,*a,**kwargs)
        db.request=consulta
        fetch=Mock()
        r=run(db,ejecutar=True,ticket="test",fetch=fetch)
        self.assertEqual(r["consultas"],0)
        fetch.assert_not_called()


if __name__=="__main__":
    unittest.main()
