# -*- coding: utf-8 -*-
from odoo import api, fields, models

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

    # Ritmo de seguimiento: lo que se agenda solo al vendedor cuando la oportunidad entra a la
    # etapa sin una acción pendiente. Sin tipo, en esa etapa no se agenda nada automático.
    adt_seguimiento_tipo_id = fields.Many2one(
        'mail.activity.type', string='Próxima acción automática', ondelete='set null',
        domain="['|', ('res_model', '=', False), ('res_model', '=', 'crm.lead')]",
        help='Se agenda al vendedor al entrar a esta etapa si no tiene una acción pendiente. '
             'Vacío: no se agenda nada en esta etapa.')
    adt_seguimiento_dias = fields.Integer(
        string='A los días', default=1, help='Días desde hoy para la acción automática (0 = hoy).')
    adt_seguimiento_resumen = fields.Char(string='Texto de la acción')
    # En «Nuevo» el tiempo máximo es el parámetro «días para contactar» (ver _adt_tiempo_maximo).
    adt_dias_maximo = fields.Integer(
        string='Tiempo máximo (días)', default=0,
        help='Pasado este tiempo en la etapa, la oportunidad se marca como estancada. '
             '0: se usa el valor general de Ajustes.')

    _sql_constraints = [
        ('adt_clave_unica', 'unique(adt_clave)', 'Ya existe una etapa con esa clave ADT.'),
        ('adt_seguimiento_dias_positivo', 'CHECK(adt_seguimiento_dias >= 0)',
         'Los días de la acción automática no pueden ser negativos.'),
        ('adt_dias_maximo_positivo', 'CHECK(adt_dias_maximo >= 0)', 'El tiempo máximo no puede ser negativo.'),
    ]

    def _adt_tiempo_maximo(self):
        """Días que una oportunidad puede estar en la etapa antes de quedar fuera de ritmo."""
        self.ensure_one()
        params = self.env['crm.lead']._adt_parametros()
        if self.adt_clave == 'nuevo':
            return params['dias_sin_contacto']
        return self.sudo().adt_dias_maximo or params['dias_estancado']

    @api.model
    def _adt_cargar_tiempo_maximo(self):
        """Tiempo máximo inicial de las etapas que aún no lo tienen."""
        dias = {'contactado': 3, 'simulado': 5, 'evaluacion': 3, 'expediente': 7, 'aprobado': 3}
        for etapa in self.sudo().search([('adt_clave', 'in', list(dias)), ('adt_dias_maximo', '=', 0)]):
            etapa.adt_dias_maximo = dias[etapa.adt_clave]

    @api.model
    def _adt_cargar_ritmo_por_defecto(self):
        """Valores iniciales del ritmo por etapa (solo en las etapas que aún no lo tienen)."""
        ritmo = {
            'nuevo': ('adt_crm.actividad_llamar', 0, 'Primer contacto'),
            'contactado': ('adt_crm.actividad_llamar', 2, 'Seguimiento'),
            'simulado': ('adt_crm.actividad_llamar', 1, '¿Qué le pareció la simulación?'),
            'evaluacion': ('adt_crm.actividad_llamar', 0, 'Avisarle el resultado de Sentinel'),
            'expediente': ('adt_crm.actividad_pedir_documentos', 2, 'Completar los documentos del expediente'),
            'aprobado': ('adt_crm.actividad_llamar', 1, 'Avisarle que fue aprobado'),
        }
        for etapa in self.sudo().search([('adt_clave', 'in', list(ritmo)), ('adt_seguimiento_tipo_id', '=', False)]):
            xmlid, dias, resumen = ritmo[etapa.adt_clave]
            tipo = self.env.ref(xmlid, raise_if_not_found=False)
            if tipo:
                etapa.write({'adt_seguimiento_tipo_id': tipo.id, 'adt_seguimiento_dias': dias,
                             'adt_seguimiento_resumen': resumen})
