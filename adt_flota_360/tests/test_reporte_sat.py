# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests.common import SavepointCase, new_test_user, tagged

from ..models.flota_360_reporte_sat import dia_reporte


@tagged('post_install', '-at_install')
class TestReporteSat(SavepointCase):
    """Reporte diario de papeletas: nuevas, las que ya estaban, las que salieron y días sin consulta."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'adt.papeleta.sat.import' not in cls.env:
            return
        cls.env.user.groups_id |= cls.env.ref('adt_comercial.group_access_adt_comercial_gerencia')
        cls.service = cls.env['adt.flota360']
        brand = cls.env['fleet.vehicle.model.brand'].create({'name': 'TVS REP'})
        modelo = cls.env['fleet.vehicle.model'].create({'name': 'King REP', 'brand_id': brand.id})
        crear = lambda placa, razon: cls.env['fleet.vehicle'].create({
            'model_id': modelo.id, 'license_plate': placa, 'razon_social': razon})
        cls.adt = crear('RP-1001', 'adt')
        cls.dkirjm = crear('RP-1002', 'adt_dkirjm')
        cls.dia2 = fields.Date.today() - timedelta(days=3)
        cls.dia1 = cls.dia2 - timedelta(days=1)

    def setUp(self):
        super().setUp()
        if 'adt.papeleta.sat.import' not in self.env:
            self.skipTest('adt_papeletas no está instalado')

    def _consulta(self, dia, placa, papeletas, estado=None, hora=None):
        """Consulta hecha a medianoche de Lima (05:00 UTC) del día indicado."""
        cuando = hora or datetime.combine(dia, time(5, 0))
        return self.env['adt.papeleta.sat.import'].registrar({
            'placa': placa, 'consultado_en': cuando.isoformat() + '+00:00',
            'estado': estado or ('con_papeletas' if papeletas else 'sin_papeletas'),
            'papeletas': [{'numero_papeleta': n, 'codigo_falta': 'M03', 'fecha_infraccion': '01/02/2024',
                           'importe': str(m), 'deuda': str(m), 'estado': e} for n, m, e in papeletas],
        })

    def _placa(self, rep, placa):
        return next((g for g in rep['placas'] if g['placa'] == placa), None)

    def test_dia_del_reporte(self):
        self.assertEqual(str(dia_reporte(datetime(2026, 11, 21, 0, 59))), '2026-11-20')  # 19:59 del 20
        self.assertEqual(str(dia_reporte(datetime(2026, 11, 21, 4, 0))), '2026-11-21')   # 23:00 del 20
        self.assertEqual(str(dia_reporte(datetime(2026, 11, 21, 13, 7))), '2026-11-21')  # 08:07 del 21

    def test_nuevas_y_anteriores(self):
        self._consulta(self.dia1, 'RP1001', [('T1', 100.0, 'Pendiente')])
        self._consulta(self.dia1, 'RP1002', [])
        self._consulta(self.dia2, 'RP1001', [('T1', 150.0, 'Resolución Coactiva')])
        self._consulta(self.dia2, 'RP1002', [('T2', 44.0, 'Pendiente')])
        rep = self.service.reporte_papeletas(str(self.dia2))
        antes, nueva = self._placa(rep, 'RP1001'), self._placa(rep, 'RP1002')
        self.assertEqual((antes['grupo'], antes['razon'], antes['total']), ('antes', 'adt', 150.0))
        self.assertEqual(antes['papeletas'][0]['tipo'], 'coactiva')
        self.assertEqual((nueva['grupo'], nueva['primera'], nueva['razon']), ('nueva', True, 'adt_dkirjm'))
        self.assertEqual((rep['monitoreadas']['adt'], rep['monitoreadas']['adt_dkirjm']), (1, 1))

        # El reporte del día anterior conserva el monto y el estado que tenía ese día.
        previo = self.service.reporte_papeletas(str(self.dia1))
        self.assertEqual(self._placa(previo, 'RP1001')['total'], 100.0)
        self.assertEqual(self._placa(previo, 'RP1001')['grupo'], 'nueva')
        self.assertIsNone(self._placa(previo, 'RP1002'))

    def test_otra_papeleta_en_placa_que_ya_tenia(self):
        self._consulta(self.dia1, 'RP1001', [('T1', 100.0, 'Pendiente')])
        self._consulta(self.dia2, 'RP1001', [('T1', 100.0, 'Pendiente'), ('T3', 22.0, 'Pendiente')])
        g = self._placa(self.service.reporte_papeletas(str(self.dia2)), 'RP1001')
        self.assertEqual((g['grupo'], g['primera'], g['nuevas'], g['total']), ('nueva', False, 1, 122.0))

    def test_dejo_de_figurar(self):
        self._consulta(self.dia1, 'RP1001', [('T1', 100.0, 'Pendiente')])
        self._consulta(self.dia2, 'RP1001', [])
        g = self._placa(self.service.reporte_papeletas(str(self.dia2)), 'RP1001')
        self.assertEqual((g['grupo'], g['total'], g['salieron'][0]['numero']), ('salio', 0, 'T1'))

    def test_sin_consulta_o_con_falla_muestra_lo_ultimo(self):
        self._consulta(self.dia1, 'RP1001', [('T1', 100.0, 'Pendiente')])
        rep = self.service.reporte_papeletas(str(self.dia2))
        self.assertFalse(rep['consulta']['hubo'])
        self.assertEqual(self._placa(rep, 'RP1001')['grupo'], 'antes')

        self._consulta(self.dia2, 'RP1001', [], estado='error')
        rep = self.service.reporte_papeletas(str(self.dia2))
        self.assertTrue(rep['consulta']['hubo'])
        self.assertIn('RP1001', [f['placa'] for f in rep['sin_consultar']])
        g = self._placa(rep, 'RP1001')
        self.assertEqual(g['total'], 100.0)
        self.assertTrue(g['papeletas'][0]['consultada'])

    def test_placas_sin_consultar(self):
        ayer = fields.Datetime.now() - timedelta(days=2)
        self._consulta(None, 'RP1001', [('T1', 100.0, 'Pendiente')], hora=ayer)
        Ejecucion = self.env['adt.papeleta.sat.ejecucion']
        corrida = Ejecucion._crear([{'placa': 'RP1001', 'vehicle_id': self.adt.id}, {'placa': 'RP1002', 'vehicle_id': self.dkirjm.id}])
        corrida._tomar()
        corrida.linea_ids[0]._aplicar_resultado({'estado': 'error', 'mensaje': 'CapSolver: ERROR_CAPTCHA_UNSOLVABLE'}, None)
        corrida._cerrar('fallida', error='El monitor dejó de responder')
        rep = self.service.reporte_papeletas()
        f = {x['placa']: x for x in rep['sin_consultar']}
        self.assertEqual((f['RP1001']['motivo'], f['RP1001']['razon'], f['RP1001']['papeletas'], bool(f['RP1001']['ultima'])),
                         ('No se pudo resolver el captcha del SAT', 'adt', 1, True))
        self.assertIn('No se llegó a consultar', f['RP1002']['motivo'])
        self.assertFalse(f['RP1002']['ultima'])
        self.assertIn('El monitor dejó de responder', [p['error'] for p in rep['consulta']['problemas']])
        hoy = next(h for h in rep['historial'] if h['fecha'] == rep['fecha'])
        self.assertEqual(hoy['sin_consultar'], len(rep['sin_consultar']))

        self.assertEqual(self.service.sat_novedades()['consultas'], len(rep['sin_consultar']))

        datos = {'fecha': rep['fecha'], 'razon': None, 'placas': ['RP1002'], 'filtro': '', 'solo': 'sin_consultar'}
        html = self.env.ref('adt_flota_360.action_report_papeletas_diario')._render_qweb_html([], data=datos)[0].decode()
        self.assertIn('RP1002', html)
        self.assertNotIn('RP1001', html)
        self.assertNotIn('TOTAL A PAGAR', html)

        # Si más tarde se consulta bien, sale de la lista.
        self._consulta(None, 'RP1002', [], hora=fields.Datetime.now())
        rep = self.service.reporte_papeletas()
        self.assertNotIn('RP1002', [x['placa'] for x in rep['sin_consultar']])
        hoy = next(h for h in rep['historial'] if h['fecha'] == rep['fecha'])
        self.assertEqual(hoy['sin_consultar'], len(rep['sin_consultar']))

    def test_pdf_respeta_placas_y_razon(self):
        self._consulta(self.dia2, 'RP1001', [('T1', 100.0, 'Pendiente')])
        self._consulta(self.dia2, 'RP1002', [('T2', 44.0, 'Pendiente')])
        datos = {'fecha': str(self.dia2), 'razon': 'adt', 'placas': ['RP1001'], 'filtro': ''}
        html = self.env.ref('adt_flota_360.action_report_papeletas_diario')._render_qweb_html([], data=datos)[0].decode()
        self.assertIn('RP1001', html)
        self.assertNotIn('RP1002', html)
        self.assertIn('CORPORACION ADT S.A.C', html)
        self.assertIn('S/ 100.00', html)

    def test_indicadores(self):
        hoy = fields.Datetime.now() - timedelta(minutes=5)
        self._consulta(None, 'RP1001', [('T1', 100.0, 'Pendiente'), ('T2', 50.0, 'Resolución Coactiva')], hora=hoy)
        self._consulta(None, 'RP1001', [('T2', 50.0, 'Resolución Coactiva')], hora=hoy + timedelta(minutes=1))
        d = self.service.indicadores()
        suyas = [p for p in d['pendientes'] if p['placa'] == 'RP1001']
        self.assertEqual([(p['numero'], p['tipo'], p['razon'], p['nueva']) for p in suyas], [('T2', 'coactiva', 'adt', True)])
        self.assertTrue(suyas[0]['marca'])
        self.assertGreaterEqual(self.service.sat_novedades()['reporte'], 1)
        self.assertIn(100.0, [p['monto'] for p in d['pagadas'] if p['razon'] == 'adt'])

    def test_solo_gerencia(self):
        usuario = new_test_user(self.env, login='rep_sin_gerencia', groups='base.group_user,fleet.fleet_group_user')
        with self.assertRaises(AccessError):
            self.service.with_user(usuario).reporte_papeletas()
