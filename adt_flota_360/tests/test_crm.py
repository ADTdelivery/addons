# -*- coding: utf-8 -*-
import unittest
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import new_test_user
from odoo.tests.common import SavepointCase, TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCrmComercial(SavepointCase):
    """Vista 10 de Flota 360: CRM comercial sobre las oportunidades de adt_crm."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if 'crm.lead' not in cls.env or 'adt_canal' not in cls.env['crm.lead']._fields:
            raise unittest.SkipTest('adt_crm no está instalado')
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, mail_notrack=True))
        grupos = 'base.group_user,fleet.fleet_group_user,sales_team.group_sale_salesman'
        cls.asesora = new_test_user(cls.env, login='f360_crm_asesora', name='Asesora F360', groups=grupos)
        cls.otra = new_test_user(cls.env, login='f360_crm_otra', name='Otra F360', groups=grupos)
        cls.jefa = new_test_user(cls.env, login='f360_crm_jefa', name='Jefa F360',
                                 groups=grupos + ',sales_team.group_sale_salesman_all_leads')
        cls.F360 = cls.env['adt.flota360'].with_user(cls.asesora)
        cls.moto = cls.env['financing.vehicle'].search([], limit=1) or cls.env['financing.vehicle'].create({
            'name': 'Moto F360', 'importe_financiar': 8000, 'tea': 0.6, 'cuota_inicial': 1000, 'cargo_diario': 1})

    def _crear(self, **valores):
        base = {'documento': '41234567', 'celular': '987000111', 'nombres': 'Rosa', 'apellido_paterno': 'Quispe',
                'vehiculo_id': self.moto.id, 'canal': 'whatsapp'}
        base.update(valores)
        res = self.F360.crm_guardar(base)
        self.assertTrue(res.get('creada'), res)
        return self.env['crm.lead'].browse(res['id'])

    def test_crear_tablero_y_detalle(self):
        lead = self._crear()
        self.assertEqual(lead.stage_id.adt_clave, 'nuevo')
        self.assertEqual(lead.user_id, self.asesora, 'Por defecto la crea para quien la registra')
        self.assertEqual(lead.adt_vehiculo_id, self.moto)

        tablero = self.F360.crm_tablero()
        self.assertTrue(tablero['instalado'])
        self.assertEqual([c['clave'] for c in tablero['columnas']],
                         ['nuevo', 'contactado', 'simulado', 'evaluacion', 'expediente', 'aprobado'])
        nuevo = tablero['columnas'][0]
        self.assertIn(lead.id, [i['id'] for i in nuevo['items']])
        tarjeta = next(i for i in nuevo['items'] if i['id'] == lead.id)
        self.assertEqual(tarjeta['canal'], 'whatsapp')
        self.assertEqual(tarjeta['moto'], self.moto.name)

        lista = self.F360.crm_tablero(vista='abiertas', modo='lista', busqueda='41234567')
        self.assertEqual([i['id'] for i in lista['items']], [lead.id])

        d = self.F360.crm_detalle(lead.id)
        self.assertEqual(d['prospecto']['documento'], '41234567')
        self.assertEqual(d['estado'], 'abierta')
        self.assertIn('simulaciones', d['proceso'])

        cat = self.F360.crm_catalogos()
        self.assertIn(self.asesora.id, [u['id'] for u in cat['usuarios']])
        self.assertTrue(cat['motivos'])

    def test_duplicado_se_avisa(self):
        lead = self._crear()
        res = self.F360.crm_guardar({'documento': '41234567', 'nombres': 'Rosa'})
        self.assertEqual(res['duplicado']['id'], lead.id)
        forzada = self.F360.crm_guardar({'documento': '41234567', 'nombres': 'Rosa'}, forzar=True)
        self.assertTrue(forzada['creada'])
        with self.assertRaises(UserError):
            self.F360.crm_guardar({'canal': 'web'})

    def test_mover_perder_reabrir(self):
        lead = self._crear()
        self.F360.crm_mover([lead.id], 'evaluacion')
        self.assertEqual(lead.stage_id.adt_clave, 'evaluacion')
        self.F360.crm_mover([lead.id], 'contactado')
        self.assertEqual(lead.stage_id.adt_clave, 'contactado', 'A mano también se puede retroceder')
        with self.assertRaises(UserError):
            self.F360.crm_mover([lead.id], 'ganado')

        motivo = self.env['crm.lost.reason'].search([], limit=1)
        self.F360.crm_perder([lead.id], motivo.id, 'Compró al contado en otra tienda')
        self.assertFalse(lead.active)
        perdidas = self.F360.crm_tablero(vista='perdidas')
        self.assertIn(lead.id, [i['id'] for i in perdidas['items']])
        self.assertTrue(next(i for i in perdidas['items'] if i['id'] == lead.id)['perdida'])

        self.F360.crm_reabrir(lead.id)
        self.assertTrue(lead.active)

    def test_actividades_y_bitacora(self):
        lead = self._crear()
        tipo = self.env.ref('adt_crm.actividad_llamar')
        self.F360.crm_actividad(lead.id, tipo.id, resumen='Llamar para coordinar visita')
        d = self.F360.crm_detalle(lead.id)
        # adt_crm agenda sola la primera acción («Primer contacto»); se suma la programada.
        actividad = [a for a in d['actividades'] if a['resumen'] == 'Llamar para coordinar visita']
        self.assertEqual(len(actividad), 1)
        self.F360.crm_actividad_hecha(actividad[0]['id'], 'Viene el lunes')
        self.assertNotIn(actividad[0]['id'], lead.activity_ids.ids)

        self.F360.crm_nota(lead.id, 'Le interesa la moto', 'llamada')
        d = self.F360.crm_detalle(lead.id)
        self.assertTrue(any(e['tipo'] == 'llamada' and 'Le interesa' in e['texto'] for e in d['historial']))

        self.F360.crm_guardar({'inicial': '1500', 'perfil': 'mototaxista'}, lead_id=lead.id)
        self.assertEqual(lead.adt_inicial_disponible, 1500)
        self.assertEqual(lead.adt_perfil, 'mototaxista')

    def _fechar(self, lead, **campos):
        """Corrige fechas que pone Odoo solo (create_date, date_closed)."""
        lead.flush()
        for campo, valor in campos.items():
            self.env.cr.execute('UPDATE crm_lead SET %s = %%s WHERE id = %%s' % campo, (valor, lead.id))
        lead.invalidate_cache()

    def test_historia_desde_el_primer_contacto(self):
        lead = self._crear(canal='facebook')
        self.F360.crm_nota(lead.id, 'Pregunta por la inicial', 'whatsapp')
        tipo = self.env.ref('adt_crm.actividad_llamar')
        self.F360.crm_actividad(lead.id, tipo.id, resumen='Enviar <simulación>')
        act = lead.activity_ids.filtered(lambda a: a.summary == 'Enviar <simulación>')
        self.F360.crm_actividad_hecha(act.id, 'No contestó: suena apagado')
        self._fechar(lead, create_date=fields.Datetime.now() - timedelta(days=12))

        d = self.F360.crm_detalle(lead.id)
        h, eventos = d['historia'], d['historial']
        self.assertEqual((h['estado'], h['dias'], h['canal']), ('abierta', 12, 'facebook'))
        self.assertEqual(eventos[0]['tipo'], 'inicio')
        self.assertEqual(eventos[0]['titulo'], 'Primer contacto por Facebook')
        self.assertEqual([e['fecha'] for e in eventos], sorted(e['fecha'] for e in eventos), 'De lo primero a lo último')
        hecha = next(e for e in eventos if e['titulo'] == 'Enviar <simulación>')
        self.assertEqual((hecha['tipo'], hecha['resultado'], hecha['texto'], hecha['dia']),
                         ('actividad', 'No contestó', 'suena apagado', 12))
        self.assertGreaterEqual(h['contactos'], 2)

    def test_dias_para_adquirir_al_cliente(self):
        lead = self._crear()
        ganado = self.env['crm.stage'].search([('adt_clave', '=', 'ganado')], limit=1)
        lead.sudo().write({'stage_id': ganado.id})
        # 23:30 del 1 de marzo en Lima ya es día 2 en UTC: se cuenta con el calendario de Lima.
        self._fechar(lead, create_date='2026-03-02 04:30:00', date_closed='2026-03-21 15:00:00')
        h = self.F360.crm_detalle(lead.id)['historia']
        self.assertEqual((h['estado'], h['dias']), ('ganada', 20))
        ganadas = self.F360.crm_tablero(vista='ganadas', modo='lista')
        self.assertEqual(next(i['dias'] for i in ganadas['items'] if i['id'] == lead.id), 20)

        self._fechar(lead, create_date='2026-03-21 13:00:00')
        self.assertEqual(self.F360.crm_detalle(lead.id)['historia']['dias'], 0, 'El mismo día')

    def test_historia_de_una_perdida(self):
        lead = self._crear()
        motivo = self.env['crm.lost.reason'].search([], limit=1)
        self.F360.crm_perder([lead.id], motivo.id, 'Se fue a otra financiera')
        d = self.F360.crm_detalle(lead.id)
        self.assertEqual(d['historia']['estado'], 'perdida')
        perdidas = [e for e in d['historial'] if e['tipo'] == 'perdida']
        self.assertEqual(len(perdidas), 1)
        self.assertIn(motivo.name, perdidas[0]['titulo'])

    # ------------------------------------------------------------------ Equipo y Ajustes

    def _ganar(self, lead, monto=10000):
        ganado = self.env['crm.stage'].search([('adt_clave', '=', 'ganado')], limit=1)
        lead.sudo().write({'stage_id': ganado.id, 'expected_revenue': monto})

    def test_equipo_comisiones_y_excel(self):
        jefa = self.env['adt.flota360'].with_user(self.jefa)
        with self.assertRaises(UserError):
            self.F360.crm_equipo()
        lead = self._crear()
        self._ganar(lead)
        lead.sudo().write({'adt_comisionable': True, 'adt_comision_estado': 'pendiente'})
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.comision_pct', '2.5')
        fila = next(u for u in jefa.crm_equipo()['usuarios'] if u['id'] == self.asesora.id)
        self.assertEqual((fila['ventas'], fila['monto'], fila['comision']), (1, 10000, 250))
        lead.sudo().adt_comision_estado = 'observada'
        fila = next(u for u in jefa.crm_equipo()['usuarios'] if u['id'] == self.asesora.id)
        self.assertEqual(fila['comision'], 0, 'Observada no se paga')
        self.assertTrue(jefa.crm_equipo_exportar()['contenido'])
        viejo = next(u for u in jefa.crm_equipo('2020-01')['usuarios'] if u['id'] == self.asesora.id)
        self.assertEqual(viejo['ventas'], 0)

    def test_reasignar_actividades_de_ventas_ganadas(self):
        jefa = self.env['adt.flota360'].with_user(self.jefa)
        lead = self._crear()
        self._ganar(lead)
        lead.activity_ids.unlink()
        lead.activity_schedule('mail.mail_activity_data_todo', user_id=self.asesora.id)
        persona = next(p for p in jefa.crm_reasignar_datos(self.asesora.id)['personas'] if p['id'] == self.asesora.id)
        self.assertEqual((persona['abiertas'], persona['sueltas']), (0, 1))
        with self.assertRaises(UserError):
            jefa.crm_reasignar_elegidas(self.asesora.id, self.otra.id, [])
        jefa.crm_reasignar_elegidas(self.asesora.id, self.otra.id, [], sueltas=True)
        self.assertEqual(lead.activity_ids.user_id, self.otra)
        self.assertEqual(lead.user_id, self.asesora, 'La venta sigue siendo suya')

    def test_seccion_reasignar(self):
        with self.assertRaises(UserError):
            self.F360.crm_reasignar_datos()
        jefa = self.env['adt.flota360'].with_user(self.jefa)
        uno = self._crear()
        dos = uno.copy({'user_id': self.asesora.id, 'contact_name': 'Segunda', 'mobile': '981000777', 'adt_documento': False})
        d = jefa.crm_reasignar_datos(self.asesora.id)
        self.assertEqual({i['id'] for i in d['items']}, {uno.id, dos.id})
        self.assertEqual(next(p for p in d['personas'] if p['id'] == self.asesora.id)['abiertas'], 2)
        # Solo la elegida; sus actividades van con ella.
        res = jefa.crm_reasignar_elegidas(self.asesora.id, self.otra.id, [uno.id], motivo='Equilibrar la carga')
        self.assertEqual((res['oportunidades'], res['omitidas']), (1, 0))
        self.assertEqual((uno.user_id, dos.user_id), (self.otra, self.asesora))
        self.assertEqual(uno.activity_ids.user_id, self.otra)
        cambio = jefa.crm_reasignar_datos(self.asesora.id)['cambios'][0]
        self.assertEqual((cambio['lead_id'], cambio['autor']), (uno.id, self.jefa.name))
        self.assertIn('Equilibrar la carga', cambio['detalle'])
        # La que ya cambió de asesora no se toca.
        with self.assertRaises(UserError):
            jefa.crm_reasignar_elegidas(self.asesora.id, 'libre', [uno.id])
        self.assertEqual(jefa.crm_reasignar_elegidas(self.asesora.id, 'libre', [uno.id, dos.id])['omitidas'], 1)
        self.assertEqual(uno.user_id, self.otra)
        # Quedó libre y desde ahí se asigna.
        d = jefa.crm_reasignar_datos('libre')
        fila = next(i for i in d['items'] if i['id'] == dos.id)
        self.assertEqual(fila['antes'], self.asesora.name)
        jefa.crm_reasignar_elegidas('libre', self.otra.id, [dos.id])
        self.assertEqual(dos.user_id, self.otra)
        with self.assertRaises(UserError):
            jefa.crm_reasignar_elegidas(self.otra.id, self.otra.id, [dos.id])
        # Quien se va deja su cartera libre.
        self.otra.sudo().active = False
        self.assertFalse((uno | dos).user_id)

    def test_cambio_de_asesora_en_la_historia(self):
        jefa = self.env['adt.flota360'].with_user(self.jefa)
        lead = self._crear()
        jefa.crm_reasignar_elegidas(self.asesora.id, self.otra.id, [lead.id], motivo='Salió de vacaciones')
        jefa.crm_reasignar_elegidas(self.otra.id, 'libre', [lead.id], motivo='Dejó la empresa')
        self.assertFalse(lead.user_id)
        lead.flush()
        self.env['mail.thread'].flush()
        cambios = [e for e in jefa.crm_detalle(lead.id)['historial'] if e['tipo'] == 'asignacion']
        self.assertEqual(len(cambios), 2, 'Uno por cambio, sin repetir')
        self.assertIn('Salió de vacaciones', cambios[0]['texto'])
        self.assertTrue(cambios[0]['titulo'].startswith('Pasó de %s a' % self.asesora.name))
        self.assertIn('Dejó la empresa', cambios[1]['texto'])
        self.assertEqual(cambios[1]['autor'], self.jefa.name)
        self.assertFalse(any(e['menor'] for e in cambios))

    def test_ajustes_ritmo_reglas_y_motivos(self):
        with self.assertRaises(UserError):
            self.F360.crm_ajustes()
        admin = self.env['adt.flota360'].with_user(self.env.ref('base.user_admin'))
        admin.crm_ajustes_ritmo({'nuevo': 2, 'simulado': 4})
        dias = {e['clave']: e['dias'] for e in admin.crm_ajustes()['etapas']}
        self.assertEqual((dias['nuevo'], dias['simulado']), (2, 4))
        with self.assertRaises(UserError):
            admin.crm_ajustes_ritmo({'simulado': 0})

        # Estancada según el tiempo de su etapa.
        lead = self._crear()
        self.F360.crm_mover([lead.id], 'simulado')
        lead.activity_ids.unlink()
        self._fechar(lead, date_last_stage_update=fields.Datetime.now() - timedelta(days=5))
        self.assertEqual(self.F360.crm_tablero()['atender']['estancadas'], 1)
        admin.crm_ajustes_ritmo({'simulado': 6})
        self.assertEqual(self.F360.crm_tablero()['atender']['estancadas'], 0)

        # Requisitos: solo al pasar a mano a Evaluación.
        admin.crm_ajustes_regla('requisitos_evaluacion', ['ingreso'])
        with self.assertRaises(UserError):
            self.F360.crm_mover([lead.id], 'evaluacion')
        lead.adt_ingreso_estimado = 1500
        self.F360.crm_mover([lead.id], 'evaluacion')
        self.assertEqual(lead.stage_id.adt_clave, 'evaluacion')

        admin.crm_ajustes_regla('inicial_minima_pct', '20')
        Sim = self.env['financing.simulation']
        base = {'vehicle_id': self.moto.id, 'plazo_meses': 24, 'lead_id': lead.id, 'importe_financiar': 8000, 'tea': 0.6}
        with self.assertRaises(ValidationError):
            Sim.create(dict(base, cuota_inicial=1000))
        self.assertTrue(Sim.create(dict(base, cuota_inicial=1600)))
        with self.assertRaises(UserError):
            admin.crm_ajustes_regla('plazos_simulacion', '12, doce')

        admin.crm_ajustes_motivo('Motivo de prueba F360')
        self.assertIn('Motivo de prueba F360', [m['nombre'] for m in admin.crm_ajustes()['motivos']])
        with self.assertRaises(UserError):
            admin.crm_ajustes_motivo('motivo de prueba f360')

    def test_reprogramar_y_cerradas(self):
        lead = self._crear()
        act = lead.activity_ids[:1]
        manana = fields.Date.context_today(lead) + timedelta(days=1)
        self.F360.crm_reprogramar(act.id, fields.Date.to_string(manana))
        self.assertEqual(act.date_deadline, manana)
        with self.assertRaises(UserError):
            self.F360.crm_reprogramar(act.id, '2020-01-01')
        self._ganar(lead)
        d = self.F360.crm_tablero()
        self.assertIn(lead.id, [i['id'] for i in d['cerradas']])
        self.assertIn(lead.id, [i['id'] for i in self.F360.crm_tablero(vista='cerradas')['items']])

    def test_alcance_por_asesora(self):
        mia = self._crear()
        ajena = self.env['adt.flota360'].with_user(self.otra).crm_guardar(
            {'documento': '49999999', 'nombres': 'Pedro', 'celular': '911222333'}, forzar=True)['id']
        ids = [i['id'] for c in self.F360.crm_tablero()['columnas'] for i in c['items']]
        self.assertIn(mia.id, ids)
        self.assertNotIn(ajena, ids, 'Una asesora solo ve sus oportunidades')
        with self.assertRaises(UserError):
            self.F360.crm_detalle(ajena)

        jefa = self.env['adt.flota360'].with_user(self.jefa).crm_tablero()
        ids = [i['id'] for c in jefa['columnas'] for i in c['items']]
        self.assertTrue({mia.id, ajena} <= set(ids))
        self.assertTrue(jefa['ve_todo'])

    def test_acciones_de_adt_crm(self):
        lead = self._crear()
        res = self.F360.crm_accion(lead.id, 'simular')
        self.assertEqual(res['accion']['target'], 'new')
        self.assertEqual(res['accion']['context']['default_lead_id'], lead.id)
        res = self.F360.crm_accion(lead.id, 'formulario')
        self.assertEqual(res['accion']['res_id'], lead.id)
        with self.assertRaises(UserError):
            self.F360.crm_accion(lead.id, 'borrar')


@tagged('post_install', '-at_install')
class TestFlota360CrmSeguimiento(TransactionCase):
    """Filtros y reportes que agrega el seguimiento de adt_crm (bandeja, pausa)."""

    def setUp(self):
        super().setUp()
        self.F360 = self.env['adt.flota360']
        if not self.F360._crm_disponible() or 'adt_pausa_hasta' not in self.env['crm.lead']._fields:
            self.skipTest('adt_crm con seguimiento no está instalado')
        self.env.cr.execute("UPDATE crm_lead SET active = FALSE WHERE active")
        self.env['crm.lead'].invalidate_cache()

    def test_bandeja_pausa_y_reportes(self):
        Lead = self.env['crm.lead']
        libre = Lead.create({'name': 'Libre', 'type': 'opportunity', 'mobile': '981000001', 'user_id': False})
        pausada = Lead.create({'name': 'Pausada', 'type': 'opportunity', 'mobile': '981000002',
                               'user_id': self.env.uid})
        pausada.adt_registrar_resultado('pidio_tiempo',
                                        pausa_hasta=str(fields.Date.today() + timedelta(days=5)))
        bandeja = self.F360.crm_tablero(modo='lista', filtro='bandeja')
        self.assertEqual([i['id'] for i in bandeja['items']], [libre.id])
        self.assertIn('Sin asignar', [a['texto'] for a in bandeja['items'][0]['alertas']])
        en_pausa = self.F360.crm_tablero(modo='lista', filtro='en_pausa')
        self.assertEqual([i['id'] for i in en_pausa['items']], [pausada.id])
        self.assertTrue(any(a['texto'].startswith('En pausa') for a in en_pausa['items'][0]['alertas']))
        tablero = self.F360.crm_tablero()
        self.assertEqual(tablero['filtros_n']['bandeja'], 1)
        claves = {r['clave'] for r in tablero['reportes']}
        self.assertTrue({'disciplina', 'comisiones', 'reasignar'} <= claves)
        # La configuración (reglas y ritmo por etapa) solo la ve un administrador.
        self.assertEqual({'reglas', 'ritmo', 'motivos'} <= claves, self.env.user.has_group('base.group_system'))
        self.assertEqual(self.F360.crm_reporte('disciplina')['res_model'], 'adt.crm.disciplina')
