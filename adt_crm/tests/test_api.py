# -*- coding: utf-8 -*-
import json
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

from odoo.addons.mail.tests.common import mail_new_test_user

from .common import aislar_datos


@tagged('post_install', '-at_install', 'adt_crm')
class TestApi(HttpCase):

    def setUp(self):
        super().setUp()
        aislar_datos(self.env)
        self.asesora = mail_new_test_user(self.env, login='asesora_api', name='Asesora API',
                                          groups='base.group_user,sales_team.group_sale_salesman')
        self.otra = mail_new_test_user(self.env, login='otra_api', name='Otra asesora',
                                       groups='base.group_user,sales_team.group_sale_salesman')
        self.sin_crm = mail_new_test_user(self.env, login='sin_crm_api', name='Sin CRM', groups='base.group_user')
        Token = self.env['adt.mobile.token'].sudo()
        self.token = Token.generate_token(self.asesora.id)[1]
        self.token_sin_crm = Token.generate_token(self.sin_crm.id)[1]
        self.moto = self.env['financing.vehicle'].search([], limit=1) or self.env['financing.vehicle'].create({
            'name': 'Moto API', 'importe_financiar': 8000, 'tea': 0.6, 'cuota_inicial': 1000, 'cargo_diario': 1})

    def _post(self, ruta, params, token=None):
        resp = self.url_open('/adt_crm/mobile' + ruta, data=json.dumps({'jsonrpc': '2.0', 'params': params}),
                             headers={'Content-Type': 'application/json',
                                      'Authorization': 'Bearer %s' % (token or self.token)})
        self.assertEqual(resp.status_code, 200)
        return resp.json()['result']

    def test_flujo_app(self):
        self.assertEqual(self._post('/catalogos', {}, token='malo')['code'], 401)
        self.assertEqual(self._post('/catalogos', {}, token=self.token_sin_crm)['code'], 403)

        cat = self._post('/catalogos', {})
        self.assertTrue(cat['success'])
        self.assertEqual(cat['data']['etapas'][0]['clave'], 'nuevo')

        creada = self._post('/lead/create', {'nombres': 'Rosa', 'apellido_paterno': 'Mamani',
                                             'apellido_materno': 'Flores', 'celular': '976543210',
                                             'documento': '70123456', 'vehiculo_id': self.moto.id})
        self.assertTrue(creada['success'], creada)
        self.assertFalse(creada['duplicado'])
        lead_id = creada['data']['id']
        self.assertEqual(creada['data']['canal'], 'app')
        self.assertEqual(creada['data']['asesora']['id'], self.asesora.id)

        repetida = self._post('/lead/create', {'celular': '976 543 210'})
        self.assertTrue(repetida['duplicado'])
        self.assertEqual(repetida['data']['id'], lead_id)

        lista = self._post('/lead/list', {'buscar': '70123456'})
        self.assertEqual(lista['meta']['total'], 1)

        movida = self._post('/lead/stage', {'id': lead_id, 'etapa': 'contactado'})
        self.assertEqual(movida['data']['etapa']['clave'], 'contactado')
        self.assertEqual(self._post('/lead/stage', {'id': lead_id, 'etapa': 'ganado'})['code'], 422)

        sim = self._post('/lead/simular', {'id': lead_id, 'plazo_meses': 12})
        self.assertTrue(sim['success'], sim)
        self.assertEqual(sim['data']['oportunidad']['etapa']['clave'], 'simulado')

        tipo = self.env.ref('adt_crm.actividad_llamar')
        con_act = self._post('/lead/activity', {'id': lead_id, 'tipo_id': tipo.id, 'resumen': 'Llamar mañana'})
        actividad = [a for a in con_act['data']['actividades'] if a['resumen'] == 'Llamar mañana'][0]
        hecha = self._post('/activity/done', {'activity_id': actividad['id'], 'comentario': 'Contestó'})
        self.assertNotIn(actividad['id'], [a['id'] for a in hecha['data']['actividades']])

        cliente = self._post('/lead/crear_cliente', {'id': lead_id})
        self.assertTrue(cliente['success'], cliente)
        partner = self.env['res.partner'].browse(cliente['data']['cliente_id'])
        self.assertEqual(partner.document_number, '70123456')

        # La otra asesora no ve esta oportunidad, y no puede registrar el mismo prospecto.
        token_otra = self.env['adt.mobile.token'].sudo().generate_token(self.otra.id)[1]
        self.assertEqual(self._post('/lead/get', {'id': lead_id}, token=token_otra)['code'], 404)
        conflicto = self._post('/lead/create', {'documento': '70123456'}, token=token_otra)
        self.assertEqual(conflicto['code'], 409)

        motivo = self.env.ref('adt_crm.motivo_no_contesta')
        perdida = self._post('/lead/lost', {'id': lead_id, 'motivo_id': motivo.id})
        self.assertEqual(perdida['data']['estado'], 'perdida')
        reabierta = self._post('/lead/reopen', {'id': lead_id})
        self.assertEqual(reabierta['data']['estado'], 'abierta')

        resumen = self._post('/resumen', {})
        self.assertEqual(resumen['data']['abiertas'], 1)

    def test_formulario_web(self):
        url = '/adt_crm/public/lead'
        resp = self.url_open(url, data=json.dumps({'nombre': 'Web', 'celular': '123'}),
                             headers={'Content-Type': 'text/plain'})
        self.assertEqual(resp.status_code, 400)
        resp = self.url_open(url, data=json.dumps({'nombre': 'Carla', 'celular': '933444555', 'mensaje': 'Info'}),
                             headers={'Content-Type': 'text/plain'})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json()['nuevo'])
        lead = self.env['crm.lead'].search([('adt_celular', '=', '933444555')])
        self.assertEqual(lead.adt_canal, 'web')
        # Formulario HTML clásico (form-urlencoded) desde un dominio permitido.
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.web_origenes', 'https://adt.pe')
        resp = self.url_open(url, data={'nombre': 'Luis', 'celular': '933444558'},
                             headers={'Origin': 'https://adt.pe'})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.headers.get('Access-Control-Allow-Origin'), 'https://adt.pe')
        # Origen no permitido.
        resp = self.url_open(url, data=json.dumps({'nombre': 'X', 'celular': '933444556'}),
                             headers={'Content-Type': 'text/plain', 'Origin': 'https://malo.com'})
        self.assertEqual(resp.status_code, 403)
        # Bot (campo trampa): responde ok y no guarda.
        resp = self.url_open(url, data=json.dumps({'nombre': 'Bot', 'celular': '933444557', 'website': 'x'}),
                             headers={'Content-Type': 'text/plain'})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(self.env['crm.lead'].search([('adt_celular', '=', '933444557')]))

    def test_webhook_meta_verificacion(self):
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.meta_verify_token', 'mi-token')
        resp = self.url_open('/adt_crm/webhook/meta?hub.mode=subscribe&hub.verify_token=mi-token&hub.challenge=42')
        self.assertEqual(resp.text, '42')
        resp = self.url_open('/adt_crm/webhook/meta?hub.mode=subscribe&hub.verify_token=otro&hub.challenge=42')
        self.assertEqual(resp.status_code, 403)
        resp = self.url_open('/adt_crm/webhook/meta', data=b'{}', headers={'X-Hub-Signature-256': 'sha256=abc'})
        self.assertEqual(resp.status_code, 403)

    def test_parecidos(self):
        Lead = self.env['crm.lead']
        # También se buscan los archivados: se apartan los datos previos de la base.
        self.env.cr.execute("UPDATE crm_lead SET type = 'lead'")
        Lead.invalidate_cache()
        suyo = Lead.create({'contact_name': 'Zósimo Güimaráes Ñaupari', 'mobile': '955667788', 'user_id': self.otra.id})
        mio = Lead.create({'contact_name': 'Rosa Mamani Flores', 'mobile': '976543210', 'user_id': self.asesora.id})
        buscar = lambda **p: self._post('/lead/parecidos', p)['data']
        # Sin tildes, con errores de escritura, en otro orden y con un nombre de más.
        for nombre in ('zosimo guimaraez', 'Guimaraes Zozimo', 'ZOSIMO LUIS GUIMARAES ÑAUPARI'):
            res = buscar(nombre=nombre)
            self.assertEqual([r['id'] for r in res], [suyo.id], nombre)
        self.assertEqual(res[0]['asesora']['nombre'], 'Otra asesora')
        self.assertEqual(res[0]['coincide'], 'nombre')
        self.assertIs(res[0]['visible'], False)
        self.assertEqual(res[0]['celular'], '•••788')
        # Solo el nombre de pila, u otro apellido: no es la misma persona.
        self.assertEqual(buscar(nombre='Zosimo'), [])
        self.assertEqual(buscar(nombre='Zosimo Huaman'), [])
        # El celular manda aunque el nombre sea otro; lo propio se ve completo.
        res = buscar(nombre='zosimo guimaraes', celular='+51 976 543 210')
        self.assertEqual([r['id'] for r in res], [mio.id, suyo.id])
        self.assertEqual((res[0]['coincide'], res[0]['visible'], res[0]['celular']), ('celular', True, '976543210'))
        self.assertEqual(buscar(celular='976543210', id=mio.id), [])
        # Los perdidos también cuentan: alguien ya lo atendió.
        suyo.active = False
        self.assertEqual(buscar(nombre='Zosimo Guimaraes', celular='955667788')[0]['estado'], 'perdida')

    def test_cambiar_fecha(self):
        lead_id = self._post('/lead/create', {'nombre': 'Zósimo Ñaupari', 'celular': '976543210'})['data']['id']
        actividad = self._post('/lead/get', {'id': lead_id})['data']['proxima_actividad']['id']
        manana = fields.Date.to_string(fields.Date.today() + timedelta(days=2))
        res = self._post('/activity/reschedule', {'activity_id': actividad, 'fecha': manana})
        self.assertEqual(res['data']['proxima_actividad']['fecha'], manana)
        self.assertEqual(self._post('/activity/reschedule', {'activity_id': actividad, 'fecha': '2020-01-01'})['code'], 422)
        self.env['crm.lead'].browse(lead_id).user_id = self.otra
        self.assertEqual(self._post('/activity/reschedule', {'activity_id': actividad, 'fecha': manana})['code'], 404)
