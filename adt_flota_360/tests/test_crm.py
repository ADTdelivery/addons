# -*- coding: utf-8 -*-
import unittest

from odoo.exceptions import UserError
from odoo.tests import new_test_user
from odoo.tests.common import SavepointCase, tagged


@tagged('post_install', '-at_install')
class TestCrmComercial(SavepointCase):
    """Vista 10 de Flota 360: CRM comercial sobre las oportunidades de adt_crm."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'crm.lead' not in cls.env or 'adt_canal' not in cls.env['crm.lead']._fields:
            raise unittest.SkipTest('adt_crm no está instalado')
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, mail_notrack=True))
        grupos = 'base.group_user,fleet.fleet_group_user,sales_team.group_sale_salesman'
        cls.asesora = new_test_user(cls.env, login='f360_crm_asesora', name='Asesora F360', groups=grupos)
        cls.otra = new_test_user(cls.env, login='f360_crm_otra', name='Otra F360', groups=grupos)
        cls.jefa = new_test_user(cls.env, login='f360_crm_jefa', name='Jefa F360',
                                 groups=grupos + ',sales_team.group_sale_salesman_all_leads')
        cls.F360 = cls.env['adt.flota360'].with_user(cls.asesora)
        cls.moto = cls.env['financing.vehicle'].search([], limit=1) or cls.env['financing.vehicle'].create({
            'name': 'Moto F360', 'importe_financiar': 8000, 'tea': 0.6, 'cuota_inicial': 1000, 'cargo_diario': 1})

    def _crear(self, **valores):
        base = {'documento': '41234567', 'celular': '987000111', 'nombres': 'Rosa', 'apellido_paterno': 'Quispe',
                'vehiculo_id': self.moto.id, 'canal': 'whatsapp'}
        base.update(valores)
        res = self.F360.crm_guardar(base)
        self.assertTrue(res.get('creada'), res)
        return self.env['crm.lead'].browse(res['id'])

    def test_crear_tablero_y_detalle(self):
        lead = self._crear()
        self.assertEqual(lead.stage_id.adt_clave, 'nuevo')
        self.assertEqual(lead.user_id, self.asesora, 'Por defecto la crea para quien la registra')
        self.assertEqual(lead.adt_vehiculo_id, self.moto)

        tablero = self.F360.crm_tablero()
        self.assertTrue(tablero['instalado'])
        self.assertEqual([c['clave'] for c in tablero['columnas']],
                         ['nuevo', 'contactado', 'simulado', 'evaluacion', 'expediente', 'aprobado'])
        nuevo = tablero['columnas'][0]
        self.assertIn(lead.id, [i['id'] for i in nuevo['items']])
        tarjeta = next(i for i in nuevo['items'] if i['id'] == lead.id)
        self.assertEqual(tarjeta['canal'], 'whatsapp')
        self.assertEqual(tarjeta['moto'], self.moto.name)

        lista = self.F360.crm_tablero(vista='abiertas', modo='lista', busqueda='41234567')
        self.assertEqual([i['id'] for i in lista['items']], [lead.id])

        d = self.F360.crm_detalle(lead.id)
        self.assertEqual(d['prospecto']['documento'], '41234567')
        self.assertEqual(d['estado'], 'abierta')
        self.assertIn('simulaciones', d['proceso'])

        cat = self.F360.crm_catalogos()
        self.assertIn(self.asesora.id, [u['id'] for u in cat['usuarios']])
        self.assertTrue(cat['motivos'])

    def test_duplicado_se_avisa(self):
        lead = self._crear()
        res = self.F360.crm_guardar({'documento': '41234567', 'nombres': 'Rosa'})
        self.assertEqual(res['duplicado']['id'], lead.id)
        forzada = self.F360.crm_guardar({'documento': '41234567', 'nombres': 'Rosa'}, forzar=True)
        self.assertTrue(forzada['creada'])
        with self.assertRaises(UserError):
            self.F360.crm_guardar({'canal': 'web'})

    def test_mover_perder_reabrir(self):
        lead = self._crear()
        self.F360.crm_mover([lead.id], 'evaluacion')
        self.assertEqual(lead.stage_id.adt_clave, 'evaluacion')
        self.F360.crm_mover([lead.id], 'contactado')
        self.assertEqual(lead.stage_id.adt_clave, 'contactado', 'A mano también se puede retroceder')
        with self.assertRaises(UserError):
            self.F360.crm_mover([lead.id], 'ganado')

        motivo = self.env['crm.lost.reason'].search([], limit=1)
        self.F360.crm_perder([lead.id], motivo.id, 'Compró al contado en otra tienda')
        self.assertFalse(lead.active)
        perdidas = self.F360.crm_tablero(vista='perdidas')
        self.assertIn(lead.id, [i['id'] for i in perdidas['items']])
        self.assertTrue(next(i for i in perdidas['items'] if i['id'] == lead.id)['perdida'])

        self.F360.crm_reabrir(lead.id)
        self.assertTrue(lead.active)

    def test_actividades_y_bitacora(self):
        lead = self._crear()
        tipo = self.env.ref('adt_crm.actividad_llamar')
        self.F360.crm_actividad(lead.id, tipo.id, resumen='Llamar para coordinar visita')
        d = self.F360.crm_detalle(lead.id)
        self.assertEqual(len(d['actividades']), 1)
        self.F360.crm_actividad_hecha(d['actividades'][0]['id'], 'Viene el lunes')
        self.assertFalse(lead.activity_ids)

        self.F360.crm_nota(lead.id, 'Le interesa la moto', 'llamada')
        d = self.F360.crm_detalle(lead.id)
        self.assertTrue(any(e['tipo'] == 'llamada' and 'Le interesa' in e['texto'] for e in d['historial']))

        self.F360.crm_guardar({'inicial': '1500', 'perfil': 'mototaxista'}, lead_id=lead.id)
        self.assertEqual(lead.adt_inicial_disponible, 1500)
        self.assertEqual(lead.adt_perfil, 'mototaxista')

    def test_alcance_por_asesora(self):
        mia = self._crear()
        ajena = self.env['adt.flota360'].with_user(self.otra).crm_guardar(
            {'documento': '49999999', 'nombres': 'Pedro', 'celular': '911222333'}, forzar=True)['id']
        ids = [i['id'] for c in self.F360.crm_tablero()['columnas'] for i in c['items']]
        self.assertIn(mia.id, ids)
        self.assertNotIn(ajena, ids, 'Una asesora solo ve sus oportunidades')
        with self.assertRaises(UserError):
            self.F360.crm_detalle(ajena)

        jefa = self.env['adt.flota360'].with_user(self.jefa).crm_tablero()
        ids = [i['id'] for c in jefa['columnas'] for i in c['items']]
        self.assertTrue({mia.id, ajena} <= set(ids))
        self.assertTrue(jefa['ve_todo'])

    def test_acciones_de_adt_crm(self):
        lead = self._crear()
        res = self.F360.crm_accion(lead.id, 'simular')
        self.assertEqual(res['accion']['target'], 'new')
        self.assertEqual(res['accion']['context']['default_lead_id'], lead.id)
        res = self.F360.crm_accion(lead.id, 'formulario')
        self.assertEqual(res['accion']['res_id'], lead.id)
        with self.assertRaises(UserError):
            self.F360.crm_accion(lead.id, 'borrar')
