from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests.common import SavepointCase, tagged


@tagged('post_install', '-at_install')
class TestClienteForm(SavepointCase):
    """Alta del cliente desde el asistente de crédito: documento único, sin duplicados y sin datos perdidos."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.F = cls.env['adt.flota360']
        cls.vehiculo = cls.env['fleet.vehicle'].create({
            'model_id': cls.env['fleet.vehicle.model'].create({
                'name': 'QA', 'brand_id': cls.env['fleet.vehicle.model.brand'].create({'name': 'QA'}).id}).id,
            'license_plate': 'QA-CLI1'})
        dni = cls.env.ref('l10n_pe.it_DNI', raise_if_not_found=False)
        cls.base = {'name': 'QA CLIENTE', 'company_type': 'person', 'mobile': '987654321', 'street': 'Av QA 1'}
        if dni:
            cls.base['l10n_latam_identification_type_id'] = dni.id
        P = cls.env['res.partner']
        for campo, valor in (('occupation', 'otro'), ('nationality', 'peruana')):
            if campo in P._fields:
                cls.base[campo] = valor

    def _guardar(self, **vals):
        res = self.F.guardar('cliente', self.vehiculo.id, dict(self.base, **vals), False, {'credito': True})
        return self.env['res.partner'].browse(res['id'])

    def test_un_solo_campo_de_documento(self):
        campos = [c['name'] for s in self.F.formulario('cliente', self.vehiculo.id)['secciones'] for c in s['campos']]
        self.assertIn('vat', campos)
        self.assertNotIn('document_number', campos)

    def test_documento_se_copia(self):
        p = self._guardar(vat=' 71234567 ')
        self.assertEqual(p.vat, '71234567')
        if 'document_number' in p._fields:
            self.assertEqual(p.document_number, '71234567')
        self.assertEqual(p.mobile, '987654321')
        self.assertEqual(p.street, 'Av QA 1')

    def test_documento_obligatorio(self):
        with self.assertRaises(ValidationError):
            self._guardar(vat='')

    def test_duplicado(self):
        p = self._guardar(vat='71234568')
        with self.assertRaisesRegex(ValidationError, 'Ya existe'):
            self._guardar(vat='71234568', name='OTRO')
        p.active = False
        with self.assertRaisesRegex(ValidationError, 'archivado'):
            self._guardar(vat='71234568', name='OTRO')

    def test_editar_no_es_duplicado(self):
        p = self._guardar(vat='71234569')
        self.F.guardar('cliente', self.vehiculo.id, dict(self.base, vat='71234569', name='QA EDITADO'), p.id, {})
        self.assertEqual(p.name, 'QA EDITADO')

    def test_largo_dni(self):
        if 'l10n_latam_identification_type_id' not in self.base:
            self.skipTest('l10n_pe no instalado')
        with self.assertRaisesRegex(ValidationError, '8 dígitos'):
            self._guardar(vat='1234567')

    def test_dato_perdido_se_detecta(self):
        P = type(self.env['res.partner'])
        original = P.create

        def create_que_pierde(model, vals_list):
            rec = original(model, vals_list)
            rec.mobile = False
            return rec

        with patch.object(P, 'create', create_que_pierde):
            with self.assertRaisesRegex(ValidationError, 'Celular'):
                self._guardar(vat='71234570')
