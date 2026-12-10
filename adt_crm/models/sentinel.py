# -*- coding: utf-8 -*-
from odoo import _, api, models


class SentinelReport(models.Model):
    """Registrar el Sentinel de un prospecto lo pasa a «Evaluación»."""
    _inherit = 'adt.sentinel.report'

    @api.model_create_multi
    def create(self, vals_list):
        reportes = super().create(vals_list)
        Lead = self.env['crm.lead'].sudo()
        for reporte in reportes.filtered('document_number'):
            leads = Lead.search([('adt_documento', '=', reporte.document_number),
                                 ('type', '=', 'opportunity'), ('stage_id.is_won', '=', False)])
            leads.adt_avanzar('evaluacion', _('reporte Sentinel registrado'))
        return reportes
