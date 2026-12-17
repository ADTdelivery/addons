# -*- coding: utf-8 -*-
import json
from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged

from odoo.addons.mail.tests.common import mail_new_test_user

from .common import aislar_datos
from .test_flujo import AdtCrmCase

MODELO = 'odoo.addons.adt_crm.models.crm_lead_seguimiento'


@tagged('post_install', '-at_install', 'adt_crm')
class TestSeguimiento(AdtCrmCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        grupos = 'base.group_user,sales_team.group_sale_salesman'
        cls.v2 = mail_new_test_user(cls.env, login='vendedor_2', name='Vendedor Dos', groups=grupos)
        cls.v3 = mail_new_test_user(cls.env, login='vendedor_3', name='Vendedor Tres', groups=grupos)
        cls.supervisor = mail_new_test_user(cls.env, login='supervisor_crm', name='Supervisor',
                                            groups='base.group_user,sales_team.group_sale_salesman_all_leads')
        cls.equipo = cls.env['crm.team'].create({
            'name': 'Entrantes prueba', 'user_id': cls.supervisor.id,
            'member_ids': [(6, 0, [cls.asesora.id, cls.v2.id, cls.v3.id])]})
        cls.llamar = cls.env.ref('adt_crm.actividad_llamar')

    def _equipo_entrante(self):
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.equipo_entrante_id', self.equipo.id)

    def _antiguedad(self, lead, **campos):
        lead.flush()
        sets = ', '.join('%s = %%s' % c for c in campos)
        self.env.cr.execute('UPDATE crm_lead SET %s WHERE id = %%s' % sets, list(campos.values()) + [lead.id])
        lead.invalidate_cache()

    # ------------------------------------------------------------------ próxima acción
    def test_siempre_hay_proxima_accion(self):
        lead = self._lead()
        self.assertEqual(lead.activity_ids.activity_type_id, self.llamar)
        self.assertEqual(lead.activity_ids.summary, 'Primer contacto')
        self.assertEqual(lead.activity_ids.user_id, self.asesora)
        # Al avanzar de etapa sin pendiente se agenda la sugerida de la nueva etapa.
        lead.activity_ids.action_feedback(feedback='ok')
        lead.stage_id = self.Lead._adt_etapa('simulado')
        self.assertEqual(lead.activity_ids.summary, '¿Qué le pareció la simulación?')

    def test_resultado_avanzo(self):
        lead = self._lead()
        lead.with_user(self.asesora).adt_registrar_resultado('avanzo', comentario='Le interesa la roja')
        self.assertEqual(self._clave(lead), 'contactado')
        self.assertTrue(lead.adt_ultimo_contacto)
        self.assertEqual(lead.adt_ultimo_resultado, 'avanzo')
        self.assertEqual(len(lead.activity_ids), 1, 'Se cerró el primer contacto y quedó el seguimiento')
        self.assertEqual(lead.activity_ids.summary, 'Seguimiento')
        self.assertEqual(lead.activity_ids.date_deadline, fields.Date.context_today(lead) + timedelta(days=2))
        # Con próxima acción elegida y etapa.
        visita = self.env.ref('adt_crm.actividad_visita')
        manana = fields.Date.context_today(lead) + timedelta(days=1)
        lead.adt_registrar_resultado('avanzo', etapa='evaluacion',
                                     siguiente={'tipo_id': visita.id, 'fecha': str(manana), 'resumen': 'Viene a tienda'})
        self.assertEqual(self._clave(lead), 'evaluacion')
        self.assertEqual(lead.activity_ids.activity_type_id, visita)
        # No retrocede de etapa ni salta a las automáticas.
        lead.adt_registrar_resultado('avanzo', etapa='contactado')
        self.assertEqual(self._clave(lead), 'evaluacion')
        with self.assertRaises(UserError):
            lead.adt_registrar_resultado('avanzo', etapa='aprobado')

    def test_resultado_pidio_tiempo(self):
        lead = self._lead()
        hoy = fields.Date.context_today(lead)
        with self.assertRaises(UserError):
            lead.adt_registrar_resultado('pidio_tiempo')
        with self.assertRaises(UserError):
            lead.adt_registrar_resultado('pidio_tiempo', pausa_hasta=str(hoy + timedelta(days=120)))
        lead.adt_registrar_resultado('pidio_tiempo', pausa_hasta=str(hoy + timedelta(days=30)))
        self.assertEqual(lead.adt_pausa_hasta, hoy + timedelta(days=30))
        self.assertEqual(lead.activity_ids.date_deadline, hoy + timedelta(days=30))
        self.assertGreater(lead.adt_proteccion_hasta, fields.Datetime.now() + timedelta(days=30))
        # En pausa no cuenta como estancada.
        lead.activity_ids.unlink()
        self._antiguedad(lead, date_last_stage_update=fields.Datetime.now() - timedelta(days=20))
        self.assertNotIn(lead, self.Lead.search(self.Lead._adt_dominio_estancadas()))

    def test_tres_intentos_sin_respuesta(self):
        lead = self._lead()
        lead.adt_registrar_resultado('no_contesto')
        self.assertEqual(lead.adt_intentos_sin_respuesta, 1)
        self.assertEqual(lead.activity_ids.summary, 'Reintento 2 de 3')
        self.assertFalse(lead.adt_ultimo_contacto, 'No contestar no renueva la protección')
        lead.adt_registrar_resultado('no_contesto')
        lead.adt_registrar_resultado('no_contesto')
        self.assertFalse(lead.active)
        self.assertEqual(lead.lost_reason, self.env.ref('adt_crm.motivo_no_contesta'))

    def test_intentos_configurables(self):
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.max_intentos', 2)
        lead = self._lead()
        lead.adt_registrar_resultado('no_contesto')
        self.assertEqual(lead.activity_ids.summary, 'Reintento 2 de 2')
        lead.adt_registrar_resultado('no_contesto')
        self.assertFalse(lead.active)

    def test_ritmo_configurable_por_etapa(self):
        nuevo = self.Lead._adt_etapa('nuevo')
        nuevo.write({'adt_seguimiento_dias': 1, 'adt_seguimiento_resumen': 'Escribirle por WhatsApp'})
        lead = self._lead()
        self.assertEqual(lead.activity_ids.summary, 'Escribirle por WhatsApp')
        self.assertEqual(lead.activity_ids.date_deadline, fields.Date.context_today(lead) + timedelta(days=1))
        # Sin acción en la etapa: no se agenda nada automático.
        nuevo.adt_seguimiento_tipo_id = False
        otro = self._lead(adt_documento='70123456', mobile='976543210')
        self.assertFalse(otro.activity_ids)

    def test_no_le_interesa(self):
        lead = self._lead()
        lead.adt_registrar_resultado('no_interesa', motivo_id=self.env.ref('adt_crm.motivo_sin_inicial').id)
        self.assertFalse(lead.active)
        self.assertEqual(lead.lost_reason, self.env.ref('adt_crm.motivo_sin_inicial'))
        with self.assertRaises(UserError):
            lead.adt_registrar_resultado('avanzo')

    # ------------------------------------------------------------------ protección
    def test_proteccion_vuelve_a_bandeja(self):
        self._equipo_entrante()
        lead = self._lead()
        reciente = self._lead(adt_documento='70123456', mobile='976543210')
        hace = fields.Datetime.now() - timedelta(days=16)
        self._antiguedad(lead, create_date=hace, adt_fecha_asignacion=hace)
        self._antiguedad(reciente, create_date=hace, adt_fecha_asignacion=hace,
                         adt_ultimo_contacto=fields.Datetime.now() - timedelta(days=3))
        with patch(MODELO + '.CrmLeadSeguimiento._adt_push') as push:
            self.Lead._adt_cron_proteccion()
        self.assertFalse(lead.user_id)
        self.assertEqual(lead.team_id, self.equipo)
        self.assertIn(self.asesora, lead.adt_asignados_ids)
        self.assertFalse(lead.activity_ids.filtered(lambda a: a.user_id == self.asesora))
        self.assertEqual(lead.activity_ids.user_id, self.supervisor, 'El supervisor recibe «Asignar prospecto»')
        self.assertTrue(push.called)
        self.assertEqual(reciente.user_id, self.asesora, 'Con contacto reciente sigue protegida')
        # Al asignarla desde la bandeja se cierra la tarea del supervisor y el vendedor recibe su acción.
        lead.user_id = self.v2
        self.assertEqual(lead.activity_ids.user_id, self.v2)

    def test_proteccion_pausada(self):
        """Transición: con la liberación pausada nadie pierde prospectos."""
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.proteccion_pausada', True)
        lead = self._lead()
        hace = fields.Datetime.now() - timedelta(days=40)
        self._antiguedad(lead, create_date=hace, adt_fecha_asignacion=hace)
        with patch(MODELO + '.CrmLeadSeguimiento._adt_push'):
            self.Lead._adt_cron_proteccion()
        self.assertEqual(lead.user_id, self.asesora)

    def test_ajustes(self):
        """Las horas de los avisos se guardan en sus tareas programadas y se validan los valores."""
        from odoo.exceptions import ValidationError
        from odoo.addons.adt_crm.models.res_config_settings import proxima_ejecucion
        ajustes = self.env['res.config.settings'].create({
            'adt_crm_agenda_activa': True, 'adt_crm_hora_agenda': 9.5,
            'adt_crm_recordatorio_activo': False})
        ajustes.execute()
        agenda = self.env.ref('adt_crm.ir_cron_adt_crm_agenda')
        tarde = self.env.ref('adt_crm.ir_cron_adt_crm_agenda_tarde').with_context(active_test=False)
        self.assertTrue(agenda.active)
        self.assertEqual((agenda.nextcall.hour, agenda.nextcall.minute), (14, 30), '9:30 en Lima = 14:30 UTC')
        self.assertFalse(tarde.active)
        # Si ya pasó la hora hoy, la próxima es mañana.
        self.assertEqual(proxima_ejecucion(8.0, datetime(2026, 3, 10, 15, 0)), datetime(2026, 3, 11, 13, 0))
        self.assertEqual(proxima_ejecucion(8.0, datetime(2026, 3, 10, 12, 0)), datetime(2026, 3, 10, 13, 0))
        # Al instalar o actualizar, los avisos quedan en su próxima hora (nunca en el pasado).
        agenda.nextcall = datetime(2020, 1, 1)
        self.env['res.config.settings']._adt_crm_programar_avisos()
        self.assertGreater(agenda.nextcall, fields.Datetime.now())
        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({'adt_crm_plazos_simulacion': '12,abc'}).execute()
        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({'adt_crm_hora_inicio': 20, 'adt_crm_hora_fin': 8}).execute()

    def test_guardar_sin_cambiar_vendedor_no_renueva(self):
        lead = self._lead()
        hace = fields.Datetime.now() - timedelta(days=10)
        self._antiguedad(lead, adt_fecha_asignacion=hace)
        lead.write({'user_id': self.asesora.id})
        self.assertEqual(lead.adt_fecha_asignacion, hace)

    # ------------------------------------------------------------------ reparto
    def test_reparto_por_turnos(self):
        self._equipo_entrante()
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.reparto_manual', False)
        dueños = []
        for i, celular in enumerate(('911000001', '911000002', '911000003', '911000004')):
            lead, creada = self.Lead.adt_registrar_entrante({'nombre': 'Web %d' % i, 'celular': celular}, 'web')
            self.assertTrue(creada)
            self.assertTrue(lead.adt_asignacion_auto)
            dueños.append(lead.user_id)
        self.assertEqual(set(dueños[:3]), {self.asesora, self.v2, self.v3}, 'Uno a cada uno')
        self.assertEqual(dueños[3], dueños[0], 'Y vuelve a empezar')

    def test_sin_equipo_no_reparte(self):
        lead, _creada = self.Lead.adt_registrar_entrante({'nombre': 'Web', 'celular': '911000009'}, 'web')
        self.assertFalse(lead.user_id)

    def test_reparto_manual(self):
        self._equipo_entrante()
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.reparto_manual', True)
        lead, _creada = self.Lead.adt_registrar_entrante({'nombre': 'Web', 'celular': '911000010'}, 'facebook')
        self.assertFalse(lead.user_id)

    def test_reasigna_si_no_contacta_a_tiempo(self):
        self._equipo_entrante()
        lead, _creada = self.Lead.adt_registrar_entrante({'nombre': 'FB', 'celular': '911000005'}, 'facebook')
        primero = lead.user_id
        # Asignada ayer a mediodía (Lima): el plazo de 2 horas hábiles ya venció.
        ayer = datetime.combine(fields.Date.today() - timedelta(days=1), datetime.min.time()) + timedelta(hours=17)
        self._antiguedad(lead, adt_fecha_asignacion=ayer)
        dentro_de_horario = datetime.combine(fields.Date.today(), datetime.min.time()) + timedelta(hours=15)
        with patch(MODELO + '.CrmLeadSeguimiento._adt_push'):
            self.Lead._adt_cron_reparto(ahora=dentro_de_horario)
            self.assertNotEqual(lead.user_id, primero)
            self.assertEqual(len(lead.adt_asignados_ids), 2)
            # Si el segundo tampoco y el tercero tampoco, va a la bandeja.
            for _i in range(2):
                self._antiguedad(lead, adt_fecha_asignacion=ayer)
                self.Lead._adt_cron_reparto(ahora=dentro_de_horario)
        # Fuera del horario de atención no reasigna.
        otro, _creada = self.Lead.adt_registrar_entrante({'nombre': 'FB', 'celular': '911000006'}, 'facebook')
        dueño = otro.user_id
        self._antiguedad(otro, adt_fecha_asignacion=ayer)
        de_noche = datetime.combine(fields.Date.today(), datetime.min.time()) + timedelta(hours=3)
        self.Lead._adt_cron_reparto(ahora=de_noche)
        self.assertEqual(otro.user_id, dueño)
        self.assertFalse(lead.user_id)
        self.assertEqual(len(lead.adt_asignados_ids), 3)

    def test_plazo_en_horas_habiles(self):
        params = dict(self.Lead._adt_parametros(), horas_contacto=2, hora_inicio=8, hora_fin=20)
        # 19:30 en Lima (00:30 UTC del día siguiente) → vence 9:30 del día siguiente (14:30 UTC).
        desde = datetime(2026, 3, 10, 0, 30)
        self.assertEqual(self.Lead._adt_vence_contacto(desde, params), datetime(2026, 3, 10, 14, 30))
        # 6:00 en Lima → vence 10:00.
        self.assertEqual(self.Lead._adt_vence_contacto(datetime(2026, 3, 10, 11, 0), params),
                         datetime(2026, 3, 10, 15, 0))

    def test_reasignar_cartera(self):
        uno = self._lead()
        dos = self._lead(adt_documento='70123456', mobile='976543210')
        wiz = self.env['adt.crm.reasignar.wizard'].create({
            'origen_id': self.asesora.id, 'destino': 'usuario', 'destino_id': self.v2.id})
        self.assertEqual(wiz.cantidad, 2)
        with patch(MODELO + '.CrmLeadSeguimiento._adt_push'):
            wiz.action_reasignar()
        self.assertEqual((uno | dos).mapped('user_id'), self.v2)
        self.assertEqual(uno.activity_ids.user_id, self.v2, 'Las actividades pasan al nuevo vendedor')

    # ------------------------------------------------------------------ cambio de vendedor
    def _cambios(self, lead):
        subtipo = self.env.ref('adt_crm.mt_cambio_vendedor')
        return lead.message_ids.filtered(lambda m: m.subtype_id == subtipo)

    def test_todo_cambio_de_vendedor_queda_en_el_historial(self):
        lead = self._lead()
        lead.with_user(self.supervisor).write({'user_id': self.v2.id})
        cambio = self._cambios(lead)
        self.assertEqual(len(cambio), 1)
        self.assertIn('Pasó de %s a %s' % (self.asesora.name, self.v2.name), cambio.body)
        self.assertEqual(cambio.author_id, self.supervisor.partner_id, 'Quién lo hizo')
        lead.write({'user_id': self.v2.id})
        self.assertEqual(len(self._cambios(lead)), 1, 'Guardar sin cambiar no anota nada')
        # Sigue en el historial de la app aunque haya más de 30 entradas después.
        for i in range(35):
            lead.message_post(body='nota %d' % i, message_type='comment', subtype_xmlid='mail.mt_note')
        historial = lead.adt_api_dict(detalle=True)['historial']
        self.assertEqual([h['tipo'] for h in historial].count('vendedor'), 1)
        self.assertEqual(len(historial), 31)

    def test_motivo_de_la_reasignacion(self):
        lead = self._lead()
        self.env['adt.crm.reasignar.wizard'].create({
            'origen_id': self.asesora.id, 'destino': 'usuario', 'destino_id': self.v2.id,
            'motivo': 'Dejó <b>ADT</b>'}).action_reasignar()
        self.assertEqual(len(self._cambios(lead)), 1)
        self.assertIn('Dejó &lt;b&gt;ADT&lt;/b&gt;', self._cambios(lead).body)

    def test_vendedor_que_se_va_libera_su_cartera(self):
        self._equipo_entrante()
        lead = self._lead()
        lead.adt_intentos_sin_respuesta = 2
        pendiente = lead.activity_ids
        resumen = pendiente.summary or pendiente.activity_type_id.name
        self.asesora.active = False
        self.assertFalse(lead.user_id)
        self.assertFalse(pendiente.exists())
        self.assertEqual(lead.adt_vendedor_anterior_id, self.asesora)
        baja = self._cambios(lead)
        self.assertIn('ya no trabaja en el equipo', baja.body)
        self.assertIn(resumen, baja.body, 'Lo que dejó pendiente queda anotado')
        self.assertIn(lead, self.env['crm.lead'].search(self.env['crm.lead']._adt_dominio_disponibles()))
        # Otro vendedor lo toma.
        lead.with_user(self.v2).sudo().adt_tomar()
        self.assertEqual(lead.user_id, self.v2)
        self.assertEqual(lead.adt_intentos_sin_respuesta, 0)
        self.assertEqual(lead.activity_ids.user_id, self.v2, 'Recibe su propia próxima acción')
        toma = self._cambios(lead) - baja
        self.assertIn('Lo tomó %s (antes lo atendía %s)' % (self.v2.name, self.asesora.name), toma.body)
        self.assertEqual(toma.author_id, self.v2.partner_id)
        self.assertEqual(lead.adt_asignados_ids, self.asesora | self.v2, 'También el que ya no trabaja')
        # Ya tiene vendedor: un tercero no se lo puede quitar.
        with self.assertRaises(UserError):
            lead.with_user(self.v3).sudo().adt_tomar()

    def test_el_expediente_en_curso_pasa_con_el_prospecto(self):
        lead = self._lead()
        lead.action_adt_crear_cliente()
        expediente = self.env['adt.expediente'].create({
            'cliente_id': lead.partner_id.id, 'asesora_id': self.asesora.id})
        self.assertEqual(expediente.lead_id, lead)
        self.asesora.active = False
        self.assertEqual(expediente.asesora_id, self.asesora, 'Libre: aún nadie lo recibe')
        lead.with_user(self.v2).sudo().adt_tomar()
        self.assertEqual(expediente.asesora_id, self.v2)
        self.assertIn('OD-%04d' % expediente.id, self._cambios(lead).sorted('id')[-1].body)

    # ------------------------------------------------------------------ comisión
    def test_comision(self):
        lead = self._lead()
        lead.stage_id = self.Lead._adt_etapa('ganado')
        lead._adt_al_ganar()
        self.assertEqual(lead.adt_comision_user_id, self.asesora)
        self.assertTrue(lead.adt_comisionable)
        self.assertEqual(lead.adt_comision_estado, 'pendiente')
        lead.action_adt_validar_comision()
        self.assertEqual(lead.adt_comision_estado, 'validada')

        # Venta directa: llegó listo para financiar y nadie lo tenía → cuenta para quien hizo el expediente.
        directa = self._lead(adt_documento='70123456', mobile='976543210', adt_creada_por_expediente=True)
        directa.stage_id = self.Lead._adt_etapa('ganado')
        directa._adt_al_ganar()
        self.assertTrue(directa.adt_comisionable)
        self.assertEqual(directa.adt_comision_estado, 'pendiente', 'Igual la valida el supervisor')

        # Con la regla estricta de Ajustes, la venta directa no cuenta.
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.comision_solo_prospecto_previo', True)
        estricta = self._lead(adt_documento='71234567', mobile='976543211', adt_creada_por_expediente=True)
        estricta.stage_id = self.Lead._adt_etapa('ganado')
        estricta._adt_al_ganar()
        self.assertFalse(estricta.adt_comisionable)
        self.assertEqual(estricta.adt_comision_estado, 'no_aplica')

    # ------------------------------------------------------------------ notificaciones
    def test_push_al_asignar(self):
        with patch(MODELO + '.CrmLeadSeguimiento._adt_push') as push:
            lead = self._lead()
            lead.user_id = self.v2
        usuarios = [c.args[0] for c in push.call_args_list]
        self.assertIn(self.v2, usuarios)

    def test_push_deep_link(self):
        """El payload lleva el enlace que el host de la app usa para abrir la app de ventas."""
        lead = self._lead()
        self.assertEqual(lead._adt_deep_link('crm_lead', lead.id), 'adt://ventas/prospecto/%d' % lead.id)
        self.assertEqual(lead._adt_deep_link('crm_por_vencer', lead.id), 'adt://ventas/prospecto/%d' % lead.id)
        self.assertEqual(lead._adt_deep_link('crm_agenda', lead.id), 'adt://ventas/prospectos')
        self.assertEqual(lead._adt_deep_link('crm_comision', lead.id), 'adt://ventas/mis-ventas')
        Device = self.env['adt.fcm.device']
        with patch.object(type(Device), 'get_active_tokens_for_user', return_value=['tok']), \
                patch(MODELO + '.requests.post') as post:
            lead._adt_push(self.asesora, 'Hola', 'Cuerpo')
            self.env.cr.postcommit.run()
        cuerpo = post.call_args.kwargs['json']
        self.assertEqual(cuerpo['data']['deep_link'], 'adt://ventas/prospecto/%d' % lead.id)
        self.assertEqual(cuerpo['data']['lead_id'], str(lead.id))
        self.assertTrue(all(isinstance(v, str) for v in cuerpo['data'].values()), 'FCM solo admite textos')

    def test_encargo_del_supervisor(self):
        """Una actividad programada desde Odoo cae en el vendedor y le avisa al celular."""
        lead = self._lead()
        Act = self.env['mail.activity'].with_user(self.supervisor)
        ctx = {'default_res_model': 'crm.lead', 'default_res_id': lead.id}
        self.assertEqual(Act.with_context(**ctx).default_get(['user_id', 'res_model'])['user_id'], self.asesora.id)
        vals = {'res_model_id': self.env['ir.model']._get_id('crm.lead'), 'res_id': lead.id,
                'activity_type_id': self.llamar.id, 'summary': 'Enviar simulación', 'note': '<p>Dale los detalles</p>',
                'date_deadline': fields.Date.context_today(lead), 'user_id': self.asesora.id}
        with patch(MODELO + '.CrmLeadSeguimiento._adt_push') as push:
            act = Act.create(vals)
        self.assertEqual(push.call_count, 1)
        self.assertEqual(push.call_args.args[0], self.asesora)
        self.assertEqual(push.call_args.args[1], 'Te encargaron: Enviar simulación')
        self.assertIn('para hoy · Dale los detalles', push.call_args.args[2])
        self.assertEqual(push.call_args.kwargs['tipo'], 'crm_actividad')
        self.assertEqual(lead._adt_deep_link('crm_actividad', lead.id), 'adt://ventas/prospecto/%d' % lead.id)
        por_id = {a['id']: a for a in lead.adt_api_dict(detalle=True)['actividades']}
        self.assertEqual(por_id[act.id]['encargada_por'], self.supervisor.name)
        self.assertFalse(por_id[(lead.activity_ids - act).id]['encargada_por'], 'La del ritmo no es un encargo')
        # Lo que se agenda el propio vendedor o el sistema no avisa.
        with patch(MODELO + '.CrmLeadSeguimiento._adt_push') as push:
            self.env['mail.activity'].with_user(self.asesora).create(vals)
            lead._adt_agendar(self.llamar, fields.Date.context_today(lead), 'Sistema')
        push.assert_not_called()

    def test_aviso_antes_de_liberar(self):
        lead = self._lead()
        lejos = self._lead(adt_documento='70123456', mobile='976543210')
        params = self.Lead._adt_parametros()
        # Vence en medio día menos que el aviso configurado: entra en la ventana del aviso.
        hace = fields.Datetime.now() - timedelta(days=params['dias_proteccion'] - params['dias_aviso_proteccion'] + 0.5)
        self._antiguedad(lead, create_date=hace, adt_fecha_asignacion=hace)
        with patch(MODELO + '.CrmLeadSeguimiento._adt_push') as push:
            self.Lead._adt_cron_proteccion()
        self.assertEqual(lead.user_id, self.asesora, 'Todavía no se libera')
        avisos = [c for c in push.call_args_list if c.kwargs.get('tipo') == 'crm_por_vencer']
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0].args[0], self.asesora)
        self.assertEqual(avisos[0].args[1], 'Registra un contacto con %s' % (lead.contact_name or lead.name),
                         'Solo avisa del que está por vencer, no de %s' % lejos.name)

    def test_push_comision(self):
        lead = self._lead()
        lead.stage_id = self.Lead._adt_etapa('ganado')
        lead._adt_al_ganar()
        with patch(MODELO + '.CrmLeadSeguimiento._adt_push') as push:
            lead.action_adt_observar_comision()
        self.assertEqual(push.call_args.args[0], self.asesora)
        self.assertEqual(push.call_args.kwargs['tipo'], 'crm_comision')

    def test_recordatorio_tarde(self):
        self._lead()
        with patch(MODELO + '.CrmLeadSeguimiento._adt_push') as push:
            self.Lead._adt_cron_agenda(momento='tarde')
        titulos = {c.args[1] for c in push.call_args_list if c.args[0] == self.asesora}
        self.assertEqual(titulos, {'Te quedan pendientes de hoy'})

    def test_disciplina(self):
        self._lead()
        sin_accion = self._lead(adt_documento='70123456', mobile='976543210')
        sin_accion.activity_ids.unlink()
        self.env['adt.crm.disciplina'].flush()
        fila = self.env['adt.crm.disciplina'].search([('user_id', '=', self.asesora.id)])
        self.assertEqual(fila.abiertas, 2)
        self.assertEqual(fila.sin_accion, 1)
        self.assertEqual(fila.pct_con_accion, 50.0)

    def test_codigo_vendedor(self):
        codigo = self.asesora.adt_crm_codigo()
        self.assertEqual(len(codigo), 6)
        self.assertEqual(self.asesora.adt_crm_codigo(), codigo, 'No cambia')
        self.assertEqual(self.env['res.users'].adt_crm_por_codigo(codigo.lower()), self.asesora)
        self.assertIn('/quiero-mi-moto/' + codigo, self.asesora.adt_crm_link())


