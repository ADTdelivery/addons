# -*- coding: utf-8 -*-
import hashlib
import hmac
import json
from unittest.mock import MagicMock, patch

from odoo.tests import tagged

from odoo.addons.adt_crm.services import meta
from .test_flujo import AdtCrmCase


@tagged('post_install', '-at_install', 'adt_crm')
class TestCanales(AdtCrmCase):

    def test_registrar_entrante_no_duplica(self):
        lead, creada = self.Lead.adt_registrar_entrante(
            {'nombre': 'Ana Torres', 'celular': '+51 999 888 777', 'mensaje': 'Quiero info'}, 'web', ip='1.2.3.4')
        self.assertTrue(creada)
        self.assertEqual(lead.adt_canal, 'web')
        self.assertEqual(lead.adt_celular, '999888777')
        self.assertEqual(lead.adt_ip_origen, '1.2.3.4')
        otra, creada = self.Lead.adt_registrar_entrante({'celular': '999888777', 'mensaje': 'Hola'}, 'whatsapp')
        self.assertFalse(creada)
        self.assertEqual(otra, lead)
        self.assertIn('Hola', lead.message_ids[0].body)

    def test_firma_meta(self):
        cuerpo = b'{"object":"page"}'
        firma = 'sha256=' + hmac.new(b'secreto', cuerpo, hashlib.sha256).hexdigest()
        self.assertTrue(meta.firma_valida('secreto', cuerpo, firma))
        self.assertFalse(meta.firma_valida('otro', cuerpo, firma))
        self.assertFalse(meta.firma_valida('', cuerpo, firma))

    def test_whatsapp(self):
        payload = {'object': 'whatsapp_business_account', 'entry': [{'changes': [{'field': 'messages', 'value': {
            'contacts': [{'wa_id': '51911222333', 'profile': {'name': 'Pedro'}}],
            'messages': [{'from': '51911222333', 'id': 'wamid.1', 'type': 'text', 'text': {'body': 'Precio de la moto?'}}],
        }}]}]}
        meta.procesar(self.env, payload)
        lead = self.Lead.search([('adt_celular', '=', '911222333')])
        self.assertEqual(len(lead), 1)
        self.assertEqual(lead.adt_canal, 'whatsapp')
        self.assertEqual(lead.contact_name, 'Pedro')
        # Meta reintenta el mismo evento: no se procesa dos veces.
        meta.procesar(self.env, payload)
        self.assertEqual(self.env['adt.crm.webhook.log'].search_count([('ref', '=', 'wamid.1')]), 1)

    def test_facebook_lead_ads(self):
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.meta_page_token', 'token')
        respuesta = MagicMock()
        respuesta.json.return_value = {'field_data': [
            {'name': 'full_name', 'values': ['Lucía Rojas']},
            {'name': 'phone_number', 'values': ['+51922333444']},
            {'name': '¿Cuál es tu DNI?', 'values': ['40404040']},
        ], 'campaign_name': 'Campaña motos diciembre'}
        payload = {'object': 'page', 'entry': [{'changes': [{'field': 'leadgen', 'value': {'leadgen_id': '777'}}]}]}
        with patch('odoo.addons.adt_crm.services.meta.requests.get', return_value=respuesta) as get:
            meta.procesar(self.env, payload)
            meta.procesar(self.env, payload)
        self.assertEqual(get.call_count, 1)
        lead = self.Lead.search([('adt_ref_externa', '=', '777')])
        self.assertEqual(lead.adt_canal, 'facebook')
        self.assertEqual(lead.adt_documento, '40404040')
        self.assertEqual(lead.adt_celular, '922333444')
        self.assertEqual(lead.campaign_id.name, 'Campaña motos diciembre')

    def test_facebook_error_queda_en_log(self):
        payload = {'object': 'page', 'entry': [{'changes': [{'field': 'leadgen', 'value': {'leadgen_id': '888'}}]}]}
        meta.procesar(self.env, payload)  # sin token configurado
        log = self.env['adt.crm.webhook.log'].search([('ref', '=', '888')])
        self.assertEqual(log.estado, 'error')
