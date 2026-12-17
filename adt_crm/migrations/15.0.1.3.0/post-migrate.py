# -*- coding: utf-8 -*-
"""El ritmo de seguimiento pasa del código a cada etapa (editable): se cargan los valores que
había en el código. Las demás reglas toman su valor por defecto hasta que se guarden en Ajustes."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['crm.stage']._adt_cargar_ritmo_por_defecto()
    # La agenda (8:00) y el recordatorio (15:30) quedan para su próxima hora: si se actualiza por la
    # tarde, no salen en ese momento.
    env['res.config.settings']._adt_crm_programar_avisos()
