# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class AdtClienteSeguimiento(models.Model):
    """Recompra: un cliente marcado como «Interesado» pasa al pipeline.

    El seguimiento sigue siendo la ficha de clasificación del cliente (apto / evaluar /
    no prestar). El CRM solo toma a los interesados y, al ganar, marca «Nuevo préstamo
    otorgado».
    """
    _inherit = 'adt.cliente.seguimiento'

    lead_ids = fields.One2many('crm.lead', 'adt_seguimiento_id', string='Oportunidades de recompra')

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        registros.filtered(lambda r: r.estado == 'interesado')._adt_crm_crear_recompra()
        return registros

    def write(self, vals):
        res = super().write(vals)
        if vals.get('estado') == 'interesado':
            self._adt_crm_crear_recompra()
        return res

    def _adt_crm_crear_recompra(self):
        Lead = self.env['crm.lead'].sudo()
        for rec in self.sudo():
            partner = rec.partner_id
            lead = Lead._adt_buscar_abierta(partner=partner)
            if lead:
                if not lead.adt_seguimiento_id:
                    lead.write({'adt_seguimiento_id': rec.id, 'adt_tipo_oportunidad': 'recompra'})
                continue
            lead = Lead.create({
                'partner_id': partner.id,
                'contact_name': partner.name,
                'mobile': partner.mobile or partner.phone,
                'adt_canal': 'recompra',
                'adt_tipo_oportunidad': 'recompra',
                'adt_seguimiento_id': rec.id,
                'user_id': rec.user_id.id,
                'name': _('%s — Recompra') % partner.name,
                'description': rec.notas or False,
            })
            lead.adt_avanzar('contactado', _('cliente interesado en un nuevo préstamo'))

    def action_adt_ver_oportunidades(self):
        self.ensure_one()
        accion = self.env['ir.actions.act_window']._for_xml_id('crm.crm_lead_opportunities')
        accion.update(domain=[('adt_seguimiento_id', '=', self.id)],
                      context={'active_test': False, 'create': False})
        return accion
