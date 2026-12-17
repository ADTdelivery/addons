# -*- coding: utf-8 -*-
from markupsafe import escape

from odoo import _, api, fields, models


class AdtExpediente(models.Model):
    """El expediente mueve la oportunidad: en curso, aprobado o rechazado.

    Si el expediente se abre desde un prospecto (contexto adt_crm_prospecto_id, lo manda la app)
    se enlaza a ese. Si no, al crearlo (desde la app o desde Odoo) se enlaza la oportunidad abierta
    del cliente (o, si el prospecto se registró sin documento, la de la misma asesora con el
    mismo celular); si no tiene, se crea una. Así la app no necesita cambios para alimentar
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
        elegido = Lead.browse(self.env.context.get('adt_crm_prospecto_id') or []).exists()
        for rec in self.filtered(lambda r: not r.lead_id and r.cliente_id):
            lead = Lead._adt_buscar_abierta(partner=rec.cliente_id, documento=rec.cliente_id.document_number)
            if elegido and elegido != lead:
                motivo = rec._adt_crm_motivo_no_enlaza(elegido, lead)
                if motivo:
                    elegido.message_post(
                        body=_('El expediente de %s no se enlazó a este prospecto: %s') % (
                            escape(rec.cliente_id.name or ''), escape(motivo)),
                        subtype_xmlid='mail.mt_note')
                else:
                    lead = elegido
            if not lead:
                lead = Lead._adt_buscar_sin_identificar(rec.cliente_id, rec.asesora_id)
            if not lead:
                partner = rec.cliente_id
                lead = Lead.create({
                    'partner_id': partner.id,
                    'contact_name': partner.name,
                    'mobile': partner.mobile or partner.phone,
                    'adt_canal': 'app',
                    'user_id': rec.asesora_id.id,
                    'adt_creada_por_expediente': True,
                    'description': _('Creada automáticamente al registrar el expediente.'),
                })
            elif not lead.partner_id or lead.partner_id == rec.cliente_id:
                # Los nombres del cliente mandan sobre los que se anotaron en el prospecto.
                lead._adt_identificar(rec.cliente_id)
            rec.with_context(adt_crm_sin_sync=True).write({'lead_id': lead.id})

    def _adt_crm_motivo_no_enlaza(self, prospecto, del_cliente):
        """Por qué el expediente no puede quedar en el prospecto desde el que se abrió (None si puede).
        `del_cliente` es la oportunidad abierta que ya tenía el cliente, si la hay."""
        self.ensure_one()
        if not prospecto.active or prospecto.stage_id.is_won:
            return _('el prospecto ya está cerrado.')
        if prospecto.user_id and prospecto.user_id != self.asesora_id:
            return _('lo atiende %s.') % prospecto.user_id.name
        documento = self.cliente_id.document_number
        if (prospecto.partner_id and prospecto.partner_id != self.cliente_id) or (
                prospecto.adt_documento and documento and prospecto.adt_documento != documento):
            return _('el prospecto es de otra persona (%s).') % (
                prospecto.adt_documento or prospecto.partner_id.name)
        if del_cliente.user_id and del_cliente.user_id != self.asesora_id:
            return _('el cliente ya lo atiende %s.') % del_cliente.user_id.name
        return None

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
