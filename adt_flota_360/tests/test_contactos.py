from unittest.mock import patch

from odoo.tests.common import SavepointCase, tagged


@tagged('post_install', '-at_install')
class TestContactos(SavepointCase):
    """Contactos de Flota 360: lista con filtros y alta / edición de personas y empresas."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.F = cls.env['adt.flota360']
        cls.distrito = cls.env['l10n_pe.res.city.district'].search([('code', '=', '150122')])
        cls.base = {'document_number': '71230001', 'nombre_completo': 'Juan', 'apellido_paterno': 'Pérez',
                    'apellido_materno': 'Gómez', 'mobile': '987654321', 'street': 'Av QA 1',
                    'street2': 'Frente al parque', 'email': 'juan@qa.pe', 'occupation': 'otro',
                    'marital_status': 'soltero', 'children_count': '0', 'l10n_pe_district': str(cls.distrito.id)}
        cls.empresa = {'document_number': '20100070970', 'name': 'QA SAC', 'mobile': '987654321', 'email': 'qa@qa.pe',
                       'street': 'Av QA 1', 'street2': 'Piso 2', 'l10n_pe_district': str(cls.distrito.id)}

    def _guardar(self, partner_id=None, empresa=False, **vals):
        with patch('odoo.addons.adt_clientes_extension.models.res_partner.AdtDocumentoConsulta.adt_ultima_valida',
                   return_value=False):
            return self.F.contactos_guardar(dict(self.empresa if empresa else self.base, **vals),
                                            partner_id=partner_id, empresa=empresa)

    def _fila(self, partner_id, **kw):
        return next((i for i in self.F.contactos_lista(**kw)['items'] if i['id'] == partner_id), None)

    def test_persona_se_guarda_con_las_reglas_de_cliente(self):
        res = self._guardar()
        p = self.env['res.partner'].browse(res['id'])
        self.assertEqual(p.name, 'Juan Pérez Gómez')
        self.assertEqual((p.vat, p.nationality, p.is_company, p.adt_cliente), ('71230001', 'peruana', False, True))
        self.assertEqual(p.l10n_latam_identification_type_id, self.env.ref('l10n_pe.it_DNI'))
        self.assertEqual(p.zip, '150122')
        fila = self._fila(p.id, buscar='7123 0001')
        self.assertEqual((fila['tipo_documento'], fila['faltantes'], fila['empresa']), ('DNI', [], False))

    def test_errores_por_campo_y_duplicado(self):
        res = self._guardar(mobile='123', apellido_paterno='')
        self.assertEqual({e['field'] for e in res['errores']}, {'mobile', 'apellido_paterno'})
        self.assertFalse(self.env['res.partner'].search([('document_number', '=', '71230001')]))
        primero = self._guardar()
        res = self._guardar(nombre_completo='Otro')
        self.assertEqual(res['errores'][0]['partner_id'], primero['id'])
        self.assertEqual(self._guardar(document_number='7123')['errores'][0]['field'], 'document_number')

    def test_todo_es_obligatorio_salvo_el_telefono_fijo(self):
        res = self._guardar(street='', l10n_pe_district='', email='', marital_status='')
        self.assertEqual({e['field'] for e in res['errores']}, {'street', 'l10n_pe_district', 'email', 'marital_status'})
        self.assertIn('id', self._guardar(phone=''))

    def test_editar_y_filtro_de_incompletos(self):
        # Un cliente que llegó incompleto por otro canal se completa desde aquí.
        with patch('odoo.addons.adt_clientes_extension.models.res_partner.AdtDocumentoConsulta.adt_ultima_valida',
                   return_value=False):
            pid = self.env['res.partner'].adt_guardar_cliente({
                k: self.base[k] for k in ('document_number', 'nombre_completo', 'apellido_paterno',
                                          'apellido_materno', 'mobile')}).id
        self.assertIn('Dirección', self._fila(pid, filtro='incompletos')['faltantes'])
        ficha = self.F.contactos_ficha(pid)
        self.assertEqual((ficha['document_number'], ficha['distrito_id']), ('71230001', False))
        self.assertEqual(self._guardar(partner_id=pid, mobile='912345678')['id'], pid)
        self.assertIsNone(self._fila(pid, filtro='incompletos'))
        ficha = self.F.contactos_ficha(pid)
        self.assertEqual((ficha['mobile'], ficha['distrito_id']), ('912345678', self.distrito.id))
        self.assertIn('Lima', ficha['distrito_nombre'])

    def test_carnet_de_extranjeria(self):
        res = self._guardar(document_number='001234567', apellido_materno='', nationality='peruana')
        self.assertEqual(res['errores'][0]['field'], 'nationality')
        pid = self._guardar(document_number='001234567', apellido_materno='', nationality='venezuela')['id']
        self.assertEqual(self._fila(pid)['tipo_documento'], 'CE')

    def test_empresa(self):
        res = self._guardar(empresa=True, document_number='20100070971', name='QA SAC')
        self.assertEqual(res['errores'][0]['field'], 'document_number')
        res = self._guardar(empresa=True, document_number='20100070970', name='')
        self.assertEqual(res['errores'][0]['field'], 'name')
        self.assertEqual({e['field'] for e in self._guardar(empresa=True, email='', street2='')['errores']},
                         {'email', 'street2'})
        pid = self._guardar(empresa=True)['id']
        p = self.env['res.partner'].browse(pid)
        self.assertEqual((p.is_company, p.vat, p.adt_cliente, p.state_id.code), (True, '20100070970', False, '15'))
        self.assertEqual(p.l10n_latam_identification_type_id, self.env.ref('l10n_pe.it_RUC'))
        self.assertEqual(self._fila(pid, tipo='empresa')['tipo_documento'], 'RUC')
        self.assertIsNone(self._fila(pid, tipo='persona'))
        res = self._guardar(empresa=True, document_number='20100070970', name='Otra SAC')
        self.assertEqual(res['errores'][0]['partner_id'], pid)
        self.assertEqual(self._guardar(partner_id=pid, document_number='20100070970', name='QA Nueva SAC')['id'], pid)
        self.assertEqual(p.name, 'QA Nueva SAC')

    def test_lista_sin_usuarios_y_distritos(self):
        ids = [i['id'] for i in self.F.contactos_lista(limite=2000)['items']]
        self.assertNotIn(self.env.user.partner_id.id, ids)
        self.assertNotIn(self.env.company.partner_id.id, ids)
        self.assertIn(self.distrito.id, [d['id'] for d in self.F.contactos_distritos('150122')])
        self.assertEqual(self.F.contactos_distritos('x'), [])
