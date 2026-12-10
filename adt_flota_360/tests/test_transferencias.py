# -*- coding: utf-8 -*-
import base64
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user
from odoo.tests.common import SavepointCase, tagged


@tagged('post_install', '-at_install')
class TestTransferencias(SavepointCase):
    """Vista 9 de Flota 360: transferencia vehicular, de candidato a completado."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.usuario = new_test_user(cls.env, login='f360_trf_user', groups='base.group_user,fleet.fleet_group_user')
        cls.ajeno = new_test_user(cls.env, login='f360_trf_ajeno', groups='base.group_user')
        brand = cls.env['fleet.vehicle.model.brand'].create({'name': 'TVS TRF'})
        modelo = cls.env['fleet.vehicle.model'].create({'name': 'Apache TRF', 'brand_id': brand.id})
        hoy = fields.Date.today()

        cls.cliente_pagado = cls.env['res.partner'].create({'name': 'Cliente Pagado TRF', 'vat': '70000001', 'mobile': '999111222'})
        cls.moto_pagada = cls.env['fleet.vehicle'].create({'model_id': modelo.id, 'license_plate': 'TRF-001', 'vin_sn': 'CH-TRF-001'})
        cls.cuenta_pagada = cls.env['adt.comercial.cuentas'].create({
            'partner_id': cls.cliente_pagado.id, 'company_id': cls.company.id, 'vehiculo_id': cls.moto_pagada.id,
            'reference_no': 'QA-TRF-PAG', 'state': 'pagado'})

        cls.cliente_curso = cls.env['res.partner'].create({'name': 'Cliente Por Terminar TRF', 'vat': '70000002'})
        cls.moto_curso = cls.env['fleet.vehicle'].create({'model_id': modelo.id, 'license_plate': 'TRF-002', 'vin_sn': 'CH-TRF-002'})
        cls.cuenta_curso = cls.env['adt.comercial.cuentas'].create({
            'partner_id': cls.cliente_curso.id, 'company_id': cls.company.id, 'vehiculo_id': cls.moto_curso.id,
            'reference_no': 'QA-TRF-CUR', 'state': 'en_curso'})
        cls.env['adt.comercial.cuotas'].create({
            'cuenta_id': cls.cuenta_curso.id, 'monto': 150, 'company_id': cls.company.id,
            'fecha_cronograma': hoy + timedelta(days=20)})

        cls.F360 = cls.env['adt.flota360'].with_user(cls.usuario)
        cls.pdf = base64.b64encode(b'%PDF-1.4 prueba').decode()

    def _iniciar(self, cuenta, **kw):
        res = self.F360.tr_iniciar([cuenta.id], user_id=self.usuario.id, **kw)
        return self.env['adt.flota360.transferencia'].browse(res['creadas'])

    def _recibir(self, gestion, *codigos):
        for d in gestion.documento_ids.filtered(lambda x: x.tipo_id.codigo in codigos):
            self.F360.tr_documento(d.id, {'estado': 'recibido'})

    def test_candidatos(self):
        data = self.F360.tr_tablero(vista='candidatos', busqueda='TRF')
        grupos = {i['cuenta_id']: i['grupo'] for i in data['items']}
        self.assertEqual(grupos.get(self.cuenta_pagada.id), 'pagado')
        self.assertEqual(grupos.get(self.cuenta_curso.id), 'por_terminar')
        self.assertGreaterEqual(data['conteos']['candidatos'], 2)
        # Con gestión deja de ser candidato.
        self._iniciar(self.cuenta_pagada)
        data = self.F360.tr_tablero(vista='candidatos', busqueda='TRF')
        self.assertNotIn(self.cuenta_pagada.id, [i['cuenta_id'] for i in data['items']])

    def test_iniciar_crea_checklist_y_asigna(self):
        g = self._iniciar(self.cuenta_pagada, prioridad='1', nota='Coordinar cita')
        self.assertEqual(g.estado, 'pendiente')
        self.assertTrue(g.name.startswith('TRF-'))
        self.assertEqual(g.user_id, self.usuario)
        self.assertTrue(g.fecha_limite)
        tipos = self.env['adt.flota360.transferencia.tipo'].search([])
        self.assertEqual(len(g.documento_ids), len(tipos))
        self.assertIn('nota', g.evento_ids.mapped('tipo'))
        # No se duplica.
        res = self.F360.tr_iniciar([self.cuenta_pagada.id])
        self.assertEqual(res['creadas'], [])
        self.assertEqual(res['omitidas'], 1)

    def test_ciclo_completo(self):
        g = self._iniciar(self.cuenta_pagada)
        res = self.F360.tr_mover([g.id], 'documentos')
        self.assertEqual(res['ok'], [g.id])
        # Faltan los documentos que se exigen para el levantamiento.
        res = self.F360.tr_mover([g.id], 'levantamiento')
        self.assertEqual(res['ok'], [])
        self.assertIn('DNI', res['errores'][0]['mensaje'])
        self._recibir(g, 'dni', 'contrato', 'pagos')
        self.assertEqual(self.F360.tr_mover([g.id], 'levantamiento')['ok'], [g.id])
        self.assertEqual(g.lev_fecha_solicitud, fields.Date.today())

        # Archivo: queda recibido y se puede descargar.
        doc = g.documento_ids.filtered(lambda d: d.tipo_id.codigo == 'no_adeudo')
        detalle = self.F360.tr_documento(doc.id, {'archivo': self.pdf, 'archivo_nombre': 'no_adeudo.pdf'})
        info = next(d for d in detalle['documentos'] if d['id'] == doc.id)
        self.assertEqual(info['estado'], 'recibido')
        self.assertTrue(info['pdf'])

        self._recibir(g, 'levantamiento', 'tive', 'gps', 'gastos')
        detalle = self.F360.tr_detalle(g.id)
        self.assertEqual(detalle['siguiente']['codigo'], 'notaria')
        self.assertEqual(detalle['siguiente']['faltan'], [])
        self.assertEqual(self.F360.tr_mover([g.id], 'notaria')['ok'], [g.id])

        self.F360.tr_guardar(g.id, {'notaria': 'Notaría QA', 'costo_notaria': '120.5', 'costo_sunarp': 30, 'gastos_pagados': True})
        self.assertEqual(g.costo_total, 150.5)
        self.assertEqual(g.gastos_fecha_pago, fields.Date.today())

        self._recibir(g, 'acta')
        self.assertEqual(self.F360.tr_mover([g.id], 'sunarp')['ok'], [g.id])
        self.assertEqual(g.notaria_fecha_firma, fields.Date.today())
        # Un título observado detiene el avance.
        self.F360.tr_guardar(g.id, {'sunarp_observado': True, 'sunarp_observacion': 'Falta firma'})
        self._recibir(g, 'tive_nueva')
        self.assertTrue(self.F360.tr_mover([g.id], 'entrega')['errores'])
        self.F360.tr_guardar(g.id, {'sunarp_observado': False})
        self.assertEqual(self.F360.tr_mover([g.id], 'entrega')['ok'], [g.id])
        self._recibir(g, 'cargo')
        self.assertEqual(self.F360.tr_mover([g.id], 'completado')['ok'], [g.id])
        self.assertEqual(g.fecha_completado, fields.Date.today())
        self.assertEqual(g.entrega_fecha, fields.Date.today())
        self.assertIsNone(self.F360.tr_detalle(g.id)['siguiente'])
        self.assertIn('etapa', g.evento_ids.mapped('tipo'))

    def test_credito_por_terminar_no_pasa_de_documentos(self):
        g = self._iniciar(self.cuenta_curso)
        self.assertEqual(self.F360.tr_mover([g.id], 'documentos')['ok'], [g.id])
        for d in g.documento_ids:
            d.estado = 'no_aplica'
        res = self.F360.tr_mover([g.id], 'levantamiento')
        self.assertIn('cuotas', res['errores'][0]['mensaje'])
        self.assertEqual(g.estado, 'documentos')

    def test_asignar_anular_reabrir_bitacora(self):
        g = self._iniciar(self.cuenta_pagada)
        limite = fields.Date.to_string(fields.Date.today() + timedelta(days=5))
        self.F360.tr_asignar([g.id], user_id=None, fecha_limite=limite)
        self.assertFalse(g.user_id)
        self.assertEqual(fields.Date.to_string(g.fecha_limite), limite)
        with self.assertRaises(UserError):
            self.F360.tr_anular([g.id], '')
        self.F360.tr_anular([g.id], 'Ya transferido antes')
        self.assertEqual(g.estado, 'anulado')
        self.F360.tr_reabrir(g.id)
        self.assertEqual(g.estado, 'pendiente')
        d = self.F360.tr_evento(g.id, 'llamada', 'Se llamó al cliente', 'Viene el lunes')
        self.assertEqual(d['eventos'][0]['tipo'], 'llamada')
        self.assertEqual(d['eventos'][0]['resultado'], 'Viene el lunes')

    def test_tablero_filtros_e_impresion(self):
        g = self._iniciar(self.cuenta_pagada)
        data = self.F360.tr_tablero(vista='gestion', busqueda='TRF-001')
        self.assertEqual([i['id'] for i in data['items']], g.ids)
        self.assertEqual(self.F360.tr_ids_vista(vista='pendiente', responsable='yo', busqueda='TRF'), g.ids)
        g.fecha_limite = fields.Date.today() - timedelta(days=1)
        data = self.F360.tr_tablero(vista='gestion', filtro='vencidas', busqueda='TRF')
        self.assertTrue(data['items'][0]['vencida'])
        for formato in ('ficha', 'relacion'):
            accion = self.F360.tr_imprimir(g.ids, formato)
            self.assertEqual(accion['type'], 'ir.actions.report')
            html = self.env['ir.actions.report']._get_report_from_name(accion['report_name'])._render_qweb_html(g.ids)[0]
            self.assertIn(b'Cliente Pagado TRF', html)

    def test_detalle_candidato_y_acceso(self):
        d = self.F360.tr_detalle_cuenta(self.cuenta_curso.id)
        self.assertEqual(d['tipo'], 'candidato')
        self.assertFalse(d['terminado'])
        self.assertEqual(d['vehiculo']['placa'], 'TRF-002')
        self.assertEqual(len(d['credito']['cronograma']), 1)
        with self.assertRaises(AccessError):
            self.env['adt.flota360'].with_user(self.ajeno).tr_tablero()
