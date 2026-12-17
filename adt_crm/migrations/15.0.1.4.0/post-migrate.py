# -*- coding: utf-8 -*-
"""El tiempo máximo pasa a ser por etapa (antes un solo valor para todas)."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['crm.stage']._adt_cargar_tiempo_maximo()
