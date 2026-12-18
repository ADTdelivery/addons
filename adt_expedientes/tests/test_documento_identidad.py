# -*- coding: utf-8 -*-
import base64
import io

from PIL import Image

from odoo.tests import TransactionCase, tagged


def _png():
    out = io.BytesIO()
    Image.new('RGB', (4, 4), 'white').save(out, format='PNG')
    return base64.b64encode(out.getvalue())


@tagged('post_install', '-at_install', 'adt_expedientes')
class TestDocumentoIdentidad(TransactionCase):
    """El expediente usa solo el documento de identidad del cliente (DNI o CE)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env['res.partner']
        base = {'nombre_completo': 'Teresa', 'apellido_paterno': 'Galarza',
                'apellido_materno': 'Sánchez', 'mobile': '987654321'}
        cls.peruana = Partner.adt_guardar_cliente(dict(base, document_number='45879632'))
        cls.extranjera = Partner.adt_guardar_cliente(
            dict(base, document_number='001077238', nationality='venezuela', mobile='987654322'))
        cls.sin_datos = Partner.create({'name': 'Cliente sin documento'})
        cls.Exp = cls.env['adt.expediente']
        cls.img = _png()

    def _exp(self, cliente, **vals):
        return self.Exp.create(dict(cliente_id=cliente.id, asesora_id=self.env.user.id, **vals))

    def test_tipo_documento(self):
        self.assertEqual(self._exp(self.peruana).tipo_documento_identidad(), 'dni')
        self.assertEqual(self._exp(self.extranjera).tipo_documento_identidad(), 'ce')
        self.assertFalse(self._exp(self.sin_datos).tipo_documento_identidad())

    def test_error_foto_identidad(self):
        exp = self._exp(self.peruana)
        self.assertIsNone(exp.error_foto_identidad('foto_dni_frente'))
        self.assertIn('DNI', exp.error_foto_identidad('foto_ce_frente'))
        self.assertIsNone(exp.error_foto_identidad('foto_licencia'))
        exp = self._exp(self.extranjera)
        self.assertIsNone(exp.error_foto_identidad('foto_ce_reverso'))
        self.assertTrue(exp.error_foto_identidad('foto_dni_reverso'))
        self.assertTrue(self._exp(self.sin_datos).error_foto_identidad('foto_dni_frente'))

    def test_pdf_solo_imprime_el_documento_del_cliente(self):
        # Caso del expediente 204: peruana con fotos cargadas también en los campos de CE.
        exp = self._exp(self.peruana, foto_dni_frente=self.img, foto_dni_reverso=self.img,
                        foto_ce_frente=self.img, foto_ce_reverso=self.img)
        report = self.env['report.adt_expedientes.report_adt_expediente_pdf']
        seccion = next(s for s in report._secciones(exp) if s['num'] == '1')
        self.assertEqual([c for c, _ in seccion['imagenes']], ['foto_dni_frente', 'foto_dni_reverso'])

    def test_licencia_reverso_obligatorio_solo_en_nuevos(self):
        nuevo = self._exp(self.peruana)
        self.assertTrue(nuevo.licencia_reverso_obligatorio)
        self.assertEqual(nuevo.fotos_licencia_faltantes(), ['foto_licencia', 'foto_licencia_reverso'])
        nuevo.write({'foto_licencia': self.img})
        self.assertEqual(nuevo.fotos_licencia_faltantes(), ['foto_licencia_reverso'])
        nuevo.write({'foto_licencia_reverso': self.img})
        self.assertEqual(nuevo.fotos_licencia_faltantes(), [])
        # Expediente anterior al cambio (lo marca la migración): basta el anverso.
        antiguo = self._exp(self.extranjera, foto_licencia=self.img)
        antiguo.licencia_reverso_obligatorio = False
        self.assertEqual(antiguo.fotos_licencia_faltantes(), [])
        report = self.env['report.adt_expedientes.report_adt_expediente_pdf']
        seccion = next(s for s in report._secciones(nuevo) if s['num'] == '2')
        self.assertEqual([c for c, _ in seccion['imagenes']], ['foto_licencia', 'foto_licencia_reverso'])
