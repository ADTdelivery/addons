from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests.common import SavepointCase, tagged


@tagged('post_install', '-at_install')
class TestClienteForm(SavepointCase):
    """Alta del cliente desde Flota 360: mismo punto de entrada que la app (adt_guardar_cliente)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.F = cls.env['adt.flota360']
        cls.vehiculo = cls.env['fleet.vehicle'].create({
            'model_id': cls.env['fleet.vehicle.model'].create({
                'name': 'QA', 'brand_id': cls.env['fleet.vehicle.model.brand'].create({'name': 'QA'}).id}).id,
            'license_plate': 'QA-CLI1'})
        cls.distrito = cls.env['l10n_pe.res.city.district'].search([('code', '=', '150122')])
        cls.base = {'nombre_completo': 'Juan', 'apellido_paterno': 'Pérez', 'apellido_materno': 'Gómez',
                    'mobile': '987654321', 'street': 'Av QA 1', 'occupation': 'otro',
                    'l10n_pe_district': [cls.distrito.id, cls.distrito.name]}

    def _guardar(self, res_id=False, **vals):
        res = self.F.guardar('cliente', self.vehiculo.id, dict(self.base, **vals), res_id, {'credito': True})
        return self.env['res.partner'].browse(res['id'])

    def test_campos_del_formulario(self):
        form = self.F.formulario('cliente', self.vehiculo.id)
        campos = [c['name'] for s in form['secciones'] for c in s['campos']]
        for n in ('document_number', 'nombre_completo', 'apellido_paterno', 'apellido_materno', 'l10n_pe_district'):
            self.assertIn(n, campos)
        for n in ('vat', 'name', 'company_type', 'l10n_latam_identification_type_id', 'country_id'):
            self.assertNotIn(n, campos)
        self.assertTrue(form['consultar_documento'])

    def test_documento_se_copia_y_ubicacion_se_deduce(self):
        p = self._guardar(document_number=' 71234567 ')
        self.assertEqual(p.vat, '71234567')
        self.assertEqual(p.document_number, '71234567')
        self.assertEqual(p.name, 'Juan Pérez Gómez')
        self.assertEqual(p.city_id.name, 'Lima')
        self.assertEqual(p.state_id.code, '15')
        self.assertEqual(p.zip, '150122')
        self.assertEqual(p.phone, '987654321')

    def test_documento_obligatorio(self):
        with self.assertRaises(ValidationError):
            self._guardar(document_number='')

    def test_duplicado(self):
        p = self._guardar(document_number='71234568')
        with self.assertRaisesRegex(ValidationError, 'Ya existe'):
            self._guardar(document_number='71234568', nombre_completo='Otro')
        p.active = False
        with self.assertRaisesRegex(ValidationError, 'archivado'):
            self._guardar(document_number='71234568', nombre_completo='Otro')

    def test_editar_no_es_duplicado(self):
        p = self._guardar(document_number='71234569')
        self._guardar(res_id=p.id, document_number='71234569', nombre_completo='Juan Carlos')
        self.assertEqual(p.name, 'Juan Carlos Pérez Gómez')
        form = self.F.formulario('cliente', self.vehiculo.id, p.id)
        self.assertFalse(form['consultar_documento'])

    def test_formato_documento(self):
        with self.assertRaisesRegex(ValidationError, 'no es válido'):
            self._guardar(document_number='1234567')

    def test_consultar_documento_devuelve_selectores(self):
        res = {'estado': 'encontrado', 'documento': '71234570', 'tipo': 'dni', 'ubigeo': '150122',
               'nombres': 'JUAN', 'apellido_paterno': 'PEREZ', 'apellido_materno': 'GOMEZ'}
        with patch.object(type(self.env['res.partner']), 'adt_consultar_documento', return_value=res):
            r = self.F.consultar_documento('71234570')
        self.assertEqual(r['m2o']['l10n_pe_district'][0], self.distrito.id)
        self.assertEqual(r['m2o']['city_id'][0], self.distrito.city_id.id)

    def test_dato_perdido_se_detecta(self):
        P = type(self.env['res.partner'])
        original = P.create

        def create_que_pierde(model, vals_list):
            rec = original(model, vals_list)
            rec.with_context(adt_sin_reglas=True).street = False
            return rec

        with patch.object(P, 'create', create_que_pierde):
            with self.assertRaisesRegex(ValidationError, 'Dirección'):
                self._guardar(document_number='71234571')
