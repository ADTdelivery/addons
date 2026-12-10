# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install', 'adt_crm')
class TestCeoDashboardCrm(TransactionCase):

    def test_datos_y_alertas(self):
        Lead = self.env['crm.lead']
        lead = Lead.create({'adt_canal': 'web', 'mobile': '944555666', 'user_id': self.env.user.id})
        Lead.flush()
        hace = fields.Datetime.now() - timedelta(days=5)
        self.env.cr.execute('UPDATE crm_lead SET create_date = %s WHERE id = %s', (hace, lead.id))
        Lead.invalidate_cache()
        data = self.env['adt.ceo.dashboard'].get_dashboard_data()
        self.assertTrue(data['crm'])
        self.assertGreaterEqual(data['crm']['abiertas'], 1)
        esperada = 'adt_flota_360.action_flota_360_crm' \
            if self.env.ref('adt_flota_360.action_flota_360_crm', raise_if_not_found=False) \
            else 'adt_crm.action_adt_crm_pipeline'
        self.assertEqual(data['acciones']['crm'], esperada, 'Ventas abre la pantalla de Flota 360 si está instalada')
        self.assertTrue(any('sin contactar' in a['titulo'] for a in data['alertas']))
        self.env.ref(data['acciones']['crm'])
        self.assertEqual(self.env.ref('crm.crm_menu_root').groups_id, self.env.ref('base.group_no_one'),
                         'La app nativa de CRM solo se ve en modo desarrollador')
