import unittest
from matching_alertas import evaluar, codigo_coincide, clave_alerta

class MatchingTest(unittest.TestCase):
    def test_prefijos(self):
        for f in ("52","5215","521515","52151502"):
            self.assertTrue(codigo_coincide("52151502",f))
        self.assertFalse(codigo_coincide("52151502","52151503"))
        self.assertFalse(codigo_coincide("52151502",""))
    def test_perfil(self):
        p={"activo":True,"regiones":[14],"unspsc":["521515"],"excluir":["plástico"]}
        o={"elegible_alerta":True,"region_codigo":14,"titulo":"Compra"}
        d={"productos_solicitados":[{"codigo_producto":"52151502","nombre":"Cartón"}]}
        self.assertTrue(evaluar(p,o,d))
        self.assertFalse(evaluar(p,dict(o,region_codigo=13),d))
        self.assertFalse(evaluar(p,dict(o,elegible_alerta=False),d))
        self.assertFalse(evaluar(p,o,dict(d,descripcion="PLASTICO")))
    def test_segundo_llamado(self):
        self.assertNotEqual(clave_alerta("piloto",1,1),clave_alerta("piloto",1,2))
        with self.assertRaises(ValueError):
            clave_alerta("piloto",1,None)

if __name__=="__main__":
    unittest.main()
