import unittest
from unittest.mock import Mock
from conciliacion_informes import conciliar,clasificar
from informes_faro import clave_lote

class Conciliacion(unittest.TestCase):
    def setUp(self):
        self.msg="<prueba@example.test>"
        self.filas=[dict(cliente_id="A",oportunidad_id=i,convocatoria=1,reapertura_id=0,
                         estado_entrega="incierta",mensaje_id=self.msg,plan="pro") for i in (1,2)]
        self.inf=dict(mensaje_id=self.msg,rut_cliente="A",numero=42,
                      lote_sha256=clave_lote([dict(id=i,convocatoria=1) for i in (1,2)]),
                      cantidad=2,plan="pro",estado="aceptado",aceptado_at="2026-12-29T00:00:00Z")
        self.db=Mock()
        def request(tabla,metodo="GET",params=None,data=None,prefer=None):
            if metodo=="GET": return [f.copy() for f in self.filas]
            resultado=[]
            for f in self.filas:
                if f["estado_entrega"]=="incierta":
                    f["estado_entrega"]=data["estado_entrega"];resultado.append(f.copy())
            return resultado
        self.db.request.side_effect=request
        self.consultar=Mock(side_effect=lambda _:self.inf.copy() if self.inf else None)
    def test_aceptacion_duradera_y_radar_interrumpido(self):
        self.assertEqual(conciliar(self.db,self.msg,consultar=self.consultar)["estado"],"reparar_aceptada")
        self.assertEqual(self.db.request.call_count,1)
        self.assertEqual(conciliar(self.db,self.msg,aplicar=True,consultar=self.consultar),
                         dict(estado="conciliado",alertas=2,actualizadas=2))
        self.assertEqual(conciliar(self.db,self.msg,aplicar=True,consultar=self.consultar)["actualizadas"],0)
    def test_fallo_definitivo(self):
        self.inf["estado"]="fallido"
        self.assertEqual(conciliar(self.db,self.msg,aplicar=True,consultar=self.consultar)["estado"],"conciliado")
        self.assertTrue(all(f["estado_entrega"]=="fallida" for f in self.filas))
    def test_incierto_no_se_reenvia_ni_modifica(self):
        self.inf["estado"]="incierto"
        self.assertEqual(conciliar(self.db,self.msg,aplicar=True,consultar=self.consultar)["estado"],"incierto_no_reenviar")
        self.assertEqual(self.db.request.call_count,1)
    def test_reservado_perdida_respuesta(self):
        self.inf["estado"]="reservado"
        for f in self.filas: f["estado_entrega"]="preparada"
        self.assertEqual(conciliar(self.db,self.msg,aplicar=True,consultar=self.consultar)["estado"],"reservado_sin_intento")
        self.assertEqual(self.db.request.call_count,1)
    def test_ausencia_informe_no_autoriza_nada(self):
        self.inf=None
        self.assertEqual(conciliar(self.db,self.msg,aplicar=True,consultar=self.consultar)["estado"],"sin_informe")
        self.assertEqual(self.db.request.call_count,1)
    def test_mismo_tamano_lote_distinto(self):
        self.filas[1]["oportunidad_id"]=99
        self.assertEqual(conciliar(self.db,self.msg,aplicar=True,consultar=self.consultar)["estado"],"lote_no_coincide")
        self.assertEqual(self.db.request.call_count,1)
    def test_lote_incompleto(self):
        self.filas.pop()
        self.assertEqual(clasificar(self.inf,self.filas),"lote_no_coincide")
    def test_otro_cliente_o_plan(self):
        self.filas[1]["cliente_id"]="B"
        self.assertEqual(clasificar(self.inf,self.filas),"lote_no_coincide")
        self.filas[1]["cliente_id"]="A";self.filas[1]["plan"]="premium"
        self.assertEqual(clasificar(self.inf,self.filas),"lote_no_coincide")
    def test_mezcla_pendiente_no_reparar(self):
        self.filas[0]["estado_entrega"]="preparada"
        self.assertEqual(clasificar(self.inf,self.filas),"revisar_estado")
    def test_parcial_aceptado(self):
        self.filas[0]["estado_entrega"]="aceptada"
        self.assertEqual(conciliar(self.db,self.msg,aplicar=True,consultar=self.consultar)["actualizadas"],1)
