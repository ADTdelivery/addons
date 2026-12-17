# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'adt_expedientes')
class TestPushExpediente(TransactionCase):
    """El aviso de un expediente lleva el enlace con que la app de ventas lo abre y su canal."""

    def test_payload(self):
        cliente = self.env['res.partner'].create({'name': 'Cliente push'})
        exp = self.env['adt.expediente'].create({'cliente_id': cliente.id, 'asesora_id': self.env.user.id})
        destino = 'odoo.addons.adt_expedientes.services.notification_service.NotificationService.send_to_user'
        with patch(destino, return_value={'success': True, 'sent': 1}) as envio:
            exp._send_firebase_notification('Título', 'Cuerpo', 'completo')
        data = envio.call_args.kwargs['data']
        self.assertEqual(envio.call_args.kwargs['user_id'], self.env.user.id)
        self.assertEqual(data['type'], 'completo')
        self.assertEqual(data['deep_link'], 'adt://ventas/expediente/%d' % exp.id)
        self.assertEqual(data['android_channel_id'], 'adt_ventas_expedientes')
        self.assertNotIn(None, data.values(), 'Un None llegaría a la app como el texto «None»')

    def test_texto_para_el_vendedor(self):
        """El aviso lo recibe el vendedor: nombra al cliente, no le habla a él."""
        cliente = self.env['res.partner'].create({'name': 'Rosa Mamani'})
        exp = self.env['adt.expediente'].create({'cliente_id': cliente.id, 'asesora_id': self.env.user.id})
        destino = 'odoo.addons.adt_expedientes.models.expediente.AdtExpediente._send_firebase_notification'
        with patch(destino) as envio:
            exp.action_mark_completo()
        self.assertEqual(envio.call_args.kwargs['title'], 'Expediente de Rosa Mamani aprobado')
        self.assertNotIn('tu expediente', envio.call_args.kwargs['body'].lower())

