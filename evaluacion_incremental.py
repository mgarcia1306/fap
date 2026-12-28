"""Checkpoint privado, acotado y opcional de funciones comerciales puras.

No guarda perfiles, fichas ni alertas en texto. Nunca sustituye a la cola
ni decide vigencia, horarios, reservas o reintentos. Ante incertidumbre
se usa el motor completo.
"""
import gzip
import hashlib
import json
import os
import stat
import sys
import tempfile
import unicodedata
import zlib
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

import matching_alertas

MAX_FILAS = 10000
MAX_PERFILES = 200
MAX_BYTES = 16 * 1024 * 1024
VERSION = 1


def _serializar(valor):
    if isinstance(valor,(set,frozenset)):
        # Los conjuntos del catálogo están formados por cadenas.
        if not all(isinstance(x,str) for x in valor):
            raise TypeError("Conjunto de perfil no admitido")
        return {"__faro_set__":sorted(valor)}
    if isinstance(valor,(date,datetime,time)):
        return {"__faro_temporal__":valor.isoformat()}
    if isinstance(valor,Decimal):
        return {"__faro_decimal__":str(valor)}
    raise TypeError("Tipo de estado no admitido")


def _json(valor):
    return json.dumps(valor,sort_keys=True,ensure_ascii=False,separators=(",",":"),
                      default=_serializar,allow_nan=False).encode("utf-8")


def _firma(valor):
    return hashlib.sha256(_json(valor)).hexdigest()


def _contexto(perfiles,region,inmediato):
    # Invalidar también cuando cambien las reglas o la normalización Unicode.
    reglas=hashlib.sha256(Path(matching_alertas.__file__).read_bytes()).hexdigest()
    politica=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return _firma([VERSION,reglas,politica,list(sys.version_info[:3]),
                   unicodedata.unidata_version,region,inmediato,perfiles])


class Registro:
    def __init__(self,firma,n,prioridades=None,coincidencias=None):
        self.firma=firma
        self.prioridades=bytearray(n) if prioridades is None else bytearray(prioridades)
        self.coincidencias=bytearray(n) if coincidencias is None else bytearray(coincidencias)

    def prioridad(self,i,calcular,result):
        valor=self.prioridades[i]
        if valor:
            result["prioridades_reutilizadas"]+=1
            return valor-2
        result["prioridades_calculadas"]+=1
        puntos=calcular()
        if type(puntos) is int and -1<=puntos<=4:
            self.prioridades[i]=puntos+2
        return puntos

    def evaluar(self,i,calcular,result):
        valor=self.coincidencias[i]
        if valor:
            result["evaluaciones_reutilizadas"]+=1
            return valor==2
        result["evaluaciones_calculadas"]+=1
        coincide=calcular()
        if type(coincide) is bool:
            self.coincidencias[i]=2 if coincide else 1
        return coincide

    def datos(self,oid):
        return [oid,self.firma,self.prioridades.hex(),self.coincidencias.hex()]


class EstadoIncremental:
    def __init__(self,ruta,contexto,n):
        self.ruta=Path(ruta)
        self.contexto=contexto
        self.n=n
        self.actuales={}
        self.anteriores={}
        self._original=None
        # Una ruta existente no privada o simbólica nunca se reutiliza.
        self._comprobar_ruta()
        self._leer()

    @classmethod
    def abrir(cls,ruta,perfiles,filas,region,inmediato):
        if not ruta or not perfiles or len(perfiles)>MAX_PERFILES or len(filas)>MAX_FILAS:
            return None
        try:
            if len({r["id"] for r in filas})!=len(filas):
                return None
            return cls(ruta,_contexto(perfiles,region,inmediato),len(perfiles))
        except (OSError,ValueError,TypeError,KeyError,OverflowError):
            print("AVISO: estado incremental no disponible; evaluación completa.",flush=True)
            return None

    def _comprobar_ruta(self):
        if self.ruta.is_symlink():
            raise ValueError("Ruta simbólica")
        if self.ruta.exists():
            modo=self.ruta.stat().st_mode
            if not stat.S_ISREG(modo) or (os.name=="posix" and modo & 0o077):
                raise ValueError("Estado no privado")

    def _leer(self):
        if not self.ruta.exists():
            return
        try:
            with gzip.open(self.ruta,"rb") as archivo:
                bruto=archivo.read(MAX_BYTES+1)
            if len(bruto)>MAX_BYTES:
                raise ValueError("Estado demasiado grande")
            datos=json.loads(bruto)
            if not isinstance(datos,dict) or datos.get("contexto")!=self.contexto:
                return
            filas=datos["filas"]
            if not isinstance(filas,list) or len(filas)>MAX_FILAS:
                raise ValueError("Estado inválido")
            if datos.get("integridad")!=_firma(filas):
                raise ValueError("Integridad inválida")
            for oid,firma,p,c in filas:
                if type(oid) is not int or not isinstance(firma,str) or len(firma)!=64 or oid in self.anteriores:
                    raise ValueError("Identidad inválida")
                prioridades,coincidencias=bytes.fromhex(p),bytes.fromhex(c)
                if (len(prioridades)!=self.n or len(coincidencias)!=self.n
                        or any(x>6 for x in prioridades) or any(x>2 for x in coincidencias)):
                    raise ValueError("Resultados inválidos")
                self.anteriores[oid]=Registro(firma,self.n,prioridades,coincidencias)
            self._original=datos["integridad"]
        except (OSError,ValueError,TypeError,KeyError,EOFError,OverflowError,zlib.error):
            self.anteriores.clear()
            self._original=None
            print("AVISO: estado incremental inválido; evaluación completa.",flush=True)

    def fila(self,row):
        try:
            oid=row["id"]
            if type(oid) is not int:
                return None
            firma=_firma(row)
        except (ValueError,TypeError,KeyError,OverflowError):
            return None
        anterior=self.anteriores.get(oid)
        registro=anterior if anterior and anterior.firma==firma else Registro(firma,self.n)
        self.actuales[oid]=registro
        return registro

    def guardar(self):
        temporal=None
        try:
            filas=[r.datos(oid) for oid,r in sorted(self.actuales.items())]
            integridad=_firma(filas)
            if integridad==self._original:
                return
            bruto=_json(dict(contexto=self.contexto,integridad=integridad,filas=filas))
            if len(bruto)>MAX_BYTES:
                return
            self._comprobar_ruta()
            # Archivo temporal privado y reemplazo atómico; no crear directorios.
            with tempfile.NamedTemporaryFile(dir=self.ruta.parent,prefix=".faro-",
                                             delete=False) as archivo:
                temporal=Path(archivo.name)
                archivo.write(gzip.compress(bruto,compresslevel=3))
                archivo.flush()
                os.fsync(archivo.fileno())
            os.replace(temporal,self.ruta)
        except (OSError,ValueError,TypeError,OverflowError):
            print("AVISO: no se guardó estado incremental; próximo ciclo conserva evaluación segura.",flush=True)
        finally:
            if temporal is not None and temporal.exists():
                try:
                    temporal.unlink()
                except OSError:
                    pass
