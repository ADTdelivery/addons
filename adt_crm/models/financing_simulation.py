# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class FinancingSimulation(models.Model):
    """Una simulación hecha para un prospecto lo mueve a «Simulado».

    Si se simula para un cliente (desde Odoo o la app) sin indicar la oportunidad, se
    enlaza sola a la oportunidad abierta de ese cliente.
    """
    _inherit = 'financing.simulation'

    lead_id = fields.Many2one('crm.lead', string='Oportunidad', index=True, copy=False, ondelete='set null')

    @api.model_create_multi
    def create(self, vals_list):
        Lead = self.env['crm.lead'].sudo()
        Partner = self.env['res.partner'].sudo()
        for vals in vals_list:
            if not vals.get('lead_id') and vals.get('partner_id'):
                partner = Partner.browse(vals['partner_id'])
                lead = Lead._adt_buscar_abierta(partner=partner, documento=partner.document_number)
                if lead:
                    vals['lead_id'] = lead.id
        simulaciones = super().create(vals_list)
        simulaciones._adt_crm_sincronizar()
        return simulaciones

    def write(self, vals):
        res = super().write(vals)
        if vals.get('lead_id'):
            self._adt_crm_sincronizar()
        return res

    def _adt_crm_sincronizar(self):
        for sim in self.sudo().filtered('lead_id'):
            lead = sim.lead_id
            if not lead.active or lead.stage_id.is_won:
                continue
            vals = {'expected_revenue': sim.importe_financiar}
            if not lead.adt_vehiculo_id and sim.vehicle_id:
                vals['adt_vehiculo_id'] = sim.vehicle_id.id
            if not lead.partner_id and sim.partner_id:
                vals['partner_id'] = sim.partner_id.id
            lead.write(vals)
            lead.adt_avanzar('simulado', _('simulación %s') % sim.name)
