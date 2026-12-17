# -*- coding: utf-8 -*-
import secrets

from odoo import _, api, fields, models

# Sin 0/O ni 1/I/L: el código se lee y se dicta sin confusiones.
ALFABETO = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
RUTA_LINK = '/quiero-mi-moto/'


class ResUsers(models.Model):
    _inherit = 'res.users'

    adt_codigo_vendedor = fields.Char(
        string='Código de vendedor', copy=False, index=True,
        help='Va en su link personal (…/quiero-mi-moto/CÓDIGO). Los prospectos que llegan por '
             'ese link quedan a su nombre.')
    adt_crm_ultima_asignacion = fields.Datetime(
        string='Último prospecto por reparto', copy=False,
        help='Turno del reparto automático: recibe primero quien lleva más tiempo sin recibir.')

    _sql_constraints = [
        ('adt_codigo_vendedor_unico', 'unique(adt_codigo_vendedor)', 'Ese código de vendedor ya existe.'),
    ]

    def write(self, vals):
        se_van = self.filtered('active') if 'active' in vals and not vals['active'] else self.browse()
        res = super().write(vals)
        if se_van:
            se_van._adt_crm_liberar_cartera()
        return res

    def _adt_crm_liberar_cartera(self):
        """El vendedor se fue (usuario archivado): sus oportunidades abiertas quedan libres en la bandeja,
        donde el supervisor las asigna u otro vendedor las toma desde la app."""
        Lead = self.env['crm.lead'].sudo()
        for usuario in self:
            leads = Lead.search([('type', '=', 'opportunity'), ('stage_id.is_won', '=', False),
                                 ('user_id', '=', usuario.id)])
            if leads:
                leads._adt_a_bandeja(_('%s ya no trabaja en el equipo.') % usuario.name)

    def adt_crm_codigo(self):
        """Código del vendedor; se genera la primera vez que se pide."""
        self.ensure_one()
        if not self.adt_codigo_vendedor:
            Users = self.sudo().with_context(active_test=False)
            for _intento in range(20):
                codigo = ''.join(secrets.choice(ALFABETO) for _i in range(6))
                if not Users.search_count([('adt_codigo_vendedor', '=', codigo)]):
                    self.sudo().write({'adt_codigo_vendedor': codigo})
                    break
        return self.adt_codigo_vendedor

    def adt_crm_link(self):
        self.ensure_one()
        base = self.env['ir.config_parameter'].sudo().get_param('web.base.url', '').rstrip('/')
        return base + RUTA_LINK + self.adt_crm_codigo()

    @api.model
    def adt_crm_por_codigo(self, codigo):
        codigo = (codigo or '').strip().upper()
        if not codigo:
            return self.browse()
        return self.sudo().search([('adt_codigo_vendedor', '=', codigo), ('active', '=', True),
                                   ('share', '=', False)], limit=1)

    @api.model
    def _adt_crm_mensaje_link(self):
        return _('Financia tu mototaxi conmigo. Déjame tus datos aquí y te escribo:')
