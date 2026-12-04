import csv
import io
import re

from django.contrib.auth.decorators import user_passes_test
from django.db import transaction
from django.shortcuts import render

from .models import Escuela
from .utils import norm


def _solo_digitos(v):
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return re.sub(r"\D", "", str(v if v is not None else ""))


def _leer_filas(archivo):
    nombre = archivo.name.lower()
    if nombre.endswith(".xlsx"):
        from openpyxl import load_workbook
        wb = load_workbook(archivo, read_only=True, data_only=True)
        return [list(f) for f in wb.worksheets[0].iter_rows(values_only=True)]
    datos = archivo.read()
    try:
        texto = datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = datos.decode("latin-1")
    try:
        dialecto = csv.Sniffer().sniff(texto[:2000], delimiters=",;\t")
    except csv.Error:
        dialecto = csv.excel
    return [fila for fila in csv.reader(io.StringIO(texto), dialecto)]


def _columnas(filas):
    primera = [str(c or "").strip().lower() for c in filas[0]] if filas else []
    c_cue = next((i for i, h in enumerate(primera) if "cue" in h), None)
    c_tel = next((i for i, h in enumerate(primera)
                  if any(p in h for p in ("tel", "cel", "contacto"))), None)
    if c_cue is not None and c_tel is not None:
        return c_cue, c_tel, 1      # con encabezado
    return 0, 1, 0                  # sin encabezado: 1.ª columna CUE, 2.ª teléfono


@user_passes_test(lambda u: u.is_superuser)
def importar_telefonos(request):
    resultado = None
    if request.method == "POST" and request.FILES.get("archivo"):
        try:
            filas = _leer_filas(request.FILES["archivo"])
        except Exception as e:
            resultado = {"error": "No pude leer el archivo: {}".format(e)}
        else:
            c_cue, c_tel, ini = _columnas(filas)
            telefonos, invalidas = {}, 0
            for fila in filas[ini:]:
                if len(fila) <= max(c_cue, c_tel):
                    invalidas += 1
                    continue
                cue = _solo_digitos(fila[c_cue])
                tel = re.sub(r"\s+", " ", norm(fila[c_tel])).strip()
                if not cue or not tel:
                    invalidas += 1
                    continue
                lista = telefonos.setdefault(cue, [])
                if tel not in lista:
                    lista.append(tel)

            por_cue = {}
            for e in Escuela.objects.all():
                por_cue.setdefault(_solo_digitos(e.cue), []).append(e)

            actualizar, sin_escuela = [], []
            for cue, tels in telefonos.items():
                escuelas = por_cue.get(cue)
                if not escuelas:
                    sin_escuela.append(cue)
                    continue
                for e in escuelas:
                    e.telefono = " / ".join(tels)[:200]
                    actualizar.append(e)
            with transaction.atomic():
                Escuela.objects.bulk_update(actualizar, ["telefono"], batch_size=500)

            resultado = {
                "filas": max(len(filas) - ini, 0),
                "invalidas": invalidas,
                "cues": len(telefonos),
                "actualizadas": len(actualizar),
                "sin_escuela": len(sin_escuela),
                "ejemplos": sin_escuela[:30],
            }
    return render(request, "core/importar_telefonos.html", {"resultado": resultado})
