# -*- coding: utf-8 -*-
from odoo import _, api, fields, models

ESTADOS_VENTA = ('aprobado', 'en_curso')


class AdtComercialCuentas(models.Model):
    """La cuenta cierra la venta: al pasar a «en curso» la oportunidad queda ganada.

    Solo se enlaza una oportunidad abierta: nunca se crean oportunidades desde cuentas
    (las migraciones y cargas masivas crean cuentas y no deben llenar el pipeline).
    """
    _inherit = 'adt.comercial.cuentas'

    lead_id = fields.Many2one('crm.lead', string='Oportunidad', index=True, copy=False,
                              ondelete='set null', tracking=True)
    expediente_id = fields.Many2one('adt.expediente', string='Expediente', index=True, copy=False,
                                    ondelete='set null')

    @api.model_create_multi
    def create(self, vals_list):
        cuentas = super().create(vals_list)
        cuentas.filtered(lambda c: c.state in ESTADOS_VENTA)._adt_crm_sincronizar()
        return cuentas

    def write(self, vals):
        if self.env.context.get('adt_crm_sin_sync') or not ({'state', 'lead_id', 'partner_id'} & set(vals)):
            return super().write(vals)
        antes = {rec.id: rec.state for rec in self}
        res = super().write(vals)
        self.filtered(lambda r: r.state in ESTADOS_VENTA and (
            r.state != antes.get(r.id) or 'lead_id' in vals))._adt_crm_sincronizar()
        return res

    def _adt_crm_sincronizar(self):
        Lead = self.env['crm.lead'].sudo()
        Expediente = self.env['adt.expediente'].sudo()
        for rec in self.sudo():
            enlaces = {}
            lead = rec.lead_id
            if not lead and rec.partner_id:
                lead = Lead._adt_buscar_abierta(partner=rec.partner_id, documento=rec.partner_id.document_number)
                if lead:
                    enlaces['lead_id'] = lead.id
            if not rec.expediente_id:
                expediente = lead.adt_expediente_id if lead else Expediente.browse()
                if not expediente and rec.partner_id:
                    expediente = Expediente.search([
                        ('cliente_id', '=', rec.partner_id.id),
                        ('state', 'in', ('aprobado_sin_desembolso', 'completo')),
                    ], order='id desc', limit=1)
                if expediente:
                    enlaces['expediente_id'] = expediente.id
            if enlaces:
                rec.with_context(adt_crm_sin_sync=True).write(enlaces)
            if not lead:
                continue
            if rec.state == 'en_curso':
                lead.adt_avanzar('ganado', _('cuenta %s en curso') % rec.display_name)
            elif rec.state == 'aprobado':
                lead.adt_avanzar('aprobado', _('cuenta %s aprobada') % rec.display_name)

    def action_adt_ver_oportunidad(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'crm.lead', 'res_id': self.lead_id.id,
                'view_mode': 'form', 'target': 'current'}
