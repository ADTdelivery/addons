from datetime import date
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests.common import SavepointCase, tagged

# Planilla de referencia (semanal 16/11/2026 al 21/11/2026).
FIJOS = [('Estefany', 500), ('Kevin', 625), ('Italo', 625), ('Gabriel', 500), ('Joryan', 500), ('Raul', 725),
         ('Jhon', 800), ('Kikin', 300), ('Alessandra', 200), ('Agustin', 0), ('Lizbeth', 300), ('Juan Carlos', 500),
         ('Felipe', 500), ('Jordy', 600)]
COMISION = [('Nicolle', 0, 0), ('Victor', 300, 100), ('Darwin', 300, 0), ('Jhon Chamaya', 200, 0),
            ('Carlos', 200, 0), ('Isabel', 0, 100)]
HOY = date(2026, 11, 18)  # miércoles de la semana de referencia


@tagged('post_install', '-at_install')
class TestPlanilla(SavepointCase):
    """Planilla siempre abierta: dos bloques, faltas, adelantos y préstamos programados, pagos y reporte."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.groups_id |= cls.env.ref('adt_flota_360.group_planilla')
        cls.company = cls.env['res.company'].create({'name': 'QA planilla'})
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.api = cls.env['adt.flota360']
        for nombre, monto in FIJOS:
            cls.api.pl_trabajador_guardar({'nombre': nombre, 'bloque': 'fijo', 'frecuencia': 'semanal', 'monto': monto})
        for nombre, basico, _c in COMISION:
            cls.api.pl_trabajador_guardar({'nombre': nombre, 'bloque': 'comision', 'frecuencia': 'semanal', 'monto': basico})
        cls.api.pl_trabajador_guardar({'nombre': 'Mensual QA', 'bloque': 'fijo', 'frecuencia': 'mensual', 'monto': 3000})
        cls.T = {t.name: t for t in cls.env['adt.planilla.trabajador'].search([('company_id', '=', cls.company.id)])}

    def setUp(self):
        super().setUp()
        self.hoy = HOY
        patcher = patch.object(fields.Date, 'context_today', lambda *a, **k: self.hoy)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _linea(self, planilla, nombre):
        return next(l for l in planilla['lineas'] if l['nombre'] == nombre)

    def _semana(self, fecha='2026-11-16'):
        return self.api.pl_periodo('semanal', fecha)

    def _planilla_referencia(self):
        p = self._semana()
        for nombre, _b, comision in COMISION:
            if comision:
                p = self.api.pl_linea(self._linea(p, nombre)['id'], 'comision', comision)
        self.api.pl_entrega_crear(self.T['Raul'].id, 387, '2026-11-16')
        p = self._semana()
        p = self.api.pl_descuento(self._linea(p, 'Kikin')['id'], 250, 'daño')
        return p

    def test_periodo_se_crea_solo(self):
        p = self.api.pl_periodo('semanal')
        self.assertEqual((p['inicio'], p['fin'], p['momento']), ('2026-11-16', '2026-11-21', 'actual'))
        self.assertEqual(p['nombre'], 'Semana del 16 al 21 de noviembre')
        self.assertEqual(len(p['lineas']), 20, 'Solo los trabajadores semanales')
        self.assertEqual((p['anterior'], p['siguiente']), ('2026-11-09', '2026-11-23'))
        # Cualquier fecha del periodo abre la misma planilla.
        self.assertEqual(self._semana('2026-11-21')['id'], p['id'])
        self.assertEqual(self.api.pl_periodo('semanal', p['siguiente'])['momento'], 'futuro')
        m = self.api.pl_periodo('mensual')
        self.assertEqual((m['inicio'], m['fin'], m['dias_periodo'], len(m['lineas'])), ('2026-11-01', '2026-11-30', 30, 1))
        q = self.api.pl_periodo('quincenal', '2026-11-20')
        self.assertEqual((q['inicio'], q['fin']), ('2026-11-16', '2026-11-30'))
        # Un trabajador nuevo aparece solo en la planilla abierta.
        self.api.pl_trabajador_guardar({'nombre': 'Nuevo QA', 'frecuencia': 'semanal', 'monto': 400})
        self.assertEqual(len(self._semana()['lineas']), 21)

    def test_planilla_de_referencia(self):
        p = self._planilla_referencia()
        t = p['totales']
        self.assertAlmostEqual(t['fijo'], 6675.00)
        self.assertAlmostEqual(t['basico'], 1000.00)
        self.assertAlmostEqual(t['comision'], 200.00)
        self.assertAlmostEqual(t['descuento'], 637.00)
        self.assertAlmostEqual(t['neto'], 7238.00)
        self.assertAlmostEqual(t['neto_fijo'], 6038.00)
        self.assertAlmostEqual(t['neto_comision'], 1200.00)
        self.assertEqual(p['indicadores'], {'trabajadores': 20, 'con_pago': 18, 'sin_pago': 2, 'con_descuento': 2,
                                            'pagados': 0})
        self.assertAlmostEqual(self._linea(p, 'Raul')['total'], 338.00)
        self.assertAlmostEqual(self._linea(p, 'Kikin')['total'], 50.00)
        obs = ' '.join(p['observaciones'])
        self.assertIn('Agustin y Nicolle no registran pagos', obs)
        self.assertIn('Victor y Isabel reciben S/ 100.00 de comisión cada uno', obs)
        self.assertIn('Raul tiene un descuento de S/ 387.00', obs)

    def test_faltas(self):
        p = self._semana()
        kevin = self._linea(p, 'Kevin')
        p = self.api.pl_linea(kevin['id'], 'dias', 5)
        kevin = self._linea(p, 'Kevin')
        self.assertEqual(kevin['faltas'], 1)
        self.assertAlmostEqual(kevin['descuento_total'], 104.17)  # 625 / 6 × 1
        p = self.api.pl_descuento_borrar(kevin['descuentos'][0]['id'])
        self.assertAlmostEqual(self._linea(p, 'Kevin')['descuento_total'], 0.0)
        p = self.api.pl_linea(kevin['id'], 'descontar_faltas', True)
        self.assertAlmostEqual(self._linea(p, 'Kevin')['descuento_total'], 104.17)
        p = self.api.pl_accion(p['id'], 'dias', 7)
        kevin = self._linea(p, 'Kevin')
        self.assertEqual((kevin['dias'], kevin['faltas']), (5, 2))
        self.assertAlmostEqual(kevin['descuento_total'], 178.57)  # 625 / 7 × 2

    def test_adelanto_para_la_proxima_semana(self):
        jhon = self.T['Jhon']
        self.api.pl_entrega_crear(jhon.id, 200, '2026-11-23', nota='pasaje')
        self.assertFalse(self._linea(self._semana(), 'Jhon')['descuentos'], 'No se descuenta esta semana')
        # La semana siguiente aún no empieza, pero es la elegida: ya se ve el descuento.
        siguiente = self._semana('2026-11-23')
        d = self._linea(siguiente, 'Jhon')['descuentos'][0]
        self.assertEqual((d['concepto'], d['monto'], d['etiqueta']), ('adelanto', 200, 'Adelanto'))
        self.assertFalse(self._linea(self._semana('2026-11-30'), 'Jhon')['descuentos'])

    def test_adelanto_en_semana_ya_pagada_pasa_al_siguiente_pago(self):
        semana = self._semana()
        self.api.pl_pagar(semana['id'])
        jhon = self.T['Jhon']
        e = self.api.pl_entrega_crear(jhon.id, 400, '2026-11-16', cuotas=2)
        # La semana elegida ya se pagó: el descuento queda en la siguiente (que se crea sola).
        self.assertEqual(e['proximo'], 'Semana del 23 al 28 de noviembre')
        siguiente = self.env['adt.planilla'].search([('company_id', '=', self.company.id),
                                                     ('fecha_inicio', '=', '2026-11-23')])
        self.assertTrue(siguiente)
        d = self._linea(self.api.pl_planilla(siguiente.id), 'Jhon')['descuentos']
        self.assertEqual([x['monto'] for x in d], [200])
        self.assertFalse(self._linea(self._semana('2026-11-30'), 'Jhon')['descuentos'], 'Una parte por pago')
        # Al pagar esa semana, la siguiente parte va al siguiente pago.
        self.api.pl_pagar(siguiente.id)
        self.assertEqual([x['monto'] for x in self._linea(self._semana('2026-11-30'), 'Jhon')['descuentos']], [200])
        pagados = next(t for t in self.api.pl_trabajadores() if t['nombre'] == 'Jhon')['pagados']
        self.assertEqual(pagados, ['2026-11-16', '2026-11-23'])

    def test_prestamo_en_partes_y_pasar_a_la_siguiente(self):
        raul = self.T['Raul']
        e = self.api.pl_entrega_crear(raul.id, 500, '2026-11-16', cuotas=3, nota='moto')
        self.assertAlmostEqual(e['cuota'], 166.67)
        s1 = self._semana()
        d = self._linea(s1, 'Raul')['descuentos'][0]
        self.assertEqual((d['concepto'], d['etiqueta']), ('prestamo', 'Préstamo, parte 1 de 3'))
        self.assertAlmostEqual(d['monto'], 166.67)
        # Los periodos futuros no reciben partes por adelantado.
        self.assertFalse(self._linea(self._semana('2026-11-23'), 'Raul')['descuentos'])
        self.api.pl_pagar(s1['id'])
        # Semana 2: se pasa a la siguiente; no vuelve a aparecer al reabrirla.
        self.hoy = date(2026, 11, 25)
        s2 = self._semana('2026-11-23')
        s2 = self.api.pl_descuento_borrar(self._linea(s2, 'Raul')['descuentos'][0]['id'])
        self.assertFalse(self._linea(self._semana('2026-11-23'), 'Raul')['descuentos'])
        self.assertTrue(self._linea(s2, 'Raul')['omitidos'])
        self.api.pl_pagar(s2['id'])
        self.hoy = date(2026, 12, 2)
        s3 = self._semana('2026-11-30')
        self.assertAlmostEqual(self._linea(s3, 'Raul')['descuentos'][0]['monto'], 166.67)
        self.api.pl_pagar(s3['id'])
        self.hoy = date(2026, 12, 9)
        s4 = self._semana('2026-12-07')
        self.assertAlmostEqual(self._linea(s4, 'Raul')['descuentos'][0]['monto'], 166.66)
        reg = self.env['adt.planilla.prestamo'].browse(e['id'])
        self.assertEqual((reg.saldo, reg.estado), (0, 'terminado'))
        self.hoy = date(2026, 12, 16)
        self.assertFalse(self._linea(self._semana('2026-12-14'), 'Raul')['descuentos'])
        with self.assertRaises(UserError):
            self.api.pl_entrega_borrar(e['id'])
        # No se puede descontar más de lo que falta.
        with self.assertRaises(UserError):
            self.api.pl_descuento(self._linea(s4, 'Raul')['id'], 1000,
                                  descuento_id=self._linea(s4, 'Raul')['descuentos'][0]['id'])

    def test_pausar_y_eliminar_entrega(self):
        e = self.api.pl_entrega_crear(self.T['Jhon'].id, 300, '2026-11-16')
        self.assertTrue(self._linea(self._semana(), 'Jhon')['descuentos'])
        self.api.pl_entrega_editar(e['id'], {'pausado': True})
        self.assertFalse(self._linea(self._semana(), 'Jhon')['descuentos'])
        self.api.pl_entrega_editar(e['id'], {'pausado': False})
        self.assertTrue(self._linea(self._semana(), 'Jhon')['descuentos'])
        self.api.pl_entrega_borrar(e['id'])
        self.assertFalse(self._linea(self._semana(), 'Jhon')['descuentos'])

    def test_pagos(self):
        p = self._planilla_referencia()
        # Descuento mayor al sueldo: no se puede pagar esa fila.
        jordy = self._linea(self.api.pl_descuento(self._linea(p, 'Jordy')['id'], 700), 'Jordy')
        with self.assertRaises(UserError):
            self.api.pl_pagar(p['id'], jordy['id'])
        with self.assertRaises(UserError):
            self.api.pl_pagar(p['id'])
        p = self.api.pl_descuento_borrar(jordy['descuentos'][0]['id'])
        # Uno por uno.
        kevin = self._linea(p, 'Kevin')
        p = self.api.pl_pagar(p['id'], kevin['id'])
        self.assertEqual((p['estado'], p['indicadores']['pagados']), ('cerrada', 1))
        self.assertAlmostEqual(p['totales']['pendiente'], 7238.00 - 625.00)
        with self.assertRaises(UserError):
            self.api.pl_linea(kevin['id'], 'dias', 3)
        with self.assertRaises(UserError):
            self.api.pl_accion(p['id'], 'dias', 5)
        p = self.api.pl_deshacer_pago(kevin['id'])
        self.assertEqual(p['estado'], 'borrador')
        # Todos de una vez.
        p = self.api.pl_pagar(p['id'])
        self.assertEqual((p['estado'], p['indicadores']['pagados'], p['totales']['pagado']), ('pagada', 20, 7238.00))
        self.assertTrue(self.api.pl_pdf(p['id']))
        # La semana siguiente avisa si la anterior quedó sin pagar.
        self.api.pl_deshacer_pago(kevin['id'])
        atrasadas = self._semana('2026-11-23')['atrasadas']
        self.assertEqual([(a['inicio'], a['pendiente']) for a in atrasadas], [('2026-11-16', 625.00)])

    def test_cambio_de_sueldo_solo_sin_pagar(self):
        pagada = self._semana()
        self.api.pl_pagar(pagada['id'])
        abierta = self._semana('2026-11-23')
        self.api.pl_trabajador_guardar({'monto': 700}, self.T['Kevin'].id)
        self.assertAlmostEqual(self._linea(self.api.pl_planilla(pagada['id']), 'Kevin')['monto_base'], 625)
        self.assertAlmostEqual(self._linea(self.api.pl_planilla(abierta['id']), 'Kevin')['monto_base'], 700)

    def test_reporte(self):
        self.api.pl_entrega_crear(self.T['Kikin'].id, 1000, '2026-11-16', cuotas=4)
        s1 = self._semana()
        self.api.pl_entrega_crear(self.T['Raul'].id, 387, '2026-11-16')
        self.api.pl_pagar(self._semana()['id'])
        self.hoy = date(2026, 11, 25)
        self._semana('2026-11-23')
        self.api.pl_periodo('mensual', '2026-11-01')
        r = self.api.pl_reporte('2026-11-01', '2026-11-30')
        self.assertEqual(r['totales']['periodos'], 3)
        self.assertEqual({c['concepto']: c['monto'] for c in r['por_concepto']}, {'adelanto': 387, 'prestamo': 500})
        kikin = next(t for t in r['trabajadores'] if t['nombre'] == 'Kikin')
        self.assertEqual((kikin['periodos'], kikin['descuento'], kikin['neto']), (2, 500, 100))
        self.assertAlmostEqual(sum(p['saldo'] for p in r['prestamos']), 500)
        self.assertEqual(self.api.pl_reporte('2026-11-01', '2026-11-30', 'semanal')['totales']['periodos'], 2)
        self.assertEqual([x['id'] for x in r['periodos'] if x['frecuencia'] == 'semanal'][0], s1['id'])

    def test_reporte_por_mes_de_pago(self):
        # La semana del 30/11 al 05/12 se paga en diciembre: cuenta solo en diciembre.
        self._semana('2026-11-23')
        cruce = self._semana('2026-11-30')
        nov = self.api.pl_reporte('2026-11-01', '2026-11-30')
        dic = self.api.pl_reporte('2026-12-01', '2026-12-31')
        self.assertNotIn(cruce['id'], [p['id'] for p in nov['periodos']])
        self.assertIn(cruce['id'], [p['id'] for p in dic['periodos']])
        # Mes vacío: indica el último fin de planilla anterior para saltar a un mes con datos.
        vacio = self.api.pl_reporte('2027-03-01', '2027-03-31')
        self.assertFalse(vacio['periodos'])
        self.assertEqual(vacio['anterior_con_datos'], '2026-12-05')
