# -*- coding: utf-8 -*-
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests.common import SavepointCase, tagged


@tagged('post_install', '-at_install')
class TestDatosFirmante(SavepointCase):
    """Aprobar el crédito toma una copia fija del firmante; el contrato y el acta la imprimen
    y nunca salen con datos en blanco."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        modelo = cls.env['fleet.vehicle.model'].create({
            'name': 'QA', 'brand_id': cls.env['fleet.vehicle.model.brand'].create({'name': 'QA'}).id})
        cls.vehiculo = cls.env['fleet.vehicle'].create({'model_id': modelo.id, 'license_plate': 'QA-FIR1'})
        cls.distrito = cls.env['l10n_pe.res.city.district'].search([('code', '=', '150122')])
        cls.cliente = cls.env['res.partner'].adt_guardar_cliente({
            'document_number': '45879632', 'nombre_completo': 'Juan', 'apellido_paterno': 'Pérez',
            'apellido_materno': 'Gómez', 'mobile': '987654321', 'street': 'Av. Larco 123',
            'l10n_pe_district': cls.distrito.code})

    def _cuenta(self, partner):
        cuenta = self.env['adt.comercial.cuentas'].create({
            'reference_no': 'QA-FIR-%s' % partner.id, 'partner_id': partner.id,
            'vehiculo_id': self.vehiculo.id, 'state': 'borrador'})
        # Con cuotas ya cargadas, aprobar no regenera el cronograma.
        self.env['adt.comercial.cuotas'].create({'cuenta_id': cuenta.id, 'name': '1', 'monto': 100,
                                                 'fecha_cronograma': fields.Date.today()})
        return cuenta

    def test_aprobar_toma_copia_fija(self):
        cuenta = self._cuenta(self.cliente)
        cuenta.aprobar_cuenta()
        self.assertEqual(cuenta.state, 'en_curso')
        self.assertEqual(cuenta.firma_doc_numero, '45879632')
        self.assertEqual(cuenta.firma_doc_tipo, 'DNI')
        self.assertEqual(cuenta.firma_distrito, 'Miraflores')
        self.assertEqual(cuenta.firma_ubigeo, '150122')
        # Un cambio posterior del contacto no altera lo firmado.
        self.cliente.street = 'Otra dirección 456'
        v = self.vehiculo._adt_report_values()
        self.assertEqual(v['num_doc'], '45879632')
        self.assertEqual(v['tipo_doc'], 'DNI')
        self.assertEqual(v['nombre'], 'JUAN PÉREZ GÓMEZ')
        self.assertEqual(v['direccion'], 'Av. Larco 123, Miraflores, Lima, Lima')

    def test_no_se_aprueba_con_datos_incompletos(self):
        incompleto = self.env['res.partner'].adt_guardar_cliente({
            'document_number': '45879633', 'nombre_completo': 'Ana', 'apellido_paterno': 'Ruiz',
            'apellido_materno': 'López', 'mobile': '987654322'})
        cuenta = self._cuenta(incompleto)
        with self.assertRaisesRegex(UserError, 'Distrito'):
            cuenta.aprobar_cuenta()
        self.assertEqual(cuenta.state, 'borrador')
        self.assertFalse(cuenta.firma_fecha)

    def test_contrato_no_se_imprime_en_blanco(self):
        antiguo = self.env['res.partner'].create({'name': 'Cliente Antiguo'})
        cuenta = self._cuenta(antiguo)
        cuenta.state = 'en_curso'  # aprobada antes de existir la copia fija
        with self.assertRaises(UserError):
            self.vehiculo.action_print_contrato_tvs()
