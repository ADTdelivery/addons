# -*- coding: utf-8 -*-
from odoo import fields, models

# Etapas del pipeline ADT, en orden. La clave no cambia aunque se renombre la etapa:
# las automatizaciones buscan la etapa por clave, nunca por nombre.
ETAPAS = [
    ('nuevo', 'Nuevo'),
    ('contactado', 'Contactado'),
    ('simulado', 'Simulado'),
    ('evaluacion', 'Evaluación'),
    ('expediente', 'Expediente en curso'),
    ('aprobado', 'Aprobado'),
    ('ganado', 'Ganado'),
]


class CrmStage(models.Model):
    _inherit = 'crm.stage'

    adt_clave = fields.Selection(
        ETAPAS, string='Clave ADT', copy=False, index=True,
        help='Identifica la etapa para las automatizaciones (expediente, cuenta, simulación). '
             'Se puede renombrar la etapa sin perder el vínculo.')

    _sql_constraints = [
        ('adt_clave_unica', 'unique(adt_clave)', 'Ya existe una etapa con esa clave ADT.'),
    ]
