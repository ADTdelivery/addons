# -*- coding: utf-8 -*-
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from odoo.addons.mail.tests.common import mail_new_test_user

from .common import aislar_datos


class AdtCrmCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, mail_notrack=True))
        aislar_datos(cls.env)
        cls.asesora = mail_new_test_user(cls.env, login='asesora_crm', name='Asesora CRM',
                                         groups='base.group_user,sales_team.group_sale_salesman')
        cls.Lead = cls.env['crm.lead']
        cls.cliente = cls.env['res.partner'].create({
            'name': 'Juan Pérez Quispe', 'document_number': '45678912', 'mobile': '987654321'})
        cls.moto = cls.env['financing.vehicle'].search([], limit=1) or cls.env['financing.vehicle'].create({
            'name': 'Moto prueba', 'importe_financiar': 8000, 'tea': 0.6, 'cuota_inicial': 1000,
            'cargo_diario': 1})

    def _clave(self, lead):
        return lead.stage_id.adt_clave

    def _lead(self, **vals):
        base = {'adt_canal': 'tienda', 'adt_documento': '45678912', 'mobile': '987654321',
                'user_id': self.asesora.id}
        base.update(vals)
        return self.Lead.create(base)


@tagged('post_install', '-at_install', 'adt_crm')
class TestFlujo(AdtCrmCase):

    def test_etapas_y_datos_iniciales(self):
        claves = self.env['crm.stage'].search([('adt_clave', '!=', False)], order='sequence').mapped('adt_clave')
        self.assertEqual(claves, ['nuevo', 'contactado', 'simulado', 'evaluacion', 'expediente', 'aprobado', 'ganado'])
        self.assertFalse(self.env.ref('crm.stage_lead1', raise_if_not_found=False),
                         'Las etapas por defecto de crm sin oportunidades se eliminan')

    def test_crear_normaliza_y_enlaza_cliente(self):
        lead = self._lead(adt_documento=' 4567-8912 ', mobile='+51 987 654 321',
                          adt_nombres='juan', adt_apellido_paterno='Pérez', adt_apellido_materno='Quispe',
                          adt_vehiculo_id=self.moto.id)
        self.assertEqual(lead.type, 'opportunity')
        self.assertEqual(lead.adt_documento, '45678912')
        self.assertEqual(lead.adt_celular, '987654321')
        self.assertEqual(lead.adt_tipo_documento, 'dni')
        self.assertEqual(lead.partner_id, self.cliente, 'Se enlaza al cliente con el mismo documento')
        self.assertEqual(lead.contact_name, 'juan Pérez Quispe')
        self.assertEqual(lead.source_id, self.env.ref('adt_crm.utm_source_tienda'))
        self.assertIn(self.moto.name, lead.name)
        self.assertEqual(self._clave(lead), 'nuevo')

    def test_duplicado(self):
        primera = self._lead()
        segunda = self._lead(adt_documento=False, mobile='987 654 321')
        self.assertEqual(segunda.adt_duplicado_id, primera)
        self.assertEqual(self.Lead._adt_buscar_abierta(documento='45678912'), primera)

    def test_simulacion_avanza_y_completa(self):
        lead = self._lead()
        sim = self.env['financing.simulation'].create({
            'vehicle_id': self.moto.id, 'plazo_meses': 12, 'partner_id': self.cliente.id})
        self.assertEqual(sim.lead_id, lead, 'Se enlaza sola a la oportunidad abierta del cliente')
        self.assertEqual(self._clave(lead), 'simulado')
        self.assertEqual(lead.expected_revenue, sim.importe_financiar)
        self.assertEqual(lead.adt_vehiculo_id, self.moto)
        self.assertEqual(lead.adt_simulacion_count, 1)

    def test_wizard_simulacion_enlaza_oportunidad_sin_cliente(self):
        lead = self._lead(adt_documento=False, mobile='912345678')
        self.assertFalse(lead.partner_id)
        wizard = self.env['financing.simulation.wizard'].create({
            'vehicle_id': self.moto.id, 'plazo_meses': 18, 'lead_id': lead.id})
        wizard.action_calcular()
        self.assertEqual(wizard.simulation_id.lead_id, lead)
        self.assertEqual(self._clave(lead), 'simulado')

    def test_sentinel_pasa_a_evaluacion(self):
        lead = self._lead()
        self.env['adt.sentinel.report'].create({'document_number': '45678912'})
        self.assertEqual(self._clave(lead), 'evaluacion')

    def test_solo_avanza(self):
        lead = self._lead()
        lead.stage_id = self.Lead._adt_etapa('evaluacion')
        self.env['financing.simulation'].create({
            'vehicle_id': self.moto.id, 'plazo_meses': 12, 'partner_id': self.cliente.id})
        self.assertEqual(self._clave(lead), 'evaluacion', 'Una simulación no regresa la oportunidad')

    def test_expediente_aprobado_y_cuenta_ganada(self):
        lead = self._lead()
        expediente = self.env['adt.expediente'].create({'cliente_id': self.cliente.id, 'asesora_id': self.asesora.id})
        self.assertEqual(expediente.lead_id, lead)
        self.assertEqual(self._clave(lead), 'expediente')

        expediente.action_mark_aprobado_sin_desembolso()
        self.assertEqual(self._clave(lead), 'aprobado')

        cuenta = self.env['adt.comercial.cuentas'].create({'partner_id': self.cliente.id})
        self.assertFalse(cuenta.lead_id, 'Una cuenta en borrador no se enlaza todavía')
        cuenta.write({'state': 'en_curso'})
        self.assertEqual(cuenta.lead_id, lead)
        self.assertEqual(cuenta.expediente_id, expediente)
        self.assertEqual(self._clave(lead), 'ganado')
        self.assertEqual(lead.probability, 100)
        self.assertEqual(lead.adt_cuenta_id, cuenta)

    def test_expediente_sin_oportunidad_la_crea(self):
        expediente = self.env['adt.expediente'].create({'cliente_id': self.cliente.id, 'asesora_id': self.asesora.id})
        lead = expediente.lead_id
        self.assertTrue(lead)
        self.assertEqual(lead.partner_id, self.cliente)
        self.assertEqual(lead.adt_canal, 'app')
        self.assertEqual(lead.user_id, self.asesora)
        self.assertEqual(self._clave(lead), 'expediente')

    def test_expediente_enlaza_prospecto_sin_documento(self):
        self.cliente.write({'nombre_completo': 'Juan', 'apellido_paterno': 'Pérez', 'apellido_materno': 'Quispe'})
        lead = self._lead(adt_documento=False, contact_name='juancho peres', mobile='+51 987 654 321')
        self.assertFalse(lead.partner_id)
        antes = self.Lead.search_count([])
        expediente = self.env['adt.expediente'].create({'cliente_id': self.cliente.id, 'asesora_id': self.asesora.id})
        self.assertEqual(expediente.lead_id, lead)
        self.assertEqual(self.Lead.search_count([]), antes, 'No se crea otra oportunidad')
        self.assertEqual(self._clave(lead), 'expediente')
        self.assertEqual(lead.partner_id, self.cliente)
        self.assertEqual(lead.adt_documento, '45678912')
        self.assertEqual((lead.adt_nombres, lead.adt_apellido_paterno, lead.adt_apellido_materno),
                         ('Juan', 'Pérez', 'Quispe'))
        self.assertEqual(lead.contact_name, 'Juan Pérez Quispe')
        self.assertTrue(any('juancho peres' in (m.body or '') for m in lead.message_ids))

    def _expediente_desde(self, lead):
        return self.env['adt.expediente'].with_context(adt_crm_prospecto_id=lead.id).create(
            {'cliente_id': self.cliente.id, 'asesora_id': self.asesora.id})

    def test_expediente_desde_prospecto(self):
        """Se enlaza al prospecto de origen aunque no coincidan el celular ni el nombre."""
        lead = self._lead(adt_documento=False, contact_name='Jhon', mobile='966383406')
        antes = self.Lead.search_count([])
        expediente = self._expediente_desde(lead)
        self.assertEqual(expediente.lead_id, lead)
        self.assertEqual(self.Lead.search_count([]), antes, 'No se crea otra oportunidad')
        self.assertEqual(lead.partner_id, self.cliente)
        self.assertEqual(lead.adt_documento, '45678912')
        self.assertEqual(self._clave(lead), 'expediente')

    def test_expediente_manda_el_nombre_del_cliente(self):
        """También si el prospecto ya tenía el documento; el título escrito a mano no se toca."""
        self.cliente.write({'nombre_completo': 'Juan', 'apellido_paterno': 'Pérez', 'apellido_materno': 'Quispe'})
        lead = self._lead(contact_name='Juancho')
        lead.write({'contact_name': 'Juancho', 'name': 'Juancho — Moto'})
        self.assertEqual(self._expediente_desde(lead).lead_id, lead)
        self.assertEqual(lead.contact_name, 'Juan Pérez Quispe')
        self.assertEqual(lead.adt_apellido_paterno, 'Pérez')
        self.assertEqual(lead.name, 'Juan Pérez Quispe — Moto')
        manual = self._lead(adt_documento=False, contact_name='Pepe', name='Flota de Pepe', mobile='966383406')
        manual._adt_identificar(self.cliente)
        self.assertEqual(manual.name, 'Flota de Pepe')

    def test_expediente_desde_prospecto_que_no_corresponde(self):
        # El prospecto ya tiene otro documento: es otra persona.
        otro = self._lead(adt_documento='40404040', contact_name='Otra persona', mobile='912345678')
        expediente = self._expediente_desde(otro)
        self.assertNotEqual(expediente.lead_id, otro)
        self.assertTrue(any('no se enlazó' in (m.body or '') for m in otro.message_ids))

    def test_expediente_desde_prospecto_cliente_de_otra_asesora(self):
        """Abrirlo desde un prospecto propio no le quita el cliente a quien ya lo atiende."""
        otra = mail_new_test_user(self.env, login='otra_crm2', name='Otra CRM',
                                  groups='base.group_user,sales_team.group_sale_salesman')
        ajeno = self._lead(user_id=otra.id)
        propio = self._lead(adt_documento=False, contact_name='Jhon', mobile='966383406')
        self.assertEqual(self._expediente_desde(propio).lead_id, ajeno)
        self.assertFalse(propio.partner_id)

    def test_expediente_no_toma_a_un_familiar_con_el_mismo_celular(self):
        familiar = self._lead(adt_documento=False, contact_name='Rosa Huamán')
        expediente = self.env['adt.expediente'].create({'cliente_id': self.cliente.id, 'asesora_id': self.asesora.id})
        self.assertNotEqual(expediente.lead_id, familiar)
        self.assertEqual(familiar.contact_name, 'Rosa Huamán')

    def test_expediente_no_toma_prospecto_ajeno(self):
        otra = mail_new_test_user(self.env, login='otra_crm', name='Otra CRM',
                                  groups='base.group_user,sales_team.group_sale_salesman')
        ajeno = self._lead(adt_documento=False, contact_name='Ajeno', user_id=otra.id)
        otro_doc = self._lead(adt_documento='40404040', contact_name='Otra persona')
        otro_celular = self._lead(adt_documento=False, contact_name='Otro celular', mobile='912345678')
        expediente = self.env['adt.expediente'].create({'cliente_id': self.cliente.id, 'asesora_id': self.asesora.id})
        self.assertNotIn(expediente.lead_id, ajeno | otro_doc | otro_celular)
        self.assertFalse((ajeno | otro_doc | otro_celular).mapped('partner_id'))

    def test_expediente_rechazado_pierde(self):
        lead = self._lead()
        expediente = self.env['adt.expediente'].create({'cliente_id': self.cliente.id, 'asesora_id': self.asesora.id})
        expediente.write({'state': 'rechazado', 'motivo_rechazo': 'Ingresos no sustentados'})
        lead = lead.with_context(active_test=False)
        self.assertFalse(lead.active)
        self.assertEqual(lead.lost_reason, self.env.ref('adt_crm.motivo_expediente_rechazado'))

    def test_cuenta_sin_oportunidad_no_crea(self):
        otro = self.env['res.partner'].create({'name': 'Cliente migrado', 'document_number': '11223344'})
        self.env['adt.comercial.cuentas'].create({'partner_id': otro.id, 'state': 'en_curso'})
        self.assertFalse(self.Lead.search([('partner_id', '=', otro.id)]))

    def test_recompra_desde_seguimiento(self):
        otro = self.env['res.partner'].create({'name': 'Cliente fiel', 'document_number': '55667788',
                                               'mobile': '955667788'})
        seguimiento = self.env['adt.cliente.seguimiento'].create({'partner_id': otro.id, 'user_id': self.asesora.id})
        self.assertFalse(seguimiento.lead_ids)
        seguimiento.estado = 'interesado'
        lead = seguimiento.lead_ids
        self.assertEqual(len(lead), 1)
        self.assertEqual(lead.adt_tipo_oportunidad, 'recompra')
        self.assertEqual(self._clave(lead), 'contactado')
        # Marcarlo de nuevo no duplica.
        seguimiento.estado = 'contactado'
        seguimiento.estado = 'interesado'
        self.assertEqual(len(seguimiento.lead_ids), 1)
        # Ganar la recompra cierra el seguimiento.
        lead.stage_id = self.Lead._adt_etapa('ganado')
        self.assertEqual(seguimiento.estado, 'nuevo_prestamo')

    def test_alerta_cliente_con_credito_activo(self):
        cuenta = self.env['adt.comercial.cuentas'].create({'partner_id': self.cliente.id})
        cuenta.write({'state': 'en_curso'})
        lead = self._lead()
        self.assertIn(cuenta.display_name, lead.adt_alerta_cliente)

    def test_crear_cliente_desde_oportunidad(self):
        lead = self._lead(adt_documento='70123456', mobile='976543210', adt_nombres='Rosa',
                          adt_apellido_paterno='Mamani', adt_apellido_materno='Flores')
        self.assertFalse(lead.partner_id)
        lead.action_adt_crear_cliente()
        self.assertEqual(lead.partner_id.document_number, '70123456')
        self.assertEqual(lead.partner_id.name, 'Rosa Mamani Flores')

    def test_cron_seguimiento(self):
        lead = self._lead()
        estancada = self._lead(adt_documento='12312312', mobile='912312312')
        estancada.stage_id = self.Lead._adt_etapa('simulado')
        # Sin próxima acción (el vendedor la cerró sin agendar otra).
        estancada.activity_ids.unlink()
        hace = fields.Datetime.now() - timedelta(days=10)
        self.Lead.flush()
        self.env.cr.execute('UPDATE crm_lead SET create_date = %s, date_last_stage_update = %s WHERE id IN %s',
                            (hace, hace, (lead.id, estancada.id)))
        self.Lead.invalidate_cache()
        self.Lead._adt_cron_seguimiento()
        self.assertEqual(lead.activity_ids.activity_type_id, self.env.ref('adt_crm.actividad_llamar'))
        self.assertEqual(estancada.activity_ids.activity_type_id, self.env.ref('adt_crm.actividad_revisar'))
        # Al día siguiente no se duplica.
        self.Lead._adt_cron_seguimiento()
        self.assertEqual(len(lead.activity_ids), 1)

    def test_dashboard(self):
        self._lead()
        datos = self.env['adt.crm.dashboard'].get_dashboard_data()
        self.assertEqual(datos['etapas'][0]['clave'], 'nuevo')
        self.assertGreaterEqual(datos['etapas'][0]['n'], 1)
        self.assertGreaterEqual(datos['nuevas_30'], 1)
        propios = self.env['adt.crm.dashboard'].get_dashboard_data(user_id=self.asesora.id)
        self.assertEqual(propios['abiertas'], 1)
