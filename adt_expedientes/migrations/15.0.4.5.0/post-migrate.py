# -*- coding: utf-8 -*-
"""Licencia por ambos lados: el reverso es obligatorio solo en los expedientes nuevos.

Los que ya existían al instalar esta versión se registraron con una sola foto de la
licencia, así que para ellos el reverso queda opcional.
"""


def migrate(cr, version):
    if not version:
        return
    cr.execute("UPDATE adt_expediente SET licencia_reverso_obligatorio = FALSE")
