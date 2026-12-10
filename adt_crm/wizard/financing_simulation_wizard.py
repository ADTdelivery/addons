# -*- coding: utf-8 -*-
from odoo import fields, models


class FinancingSimulationWizard(models.TransientModel):
    """El simulador abierto desde una oportunidad deja la simulación enlazada a ella."""
    _inherit = 'financing.simulation.wizard'

    lead_id = fields.Many2one('crm.lead', string='Oportunidad')

    def action_calcular(self):
        res = super().action_calcular()
        for wizard in self.filtered(lambda w: w.lead_id and w.simulation_id):
            if wizard.simulation_id.lead_id != wizard.lead_id:
                wizard.simulation_id.lead_id = wizard.lead_id
        return res