@tagged('post_install', '-at_install', 'adt_crm')
class TestSeguimientoApi(HttpCase):

    def setUp(self):
        super().setUp()
        aislar_datos(self.env)
        self.vendedor = mail_new_test_user(self.env, login='vend_api', name='Vendedor API',
                                           groups='base.group_user,sales_team.group_sale_salesman')
        self.token = self.env['adt.mobile.token'].sudo().generate_token(self.vendedor.id)[1]

    def _post(self, ruta, params):
        resp = self.url_open('/adt_crm/mobile' + ruta, data=json.dumps({'jsonrpc': '2.0', 'params': params}),
                             headers={'Content-Type': 'application/json', 'Authorization': 'Bearer %s' % self.token})
        self.assertEqual(resp.status_code, 200)
        return resp.json()['result']

    def test_agenda_y_resultado(self):
        creada = self._post('/lead/create', {'nombre': 'Rosa', 'celular': '976543210'})
        self.assertTrue(creada['success'])
        lead_id = creada['data']['id']
        self.assertEqual(creada['data']['proxima_actividad']['resumen'], 'Primer contacto')
        self.assertTrue(creada['data']['sugerencia'])

        self.env['ir.config_parameter'].sudo().set_param('adt_crm.plazos_simulacion', '24, 12,36')
        config = self._post('/catalogos', {})['data']['config']
        self.assertEqual(config['plazos'], [12, 24, 36])
        self.assertEqual(config['dias_aviso_proteccion'], 3)

        agenda = self._post('/agenda', {})['data']
        self.assertEqual(agenda['conteos']['hoy'], 1)
        self.assertEqual(agenda['conteos']['nuevos'], 1)
        self.assertEqual(agenda['hoy'][0]['id'], lead_id)

        hoy = fields.Date.today()
        res = self._post('/lead/resultado', {'id': lead_id, 'resultado': 'pidio_tiempo',
                                             'pausa_hasta': str(hoy + timedelta(days=10))})
        self.assertTrue(res['success'], res)
        self.assertEqual(res['data']['pausa_hasta'], str(hoy + timedelta(days=10)))
        agenda = self._post('/agenda', {})['data']
        self.assertEqual(agenda['conteos']['en_pausa'], 1)
        self.assertEqual(agenda['conteos']['hoy'], 0)
        pausadas = self._post('/lead/list', {'pausa': True})
        self.assertEqual(pausadas['meta']['total'], 1)

        malo = self._post('/lead/resultado', {'id': lead_id, 'resultado': 'otro'})
        self.assertEqual(malo['code'], 422)

    def test_expediente_desde_la_ficha(self):
        """La app abre el expediente desde la ficha: el cliente dio otro celular y aun así se enlaza."""
        lead_id = self._post('/lead/create', {'nombre': 'Jhon', 'celular': '966383406'})['data']['id']
        cliente = self.env['res.partner'].create({'name': 'Cliente app', 'document_number': '45678913', 'mobile': '999999999'})
        # Mismo cuerpo que manda la app: sin «params».
        resp = self.url_open('/adt_expedientes/mobile/expediente/create', data=json.dumps({
            'vals': {'cliente_id': cliente.id, 'vehiculo': 'moto_duramax_225', 'asesora_id': self.vendedor.id,
                     'state': 'por_revisar'}, 'prospecto_id': lead_id}),
            headers={'Content-Type': 'application/json', 'Authorization': 'Bearer %s' % self.token}).json()['result']
        self.assertTrue(resp['success'], resp)
        self.assertEqual(self.env['adt.expediente'].browse(resp['data']['id']).lead_id.id, lead_id)
        self.assertEqual(self._post('/lead/get', {'id': lead_id})['data']['expediente_id'], resp['data']['id'])

    def test_notas_tareas_e_idioma(self):
        lead_id = self._post('/lead/create', {'nombre': 'Rosa', 'celular': '976543210'})['data']['id']
        self._post('/lead/note', {'id': lead_id, 'texto': 'Primera <b>nota</b>\ncon dos líneas'})
        data = self._post('/lead/note', {'id': lead_id, 'texto': 'Segunda nota'})['data']
        notas = [h['texto'] for h in data['historial'] if h['tipo'] == 'nota']
        self.assertEqual(len(notas), 2, 'Cada nota queda separada')
        self.assertIn('Segunda nota', notas[0])
        self.assertIn('&lt;b&gt;nota', notas[1], 'El texto del vendedor no se interpreta como HTML')
        self.assertIn('<br', notas[1])
        # Al terminar la única tarea se agenda la siguiente de la etapa.
        hecha = self._post('/activity/done', {'activity_id': data['actividades'][0]['id']})['data']
        self.assertEqual(len(hecha['actividades']), 1)
        self.assertNotEqual(hecha['actividades'][0]['id'], data['actividades'][0]['id'])
        # Los motivos llegan en el idioma del vendedor.
        if 'es_PE' in dict(self.env['res.lang'].get_installed()):
            motivo = self.env['crm.lost.reason'].create({'name': 'Too far'})
            self.vendedor.lang = 'es_PE'
            motivo.with_context(lang='es_PE').name = 'Vive muy lejos'
            motivos = [m['nombre'] for m in self._post('/catalogos', {})['data']['motivos_perdida']]
            self.assertIn('Vive muy lejos', motivos)
            self.assertNotIn('Too far', motivos)

    def test_ya_contactado(self):
        creada = self._post('/lead/create', {'nombre': 'Luis', 'celular': '976543211', 'ya_contactado': True})
        self.assertEqual(creada['data']['etapa']['clave'], 'contactado')
        self.assertEqual(creada['data']['proxima_actividad']['resumen'], 'Seguimiento')
        self.assertTrue(creada['data']['ultimo_contacto'])

    def test_reclamar_de_bandeja(self):
        lead, _creada = self.env['crm.lead'].adt_registrar_entrante({'nombre': 'FB', 'celular': '976543212'}, 'facebook')
        self.assertFalse(lead.user_id)
        res = self._post('/lead/create', {'celular': '976 543 212'})
        self.assertTrue(res['success'])
        self.assertTrue(res['reclamado'])
        self.assertEqual(lead.user_id, self.vendedor)

    def test_tomar_prospecto_de_quien_se_fue(self):
        grupos = 'base.group_user,sales_team.group_sale_salesman'
        se_va = mail_new_test_user(self.env, login='se_va', name='Ana Se Va', groups=grupos)
        otro = mail_new_test_user(self.env, login='otro_v', name='Otro Vendedor', groups=grupos)
        Lead = self.env['crm.lead']
        lead = Lead.create({'contact_name': 'Rosa Libre', 'mobile': '976543213', 'user_id': se_va.id})
        ajeno = Lead.create({'contact_name': 'Pedro Ajeno', 'mobile': '976543214', 'user_id': otro.id})
        self.assertFalse(self._post('/lead/disponibles', {})['data'], 'Mientras trabaja nadie se lo quita')
        self.assertEqual(self._post('/lead/tomar', {'id': lead.id})['code'], 409)
        se_va.active = False
        fila, = self._post('/lead/disponibles', {'buscar': 'rosa'})['data']
        self.assertEqual((fila['id'], fila['vendedor_anterior'], fila['celular']), (lead.id, 'Ana Se Va', '•••213'))
        self.assertEqual(self._post('/agenda', {})['data']['conteos']['disponibles'], 1)
        res = self._post('/lead/tomar', {'id': lead.id})
        self.assertTrue(res['success'], res)
        self.assertEqual(lead.user_id, self.vendedor)
        self.assertEqual(res['data']['celular'], '976543213')
        textos = [h['texto'] for h in res['data']['historial'] if h['tipo'] == 'vendedor']
        self.assertEqual(len(textos), 2, 'La baja y quién lo tomó')
        self.assertEqual(self._post('/lead/tomar', {'id': ajeno.id})['code'], 409)
        self.assertFalse(self._post('/lead/disponibles', {})['data'])

    def test_registrar_prospecto_de_vendedor_archivado_antes(self):
        """Cartera de alguien archivado antes de esta versión: sigue a su nombre, pero está libre."""
        viejo = mail_new_test_user(self.env, login='viejo_v', name='Viejo', groups='base.group_user')
        lead = self.env['crm.lead'].create({'contact_name': 'Leo', 'mobile': '976543215', 'user_id': viejo.id})
        self.env.cr.execute('UPDATE res_users SET active = FALSE WHERE id = %s', [viejo.id])
        self.env['base'].invalidate_cache()
        self.assertEqual([x['id'] for x in self._post('/lead/disponibles', {})['data']], [lead.id])
        res = self._post('/lead/create', {'celular': '976543215'})
        self.assertTrue(res['reclamado'])
        self.assertEqual(lead.user_id, self.vendedor)

    def test_mi_link_y_pagina(self):
        link = self._post('/mi_link', {})['data']
        self.assertEqual(len(link['codigo']), 6)
        self.assertIn(link['url'], link['mensaje'])
        pagina = self.url_open('/quiero-mi-moto/%s' % link['codigo'])
        self.assertEqual(pagina.status_code, 200)
        self.assertIn('Vendedor API', pagina.text)
        # El formulario de la página deja el prospecto a nombre del vendedor (misma página: sin CORS).
        base = self.base_url()
        datos = {'nombre': 'Carla', 'celular': '933444999', 'v': link['codigo']}
        # Sin aceptar el uso de los datos (Ley 29733) no se registra.
        resp = self.url_open('/adt_crm/public/lead', data=json.dumps(datos),
                             headers={'Content-Type': 'text/plain', 'Origin': base})
        self.assertEqual(resp.status_code, 400)
        self.assertIn('acepta_datos', resp.json()['errores'])
        self.assertFalse(self.env['crm.lead'].search([('adt_celular', '=', '933444999')]))
        resp = self.url_open('/adt_crm/public/lead', data=json.dumps(dict(datos, acepta_datos='1')),
                             headers={'Content-Type': 'text/plain', 'Origin': base})
        self.assertEqual(resp.status_code, 200, resp.text)
        lead = self.env['crm.lead'].search([('adt_celular', '=', '933444999')])
        self.assertTrue(lead.adt_acepta_datos)
        self.assertTrue(lead.adt_acepta_datos_fecha)
        self.assertIn('acepta_datos', pagina.text)
        self.assertEqual(lead.user_id, self.vendedor)
        self.assertEqual(lead.adt_canal, 'link')
        self.assertFalse(lead.adt_asignacion_auto)
        # Un código que no existe muestra la página igual.
        self.assertEqual(self.url_open('/quiero-mi-moto/NOEXIS').status_code, 200)

    def test_mis_ventas(self):
        creada = self._post('/lead/create', {'nombre': 'Ana', 'celular': '976543213'})
        lead = self.env['crm.lead'].browse(creada['data']['id'])
        lead.stage_id = lead._adt_etapa('ganado')
        lead._adt_al_ganar()
        ventas = self._post('/mis_ventas', {})['data']
        self.assertEqual(ventas['conteos']['total'], 1)
        self.assertEqual(ventas['ventas'][0]['estado'], 'pendiente')
        self.assertEqual(self._post('/mis_ventas', {'mes': 'x'})['code'], 400)
