# -*- coding: utf-8 -*-
from odoo import fields, models


class AdtCrmWebhookLog(models.Model):
    """Registro de cada evento recibido de Meta (Facebook Lead Ads / WhatsApp).

    Sirve para no procesar dos veces el mismo evento (Meta reintenta) y para revisar
    qué llegó cuando algo falla.
    """
    _name = 'adt.crm.webhook.log'
    _description = 'Evento recibido por webhook (CRM)'
    _order = 'id desc'
    _rec_name = 'ref'

    canal = fields.Selection([('facebook', 'Facebook Lead Ads'), ('whatsapp', 'WhatsApp'),
                              ('web', 'Formulario web')], required=True, index=True, readonly=True)
    ref = fields.Char(string='Id del evento', required=True, index=True, readonly=True)
    estado = fields.Selection([('ok', 'Procesado'), ('duplicado', 'Ya procesado'), ('error', 'Error'),
                               ('ignorado', 'Ignorado')], required=True, readonly=True)
    mensaje = fields.Char(readonly=True)
    payload = fields.Text(readonly=True)
    lead_id = fields.Many2one('crm.lead', string='Oportunidad', readonly=True, ondelete='set null')

    _sql_constraints = [
        ('ref_unica', 'unique(canal, ref)', 'Ese evento ya fue registrado.'),
    ]
