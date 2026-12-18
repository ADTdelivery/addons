# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from ..models.res_partner import ClienteInvalido
from ..services import json_pe


def _datos(**kw):
    datos = {
        'document_number': '45879632',
        'nombre_completo': 'Juan Carlos',
        'apellido_paterno': 'Pérez',
        'apellido_materno': 'Gómez',
        'mobile': '+51 987 654 321',
    }
    datos.update(kw)
    return datos


@tagged('post_install', '-at_install', 'adt_clientes')
class TestClienteReglas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Partner = cls.env['res.partner']
        cls.dni = cls.env.ref('l10n_pe.it_DNI')
        cls.ce = cls.env.ref('l10n_latam_base.it_fid')
        cls.miraflores_lima = cls.env['l10n_pe.res.city.district'].search([('code', '=', '150122')])
        cls.miraflores_yauyos = cls.env['l10n_pe.res.city.district'].search([('code', '=', '151021')])

    # --- Documento ---------------------------------------------------------------
    def test_dni_deriva_vat_tipo_y_nacionalidad(self):
        p = self.Partner.adt_guardar_cliente(_datos())
        self.assertTrue(p.adt_cliente)
        self.assertEqual(p.vat, '45879632')
        self.assertEqual(p.l10n_latam_identification_type_id, self.dni)
        self.assertEqual(p.nationality, 'peruana')
        self.assertEqual(p.adt_doc_fuente, 'manual')
        self.assertFalse(p.adt_doc_verificado)

    def test_ce_deriva_tipo_y_exige_nacionalidad(self):
        with self.assertRaises(ClienteInvalido) as e:
            self.Partner.adt_guardar_cliente(_datos(document_number='001077238'))
        self.assertIn('nationality', [x['field'] for x in e.exception.errores])
        p = self.Partner.adt_guardar_cliente(_datos(document_number='001077238', nationality='venezuela'))
        self.assertEqual(p.vat, '001077238')
        self.assertEqual(p.l10n_latam_identification_type_id, self.ce)
        self.assertEqual(p.nationality, 'venezuela')

    def test_ce_con_nacionalidad_peruana_se_rechaza(self):
        with self.assertRaises(ClienteInvalido):
            self.Partner.adt_guardar_cliente(_datos(document_number='001077238', nationality='peruana'))

    def test_formato_invalido(self):
        for numero in ('1234567', 'ABC12345', '1234567890123'):
            with self.assertRaises(ClienteInvalido):
                self.Partner.adt_guardar_cliente(_datos(document_number=numero))

    def test_apellido_materno_opcional_en_ce(self):
        p = self.Partner.adt_guardar_cliente(_datos(document_number='001077238', nationality='venezuela',
                                                    apellido_materno=''))
        self.assertFalse(p.apellido_materno)
        self.assertNotIn('Apellido materno', p.adt_faltantes_lista())

    def test_apellido_materno_obligatorio_en_dni(self):
        with self.assertRaises(ClienteInvalido) as e:
            self.Partner.adt_guardar_cliente(_datos(apellido_materno=''))
        self.assertIn('apellido_materno', [x['field'] for x in e.exception.errores])

    def test_duplicado_por_vat_o_documento(self):
        # Contacto creado por un canal antiguo, solo con vat (sin reglas).
        self.Partner.with_context(adt_sin_reglas=True).create({'name': 'Antiguo', 'vat': '45879632',
                                                             'l10n_latam_identification_type_id': self.dni.id})
        with self.assertRaises(ClienteInvalido) as e:
            self.Partner.adt_guardar_cliente(_datos())
        self.assertEqual(e.exception.errores[0]['code'], 'DOCUMENTO_DUPLICADO')

    def test_vat_no_se_edita_por_separado(self):
        p = self.Partner.adt_guardar_cliente(_datos())
        p.write({'vat': '99999999'})
        self.assertEqual(p.vat, '45879632')

    def test_canal_antiguo_con_document_number_queda_sincronizado(self):
        # Lo que hace hoy la app (partner/create): sin vat ni tipo.
        p = self.Partner.create({'name': 'Juan', 'document_number': '40000001', 'mobile': '987654321'})
        self.assertTrue(p.adt_cliente)
        self.assertEqual(p.vat, '40000001')
        self.assertEqual(p.l10n_latam_identification_type_id, self.dni)

    def test_canal_antiguo_solo_vat_dni(self):
        # /api/respartner/register y el simulador anterior enviaban solo `vat`.
        p = self.Partner.create({'name': 'Solo Vat', 'vat': '40000003'})
        self.assertTrue(p.adt_cliente)
        self.assertEqual(p.document_number, '40000003')
        self.assertEqual(p.l10n_latam_identification_type_id, self.dni)

    def test_ruc_de_persona_no_entra_en_reglas(self):
        ruc = self.env.ref('l10n_pe.it_RUC')
        p = self.Partner.create({'name': 'Con RUC', 'vat': '10458796322', 'l10n_latam_identification_type_id': ruc.id,
                                 'country_id': self.env.ref('base.pe').id})
        self.assertFalse(p.adt_cliente)

    # --- Nombre y teléfono -------------------------------------------------------
    def test_nombre_desde_partes(self):
        p = self.Partner.adt_guardar_cliente(_datos(nombre_completo='  Juan   Carlos '))
        p.write({'name': 'Otro Nombre'})
        p.write({'apellido_materno': 'Díaz'})
        self.assertEqual(p.name, 'Juan Carlos Pérez Díaz')

    def test_telefono_normalizado_y_copiado(self):
        p = self.Partner.adt_guardar_cliente(_datos())
        self.assertEqual(p.mobile, '987654321')
        self.assertEqual(p.phone, '987654321')
        p2 = self.Partner.adt_guardar_cliente(_datos(document_number='40000002', phone='01 234 5678'))
        self.assertEqual(p2.phone, '012345678')

    def test_celular_invalido(self):
        with self.assertRaises(ClienteInvalido):
            self.Partner.adt_guardar_cliente(_datos(mobile='12345'))

    # --- Ubicación ---------------------------------------------------------------
    def test_ubicacion_desde_ubigeo(self):
        p = self.Partner.adt_guardar_cliente(_datos(l10n_pe_district='150122', street='Av. Larco 123'))
        self.assertEqual(p.l10n_pe_district, self.miraflores_lima)
        self.assertEqual(p.city_id.l10n_pe_code, '1501')
        self.assertEqual(p.state_id.code, '15')
        self.assertEqual(p.country_id, self.env.ref('base.pe'))
        self.assertEqual(p.zip, '150122')
        self.assertEqual(p.city, 'Lima')

    def test_miraflores_de_yauyos_no_se_confunde(self):
        p = self.Partner.adt_guardar_cliente(_datos(l10n_pe_district='151021'))
        self.assertEqual(p.l10n_pe_district, self.miraflores_yauyos)
        self.assertEqual(p.city_id.name, 'Yauyos')

    # --- Formulario de Contactos ------------------------------------------------------
    def _distrito_en_formulario(self):
        from lxml import etree
        arch = self.Partner.fields_view_get(view_type='form')['arch']
        nodos = etree.fromstring(arch).xpath(
            "//div[hasclass('o_address_format')]//field[@name='l10n_pe_district']")
        self.assertTrue(nodos, 'El distrito debe estar en el bloque de dirección.')
        return nodos[0]

    def test_formulario_muestra_distrito_obligatorio(self):
        nodo = self._distrito_en_formulario()
        self.assertNotIn('domain', nodo.attrib)
        import json
        modificadores = json.loads(nodo.get('modifiers'))
        self.assertEqual(modificadores['required'], [['adt_cliente', '=', True], ['parent_id', '=', False]])

    def test_formulario_muestra_distrito_sin_vista_de_peru(self):
        # Compañía de otro país o vista de dirección distinta: el distrito sigue estando.
        self.env.ref('base.pe').address_view_id = False
        self.env.company.country_id = self.env.ref('base.pe')
        self._distrito_en_formulario()

    def test_elegir_distrito_completa_ubicacion(self):
        from odoo.tests import Form
        with Form(self.Partner) as f:
            f.document_number = '45879632'
            f.nombre_completo = 'Juan'
            f.apellido_paterno = 'Pérez'
            f.apellido_materno = 'Gómez'
            f.mobile = '987654321'
            f.occupation = 'mototaxista'
            f.street = 'Av. Larco 123'
            f.l10n_pe_district = self.miraflores_yauyos
            self.assertEqual(f.city_id.name, 'Yauyos')
            self.assertEqual(f.state_id.code, '15')
            self.assertEqual(f.zip, '151021')
        p = f.save()
        self.assertTrue(p.adt_cliente)
        self.assertFalse(p.adt_faltantes)

    def test_buscar_distrito_por_ubigeo_y_con_provincia(self):
        District = self.env['l10n_pe.res.city.district'].with_context(adt_distrito_completo=True)
        res = District.name_search('151021')
        self.assertEqual([r[0] for r in res], [self.miraflores_yauyos.id])
        self.assertEqual(res[0][1], 'Miraflores - Yauyos - Lima')
        # Fuera del selector (reportes) el nombre no cambia.
        self.assertEqual(self.miraflores_yauyos.display_name, 'Miraflores')

    def test_distrito_por_nombre_se_rechaza(self):
        with self.assertRaises(ClienteInvalido):
            self.Partner.adt_guardar_cliente(_datos(l10n_pe_district='Miraflores'))

    def test_provincia_inconsistente_se_corrige_desde_distrito(self):
        p = self.Partner.adt_guardar_cliente(_datos(l10n_pe_district='150122'))
        otra = self.env['res.city'].search([('l10n_pe_code', '=', '0101')])
        p.write({'city_id': otra.id})
        self.assertEqual(p.city_id.l10n_pe_code, '1501')

    def test_sin_distrito_no_se_asume_nada(self):
        p = self.Partner.adt_guardar_cliente(_datos())
        self.assertFalse(p.country_id)
        self.assertFalse(p.city)
        self.assertIn('Distrito', p.adt_faltantes)

    # --- Validación legal --------------------------------------------------------
    def test_validacion_legal(self):
        p = self.Partner.adt_guardar_cliente(_datos())
        with self.assertRaises(UserError):
            p.adt_validar_legal()
        p.write({'street': 'Av. Larco 123', 'l10n_pe_district': self.miraflores_lima.id})
        datos = p.adt_datos_legales()
        self.assertEqual(datos['doc_tipo'], 'DNI')
        self.assertEqual(datos['direccion_completa'], 'Av. Larco 123, Miraflores, Lima, Lima')

    # --- Fuera de alcance --------------------------------------------------------
    def test_compania_y_usuario_no_afectados(self):
        empresa = self.Partner.create({'name': 'Proveedor SAC', 'is_company': True})
        self.assertFalse(empresa.adt_cliente)
        usuario = self.env['res.users'].create({'name': 'Usuario Prueba', 'login': 'adt_test_user'})
        self.assertFalse(usuario.partner_id.adt_cliente)
        self.assertEqual(usuario.partner_id.name, 'Usuario Prueba')

    # --- Invitado de "Únete a la flota" ------------------------------------------
    def test_reutiliza_invitado_por_correo(self):
        invitado = self.Partner.create({'name': 'Juan Invitado', 'email': 'juan@example.com'})
        p = self.Partner.adt_guardar_cliente(_datos(email='juan@example.com'))
        self.assertEqual(p, invitado)
        self.assertTrue(p.adt_cliente)

    # --- json.pe -----------------------------------------------------------------
    def _consulta(self, status, cuerpo, numero='45879632'):
        self.env['ir.config_parameter'].sudo().set_param('adt.json_pe.token', 'test')

        class Resp:
            status_code = status

            def json(self_inner):
                return cuerpo

        with patch.object(json_pe.requests, 'post', return_value=Resp()):
            return self.Partner.adt_consultar_documento(numero)

    def test_consulta_encontrado_y_verificacion(self):
        r = self._consulta(200, {'success': True, 'data': {
            'nombres': 'JUAN CARLOS', 'apellido_paterno': 'PEREZ', 'apellido_materno': 'GOMEZ',
            'direccion': 'AV. LARCO 123', 'ubigeo_sunat': '150122', 'distrito': 'MIRAFLORES'}})
        self.assertEqual(r['estado'], 'encontrado')
        self.assertEqual(r['ubigeo'], '150122')
        # Al registrar, mandan los nombres de RENIEC aunque la app envíe otros.
        p = self.Partner.adt_guardar_cliente(_datos(nombre_completo='Juan'))
        self.assertEqual(p.name, 'JUAN CARLOS PEREZ GOMEZ')
        self.assertTrue(p.adt_doc_verificado)
        self.assertEqual(p.adt_doc_fuente, 'json_pe')
        with self.assertRaises(ClienteInvalido):
            self.Partner.adt_guardar_cliente({'apellido_paterno': 'Otro'}, partner_id=p.id)

    def test_consulta_ubigeo_que_no_coincide_no_se_prellena(self):
        r = self._consulta(200, {'success': True, 'data': {
            'nombres': 'ANA', 'apellido_paterno': 'RUIZ', 'apellido_materno': 'LOPEZ',
            'ubigeo_sunat': '150122', 'distrito': 'SURQUILLO'}})
        self.assertEqual(r['estado'], 'encontrado')
        self.assertEqual(r['ubigeo'], '')

    def test_consulta_no_encontrado(self):
        r = self._consulta(404, {'success': False, 'message': 'No se encontraron resultados'})
        self.assertEqual(r['estado'], 'no_encontrado')

    def test_describir_respuesta_sin_datos_personales(self):
        texto = json_pe.describir({'success': True, 'message': 'exito', 'data': {
            'numero': '45879632', 'nombres': 'JUAN CARLOS', 'direccion': 'AV. LARCO 123',
            'ubigeo': '150122', 'ubigeo_reniec': '140120'}})
        for dato in ('45879632', 'JUAN', 'LARCO'):
            self.assertNotIn(dato, texto)
        self.assertIn("'ubigeo': '150122'", texto)
        self.assertIn('nombres:str(11)', texto)

    def test_interpretar_400_422_como_no_encontrado(self):
        self.assertEqual(json_pe.interpretar(400, {'success': False, 'message': 'El dni debe ser válido'})['estado'],
                         'no_encontrado')
        self.assertEqual(json_pe.interpretar(422, None)['estado'], 'no_encontrado')

    def test_consulta_error_del_servicio(self):
        for status in (401, 402, 429, 500):
            r = self._consulta(status, None, numero='4000000%s' % (status % 10))
            self.assertEqual(r['estado'], 'error')

    def test_consulta_cliente_existente_no_llama_json_pe(self):
        # Registrado por otro vendedor (manual, sin consulta previa) y luego archivado.
        p = self.Partner.adt_guardar_cliente(_datos())
        p.active = False
        with patch.object(json_pe.requests, 'post') as post:
            r = self.Partner.adt_consultar_documento('45879632')
        post.assert_not_called()
        self.assertEqual(r['estado'], 'existente')
        self.assertEqual(r['cliente_existente']['id'], p.id)
        self.assertEqual(r['nombres'], 'Juan Carlos')
        self.assertFalse(self.env['adt.documento.consulta'].search([('numero', '=', '45879632')]))

    def test_consulta_documento_invalido(self):
        r = self.Partner.adt_consultar_documento('123')
        self.assertEqual(r['estado'], 'invalido')

    def test_interpretar_formato_lista_de_ubigeo(self):
        r = json_pe.interpretar(200, {'success': True, 'data': {
            'nombres': 'A', 'apellido_paterno': 'B', 'apellido_materno': 'C',
            'ubigeo': ['15', '1501', '150122']}})
        self.assertEqual(r['ubigeo'], '150122')

    # --- Ubigeo ------------------------------------------------------------------
    def test_catalogo_ubigeo(self):
        U = self.env['adt.ubigeo']
        self.assertIn({'codigo': '15', 'nombre': 'Lima'}, U.departamentos())
        self.assertIn('1501', [p['codigo'] for p in U.provincias('15')])
        self.assertIn('150122', [d['codigo'] for d in U.distritos('1501')])

    # --- Saneamiento -------------------------------------------------------------
    def test_saneamiento(self):
        P = self.Partner.with_context(adt_sin_reglas=True)
        solo_doc = P.create({'name': 'A B C', 'document_number': '41111111', 'nombre_completo': 'A',
                             'apellido_paterno': 'B', 'apellido_materno': 'C', 'mobile': '987654321'})
        solo_vat = P.create({'name': 'Solo Vat', 'vat': '42222222', 'l10n_latam_identification_type_id': self.dni.id})
        conflicto = P.create({'name': 'X', 'document_number': '43333333', 'vat': '44444444',
                              'l10n_latam_identification_type_id': self.dni.id})
        w = self.env['adt.saneamiento.clientes'].create({})
        w.action_simular()
        self.assertFalse(solo_doc.vat)  # simular no escribe
        w.action_aplicar()
        self.assertEqual(solo_doc.vat, '41111111')
        self.assertEqual(solo_doc.l10n_latam_identification_type_id, self.dni)
        self.assertEqual(solo_doc.phone, '987654321')
        self.assertTrue(solo_doc.adt_cliente)
        self.assertEqual(solo_vat.document_number, '42222222')
        self.assertEqual(conflicto.vat, '44444444')  # conflicto: no se toca
        self.assertIn('Documento distinto', w.resumen)

    def test_saneamiento_tipo_vat_generico(self):
        """El tipo genérico "VAT" pasa a DNI/CE aunque el contacto tenga otro problema."""
        P = self.Partner.with_context(adt_sin_reglas=True)
        generico = self.env.ref('l10n_latam_base.it_vat')
        ruc = self.env.ref('l10n_pe.it_RUC')

        def crear(**kw):
            return P.create(dict({'name': 'Antiguo', 'l10n_latam_identification_type_id': generico.id}, **kw))

        dup_doc = crear(document_number='91000004')
        dup_vat = crear(vat='91000004')
        conflicto = crear(document_number='91000005', vat='91000006')
        conflicto_mixto = crear(document_number='91000007', vat='910000071')
        ce_peruana = crear(vat='910000031', nationality='peruana')
        compania = crear(document_number='91000008', is_company=True)
        con_ruc = crear(vat='10458796322', l10n_latam_identification_type_id=ruc.id)
        ruc_generico = crear(vat='10458796323')
        w = self.env['adt.saneamiento.clientes'].create({})
        w.action_simular()
        self.assertEqual(dup_doc.l10n_latam_identification_type_id, generico)
        w.action_aplicar()
        for p in (dup_doc, dup_vat, conflicto):
            self.assertEqual(p.l10n_latam_identification_type_id, self.dni)
            self.assertFalse(p.adt_cliente)
        self.assertEqual(dup_doc.vat, '91000004')
        self.assertFalse(dup_vat.document_number)
        self.assertEqual((conflicto.document_number, conflicto.vat), ('91000005', '91000006'))
        self.assertEqual(conflicto_mixto.l10n_latam_identification_type_id, generico)
        self.assertEqual(ce_peruana.l10n_latam_identification_type_id, self.ce)
        self.assertEqual(ce_peruana.nationality, 'peruana')
        self.assertEqual(compania.l10n_latam_identification_type_id, generico)
        self.assertIn('Compañía o contacto hijo', w.resumen)
        # Un RUC no es un CE: no se toca.
        self.assertEqual(con_ruc.l10n_latam_identification_type_id, ruc)
        self.assertEqual(ruc_generico.l10n_latam_identification_type_id, generico)
        self.assertFalse(con_ruc.document_number)
