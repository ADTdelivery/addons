import base64
from datetime import timedelta

from odoo import fields
from odoo.tests.common import SavepointCase, tagged


@tagged('post_install', '-at_install')
class TestCargaCuotas(SavepointCase):
    """Carga masiva de cuotas: reparto cuotas vencidas → moras → futuras, e informe."""

    DNI = '45678912'

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= cls.env.ref('adt_comercial.group_access_adt_comercial_gerencia')
        cls.company = cls.env['res.company'].create({'name': 'QA carga cuotas', 'currency_id': cls.env.company.currency_id.id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        receivable = cls.env['account.account'].create({'name': 'QA receivable', 'code': 'QACCR',
            'user_type_id': cls.env.ref('account.data_account_type_receivable').id,
            'company_id': cls.company.id, 'reconcile': True})
        bank = cls.env['account.account'].create({'name': 'QA bank', 'code': 'QACCB',
            'user_type_id': cls.env.ref('account.data_account_type_liquidity').id, 'company_id': cls.company.id})
        cls.env['account.journal'].create({'name': 'QA bank', 'code': 'QACC', 'type': 'bank',
            'company_id': cls.company.id, 'default_account_id': bank.id,
            'inbound_payment_method_line_ids': [(0, 0, {'payment_method_id': cls.env.ref('account.account_payment_method_manual_in').id,
                'payment_account_id': bank.id})]})
        vals = {'name': 'QA cliente carga', 'vat': cls.DNI, 'property_account_receivable_id': receivable.id}
        if 'document_number' in cls.env['res.partner']._fields:
            vals['document_number'] = cls.DNI
        cls.partner = cls.env['res.partner'].create(vals)
        model = cls.env['fleet.vehicle.model'].create({'name': 'QACC model',
            'brand_id': cls.env['fleet.vehicle.model.brand'].create({'name': 'QACC brand'}).id})
        cls.vehicle = cls.env['fleet.vehicle'].create({'model_id': model.id, 'company_id': cls.company.id,
                                                       'license_plate': 'QACC01', 'driver_id': cls.partner.id})
        cls.account = cls.env['adt.comercial.cuentas'].create({'partner_id': cls.partner.id,
            'vehiculo_id': cls.vehicle.id, 'company_id': cls.company.id, 'state': 'en_curso', 'reference_no': 'QACC'})
        hoy = fields.Date.today()
        cuota = lambda n, dias, mora: cls.env['adt.comercial.cuotas'].create({  # noqa: E731
            'cuenta_id': cls.account.id, 'company_id': cls.company.id, 'name': n, 'monto': 100,
            'fecha_cronograma': hoy + timedelta(days=dias), 'mora_manual': bool(mora), 'mora_manual_monto': mora})
        # Dos cuotas vencidas con mora fija (manual) y una por vencer.
        cls.c1 = cuota('1', -60, 10)
        cls.c2 = cuota('2', -30, 5)
        cls.c3 = cuota('3', 30, 0)
        cls.service = cls.env['adt.flota360']
        cls.W = cls.env['adt.comercial.cuotas.masivas.wizard']

    def importar_csv(self, texto, nombre='extracto.csv'):
        datos = base64.b64encode(texto.encode()).decode()
        carga = self.service.cc_importar(nombre=nombre, datos=datos)
        while carga['totales']['por_procesar']:
            carga = self.service.cc_procesar(carga_id=carga['id'], limite=2)['carga']
        return self.service.cc_carga(carga_id=carga['id'])

    def importar(self, filas):
        hoy = fields.Date.today().strftime('%d/%m/%Y')
        return self.importar_csv('Fecha;Descripcion;Moneda;Monto;Numero de Operacion\n' + ''.join(
            '%s;%s;S/;%s;%s\n' % (hoy, desc, monto, op) for desc, monto, op in filas))

    def mora_registrada(self, cuota):
        return self.W._get_mora_pendiente_amount(cuota)

    def test_reparto_vencidas_luego_moras_luego_futuras(self):
        carga = self.importar([('EFECTIVO000' + self.DNI, 250, 'OP-1')])
        l = carga['lineas'][0]
        self.assertEqual(l['estado'], 'pagado')
        self.assertEqual(l['capital'], 200)
        self.assertEqual(l['mora'], 15)
        self.assertEqual(l['adelanto'], 35)
        self.assertEqual([(d['concepto'], d['cuota']) for d in l['detalle']],
                         [('capital', '1'), ('capital', '2'), ('mora', '1'), ('mora', '2'), ('adelanto', '3')])
        self.assertEqual(self.c3.saldo, 0)
        self.assertEqual(sum(self.c3.child_ids.mapped('saldo')), 65)
        self.assertEqual(self.mora_registrada(self.c1) + self.mora_registrada(self.c2), 0)
        self.assertEqual(carga['totales']['capital'], 200)
        self.assertEqual(carga['totales']['mora'], 15)

    def test_no_alcanza_para_la_cuota_abona_y_queda_debiendo(self):
        carga = self.importar([('DEP ' + self.DNI + 'DNI', 60, 'OP-2')])
        l = carga['lineas'][0]
        self.assertEqual(l['estado'], 'debe')
        self.assertEqual((l['capital'], l['mora']), (60, 0))
        self.assertEqual(sum(self.c1.child_ids.mapped('saldo')), 40)
        self.assertEqual(l['cuotas_vencidas'], 2)
        self.assertEqual(l['deuda_vencida'], 140)
        self.assertTrue(l['atencion'])

    def test_cuota_antes_que_mora_anterior(self):
        """Una mora pendiente de una cuota ya pagada no se cobra antes de la siguiente cuota vencida."""
        journal = self.env['account.journal'].search([('company_id', '=', self.company.id)], limit=1)
        self.W._pagar_capital(self.c1, 100, fields.Date.today(), 'OP-PREVIO', journal)
        self.assertEqual(self.mora_registrada(self.c1), 10)
        carga = self.importar([('EFECTIVO' + self.DNI, 100, 'OP-3')])
        l = carga['lineas'][0]
        self.assertEqual((l['capital'], l['mora']), (100, 0))
        self.assertEqual(self.c2.saldo, 0)
        self.assertEqual(self.mora_registrada(self.c1), 10)
        self.assertEqual(l['estado'], 'debe')

    def test_mora_parcial(self):
        carga = self.importar([('EFECTIVO' + self.DNI, 205, 'OP-4')])
        l = carga['lineas'][0]
        self.assertEqual((l['capital'], l['mora']), (200, 5))
        self.assertEqual(self.mora_registrada(self.c1), 5)
        self.assertEqual(l['estado'], 'debe')

    def test_deposito_igual_a_la_cuota_solo_paga_esa_cuota(self):
        carga = self.importar([('EFECTIVO' + self.DNI, 100, 'OP-6')])
        l = carga['lineas'][0]
        self.assertEqual((l['capital'], l['mora'], l['adelanto'], l['excedente']), (100, 0, 0, 0))
        self.assertEqual(self.c1.saldo, 0)
        self.assertEqual(self.c2.saldo, 100)

    def test_sobra_dinero_queda_excedente(self):
        carga = self.importar([('EFECTIVO' + self.DNI, 400, 'OP-5')])
        l = carga['lineas'][0]
        self.assertEqual((l['capital'], l['mora'], l['adelanto'], l['excedente']), (200, 15, 100, 85))
        self.assertTrue(l['atencion'])

    def test_operacion_duplicada_en_segunda_carga(self):
        self.importar([('EFECTIVO' + self.DNI, 100, 'OP-7')])
        carga = self.importar([('EFECTIVO' + self.DNI, 100, 'OP-7')])
        l = carga['lineas'][0]
        self.assertEqual((l['estado'], l['motivo']), ('problema', 'operacion_duplicada'))
        self.assertEqual(self.c2.saldo, 100)

    def test_cliente_no_encontrado_y_reintento_con_dni(self):
        carga = self.importar([('EFECTIVO00000099999999', 100, 'OP-8')])
        l = carga['lineas'][0]
        self.assertEqual(l['motivo'], 'cliente_no_encontrado')
        self.assertEqual(carga['totales']['sin_aplicar'], 100)
        res = self.service.cc_reintentar(linea_id=l['id'], documento=self.DNI)
        self.assertEqual(res['linea']['estado'], 'debe')
        self.assertEqual(res['linea']['capital'], 100)
        self.assertEqual(res['linea']['intentos'], 2)

    def test_placa_y_egreso_y_sin_identificar(self):
        carga = self.importar([
            ('DEPOSITO PLACAQACC01', 100, 'OP-9'),
            ('COMISION BANCO', -5, 'OP-10'),
            ('TRANSFERENCIA SIN DATOS', 50, 'OP-11'),
        ])
        placa, egreso, sin = carga['lineas']
        self.assertEqual((placa['tipo_doc'], placa['documento'], placa['capital']), ('placa', self.DNI, 100))
        self.assertEqual(egreso['estado'], 'egreso')
        self.assertEqual(sin['motivo'], 'sin_identificar')
        self.assertEqual(carga['totales']['egreso'], 1)

    def test_notas_revisado_y_sin_pago(self):
        carga = self.importar([('EFECTIVO00000099999999', 100, 'OP-12')])
        l = carga['lineas'][0]
        res = self.service.cc_nota(linea_id=l['id'], nota='Se llamó al banco', resuelto=True)
        self.assertTrue(res['linea']['resuelto'])
        self.assertEqual(res['carga']['totales']['atencion'], 0)
        c = self.service.cc_revisar(carga_id=carga['id'], revisado=True, nota='Todo ok')
        self.assertTrue(c['revisado'])
        sin_pago = self.service.cc_sin_pago(carga_id=carga['id'])
        self.assertIn(self.account.id, [f['cuenta_id'] for f in sin_pago['filas']])

    # ------------------------------------------------------------------ robustez

    def test_celdas_vacias_errores_y_formatos_no_frenan_la_carga(self):
        hoy = fields.Date.today()
        f = hoy.strftime('%d/%m/%Y')
        futura = (hoy + timedelta(days=30)).strftime('%d/%m/%Y')
        csv = '\n'.join([
            'Fecha;Descripcion;Moneda;Monto;Numero de Operacion',
            '%s;EFECTIVO%s;S/;#N/A;OP-R1' % (f, self.DNI),                 # 2: monto con error de Excel
            '',                                                            # 3: vacía (se ignora)
            ';;;;',                                                        # 4: vacía (se ignora)
            'xx/yy;EFECTIVO%s;S/;100;OP-R2' % self.DNI,                    # 5: fecha inválida
            '%s;EFECTIVO%s;S/;100;OP-R3' % (futura, self.DNI),             # 6: fecha futura
            'Fecha;Descripcion;Moneda;Monto;Numero de Operacion',          # 7: cabecera repetida
            '%s;EFECTIVO%s;S/;S/ 100.00;#N/A' % (f, self.DNI),            # 8: op con error → clave propia
            '%s;OTRO SIN DNI;S/;10;#N/A' % f,                              # 9: misma op con error, no es duplicada
            '%s;COMISION;S/;(5.00);OP-R4' % f,                             # 10: negativo entre paréntesis
            '%s;EFECTIVO%s;S/;99999999;OP-R5' % (f, self.DNI),             # 11: monto fuera de rango (columna corrida)
            '%s;EFECTIVO%s;S/;nan;OP-R6' % (f, self.DNI),                  # 12: NaN
        ]) + '\n'
        carga = self.importar_csv(csv)
        por_fila = {l['fila']: l for l in carga['lineas']}
        self.assertEqual(sorted(por_fila), [2, 5, 6, 7, 8, 9, 10, 11, 12])
        self.assertEqual(por_fila[2]['motivo'], 'monto_invalido')
        self.assertEqual(por_fila[5]['motivo'], 'fecha_invalida')
        self.assertEqual(por_fila[6]['motivo'], 'fecha_invalida')
        self.assertEqual(por_fila[7]['estado'], 'omitido')
        self.assertEqual(por_fila[8]['capital'], 100)
        self.assertEqual(por_fila[9]['motivo'], 'sin_identificar')
        self.assertEqual((por_fila[10]['estado'], por_fila[10]['monto']), ('egreso', -5))
        self.assertEqual(por_fila[11]['motivo'], 'monto_invalido')
        self.assertEqual(por_fila[12]['motivo'], 'monto_invalido')
        self.assertEqual(carga['totales']['por_procesar'], 0)
        # Con fecha inválida no se registra nada en caja.
        Caja = self.env['adt.comercial.egreso.caja']
        self.assertFalse(Caja.search([('numero_operacion', 'in', ('OP-R2', 'OP-R3', 'OP-R5'))]))
        # Se corrige la fecha desde el informe y se aplica.
        res = self.service.cc_reintentar(linea_id=por_fila[5]['id'], fecha=fields.Date.to_string(hoy))
        self.assertEqual(res['linea']['capital'], 100)

    def test_archivo_sin_filas(self):
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            self.importar_csv('Fecha;Descripcion;Moneda;Monto;Numero de Operacion\n\n')

    def test_por_tandas_lo_procesado_queda_guardado(self):
        datos = base64.b64encode(('Fecha,Descripcion,Moneda,Monto,Numero de Operacion\n' + ''.join(
            '%s,EFECTIVO%s,S/,10,OP-T%d\n' % (fields.Date.today().strftime('%d/%m/%Y'), self.DNI, i)
            for i in range(3))).encode()).decode()
        carga = self.service.cc_importar(nombre='coma.csv', datos=datos)
        self.assertEqual(carga['totales']['por_procesar'], 3)
        res = self.service.cc_procesar(carga_id=carga['id'], limite=1)
        self.assertEqual(len(res['lineas']), 1)
        self.assertEqual(res['carga']['totales']['por_procesar'], 2)

    def test_xlsx_errores_texto_inline_y_filas_saltadas(self):
        import io
        import zipfile
        hoja = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
            '<row r="1"><c r="A1" t="inlineStr"><is><t>Fecha</t></is></c></row>'
            '<row r="2"><c r="A2"><v>46000</v></c><c r="B2" t="inlineStr"><is><t>EFECTIVO 12345678</t></is></c>'
            '<c r="D2" t="e"><v>#N/A</v></c><c r="E2" t="s"><v>99</v></c></row>'
            '<row r="5"><c r="A5"><v>46001</v></c><c r="D5"><v>364.5</v></c></row>'
            '</sheetData></worksheet>')
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('xl/worksheets/sheet1.xml', hoja)
        filas = self.W._read_rows_numeradas(buf.getvalue(), 'x.xlsx')
        self.assertEqual([n for n, _r in filas], [2, 5])
        n, row = filas[0]
        self.assertEqual(row[1], 'EFECTIVO 12345678')
        self.assertIsNone(row[3])        # #N/A
        self.assertIsNone(row[4])        # string compartido inexistente
        self.assertEqual(filas[1][1][3], '364.5')
