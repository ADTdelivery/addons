# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.tools import html2plaintext


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    @api.model
    def default_get(self, campos):
        """Al programar desde Odoo una actividad en una oportunidad, el responsable es su vendedor
        (Odoo propone a quien la crea y el encargo no le llegaría a nadie)."""
        res = super().default_get(campos)
        if 'user_id' in campos and 'default_user_id' not in self.env.context:
            modelo = res.get('res_model') or self.env.context.get('default_res_model')
            if not modelo and res.get('res_model_id'):
                modelo = self.env['ir.model'].sudo().browse(res['res_model_id']).model
            res_id = res.get('res_id') or self.env.context.get('default_res_id')
            if modelo == 'crm.lead' and res_id:
                vendedor = self.env['crm.lead'].browse(res_id).exists().user_id
                if vendedor:
                    res['user_id'] = vendedor.id
        return res

    @api.model_create_multi
    def create(self, vals_list):
        actividades = super().create(vals_list)
        actividades._adt_avisar_encargo()
        return actividades

    def write(self, vals):
        cambian = self.filtered(lambda a: a.user_id.id != vals['user_id']) if vals.get('user_id') else self.browse()
        res = super().write(vals)
        cambian._adt_avisar_encargo()
        return res

    def _adt_avisar_encargo(self):
        """Push al vendedor cuando otra persona le encarga algo. Las que agenda el sistema (ritmo,
        reparto, alertas) van con mail_activity_quick_update y no avisan."""
        if self.env.context.get('mail_activity_quick_update'):
            return
        for act in self.filtered(lambda a: a.res_model == 'crm.lead' and a.user_id and a.user_id != self.env.user):
            lead = self.env['crm.lead'].sudo().browse(act.res_id)
            # La app solo le abre al vendedor los prospectos que son suyos.
            if lead.user_id != act.user_id:
                continue
            hoy = fields.Date.context_today(self)
            dias = (act.date_deadline - hoy).days
            cuando = {0: _('para hoy'), 1: _('para mañana')}.get(dias) or _('para el %s') % act.date_deadline.strftime('%d/%m')
            partes = ['%s, %s' % (lead.contact_name or lead.partner_id.name or lead.name, cuando)]
            nota = ' '.join(html2plaintext(act.note or '').split())
            if nota:
                partes.append(nota if len(nota) <= 120 else nota[:119] + '…')
            lead._adt_push(act.user_id, _('Te encargaron: %s') % (act.summary or act.activity_type_id.name),
                           ' · '.join(partes), tipo='crm_actividad')
