# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class AdtExpediente(models.Model):
    """El expediente mueve la oportunidad: en curso, aprobado o rechazado.

    Al crear un expediente (desde la app o desde Odoo) se enlaza la oportunidad abierta
    del cliente; si no tiene, se crea una. Así la app no necesita cambios para alimentar
    el pipeline.
    """
    _inherit = 'adt.expediente'

    lead_id = fields.Many2one('crm.lead', string='Oportunidad', index=True, copy=False,
                              ondelete='set null')

    @api.model_create_multi
    def create(self, vals_list):
        expedientes = super().create(vals_list)
        expedientes._adt_crm_vincular()
        expedientes._adt_crm_sincronizar()
        return expedientes

    def write(self, vals):
        if self.env.context.get('adt_crm_sin_sync'):
            return super().write(vals)
        antes = {rec.id: rec.state for rec in self}
        res = super().write(vals)
        cambiados = self.filtered(lambda r: r.state != antes.get(r.id) or 'lead_id' in vals)
        cambiados._adt_crm_sincronizar()
        return res

    def _adt_crm_vincular(self):
        Lead = self.env['crm.lead'].sudo()
        for rec in self.filtered(lambda r: not r.lead_id and r.cliente_id):
            lead = Lead._adt_buscar_abierta(partner=rec.cliente_id, documento=rec.cliente_id.document_number)
            if not lead:
                partner = rec.cliente_id
                lead = Lead.create({
                    'partner_id': partner.id,
                    'contact_name': partner.name,
                    'mobile': partner.mobile or partner.phone,
                    'adt_canal': 'app',
                    'user_id': rec.asesora_id.id,
                    'description': _('Creada automáticamente al registrar el expediente.'),
                })
            elif not lead.partner_id:
                lead.partner_id = rec.cliente_id
            rec.with_context(adt_crm_sin_sync=True).write({'lead_id': lead.id})

    def _adt_crm_sincronizar(self):
        for rec in self.sudo().filtered('lead_id'):
            lead = rec.lead_id
            if rec.state == 'rechazado':
                lead.adt_marcar_perdida('adt_crm.motivo_expediente_rechazado', nota=rec.motivo_rechazo)
            elif rec.state == 'aprobado_sin_desembolso':
                lead.adt_avanzar('aprobado', _('expediente aprobado'))
            else:
                lead.adt_avanzar('expediente', _('expediente registrado'))

    def action_adt_ver_oportunidad(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'crm.lead', 'res_id': self.lead_id.id,
                'view_mode': 'form', 'target': 'current'}
