# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.crm_lead_seguimiento import ETAPAS_PROTEGIDAS


class AdtCrmReasignarWizard(models.TransientModel):
    """Reasignar la cartera de un vendedor (por ejemplo, cuando deja la empresa)."""
    _name = 'adt.crm.reasignar.wizard'
    _description = 'Reasignar cartera de un vendedor'

    origen_id = fields.Many2one('res.users', string='Vendedor que deja la cartera', required=True,
                                domain=[('share', '=', False)])
    destino = fields.Selection([
        ('usuario', 'A otro vendedor'),
        ('reparto', 'Repartir por turnos entre el equipo'),
        ('bandeja', 'Dejarla libre: la toma otro vendedor o la asigna el supervisor'),
    ], string='Pasar a', required=True, default='usuario')
    destino_id = fields.Many2one('res.users', string='Vendedor que la recibe', domain=[('share', '=', False)])
    alcance = fields.Selection([
        ('todas', 'Todas las oportunidades abiertas'),
        ('prospectos', 'Solo prospectos (hasta Evaluación)'),
    ], string='Qué se pasa', required=True, default='todas')
    motivo = fields.Char(string='Motivo', help='Queda en el historial de cada oportunidad. Por ejemplo: «Dejó la empresa».')
    cantidad = fields.Integer(string='Oportunidades', compute='_compute_cantidad')

    def _dominio(self):
        self.ensure_one()
        dominio = [('type', '=', 'opportunity'), ('active', '=', True), ('stage_id.is_won', '=', False),
                   ('user_id', '=', self.origen_id.id)]
        if self.alcance == 'prospectos':
            dominio.append(('stage_id.adt_clave', 'in', ETAPAS_PROTEGIDAS))
        return dominio

    @api.depends('origen_id', 'alcance')
    def _compute_cantidad(self):
        Lead = self.env['crm.lead'].sudo()
        for wiz in self:
            wiz.cantidad = Lead.search_count(wiz._dominio()) if wiz.origen_id else 0

    def action_reasignar(self):
        self.ensure_one()
        if self.destino == 'usuario' and not self.destino_id:
            raise UserError(_('Elige el vendedor que recibe la cartera.'))
        if self.destino == 'usuario' and self.destino_id == self.origen_id:
            raise UserError(_('Elige un vendedor distinto.'))
        leads = self.env['crm.lead'].sudo().search(self._dominio())
        if not leads:
            raise UserError(_('%s no tiene oportunidades abiertas.') % self.origen_id.name)
        motivo = (self.motivo or '').strip() or _('Se reasignó la cartera de %s.') % self.origen_id.name
        leads = leads.with_context(adt_motivo_cambio=motivo)
        if self.destino == 'usuario':
            leads.write({'user_id': self.destino_id.id})
        elif self.destino == 'reparto':
            leads._adt_repartir(sin_limite=True)
        else:
            leads._adt_a_bandeja(motivo)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'message': _('%d oportunidad(es) reasignada(s).') % len(leads), 'type': 'success',
                       'sticky': False, 'next': {'type': 'ir.actions.act_window_close'}},
        }
