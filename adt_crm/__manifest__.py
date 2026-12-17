# -*- coding: utf-8 -*-
{
    'name': 'ADT CRM',
    'version': '15.0.1.5.0',
    'category': 'Sales/CRM',
    'summary': 'Prospectos y oportunidades de venta de motos: del primer contacto al crédito en curso',
    'description': """
ADT CRM
=======
Pipeline comercial sobre el CRM nativo de Odoo, conectado con lo que ya existe en ADT:

* Etapas propias: Nuevo, Contactado, Simulado, Evaluación, Expediente en curso, Aprobado, Ganado.
* Enlaces con la simulación de cuotas, Sentinel, el expediente y la cuenta comercial. La
  oportunidad avanza sola cuando el expediente cambia de estado o la cuenta pasa a "en curso".
* Recompra: un seguimiento marcado como "Interesado" crea una oportunidad.
* Alertas: prospectos sin contactar y oportunidades sin movimiento.
* Seguimiento del vendedor: siempre una próxima acción, resultado de cada contacto
  (avanzó / pidió tiempo / no contestó / no le interesa), pausas y 3 intentos.
* Dueño del prospecto: protección de 15 días desde el último contacto, reparto por turnos
  de los prospectos de Facebook y la web, bandeja del supervisor y reasignación de cartera.
* Cuando un vendedor se va (se archiva su usuario) sus prospectos quedan libres: otro los toma
  desde la app o el supervisor los asigna. Cada cambio de vendedor queda en el historial.
* Link personal del vendedor (/quiero-mi-moto/CÓDIGO) y comisión validada por el supervisor.
* API para la app de asesoras (mismo token que adt_expedientes).
* Canales de entrada: formulario web, Facebook Lead Ads y WhatsApp Business (webhook de Meta).

Diseño: ver propuesta-adt-crm.md en la raíz del repositorio.
    """,
    'author': 'CM Innovación',
    'depends': [
        'crm',
        'adt_clientes_extension',
        'adt_simulador_prospecto_financiamiento',
        'adt_sentinel',
        'adt_expedientes',
        'adt_comercial',
    ],
    'external_dependencies': {'python': ['requests']},
    'data': [
        'security/ir.model.access.csv',
        'data/crm_stage_data.xml',
        'data/crm_lost_reason_data.xml',
        'data/mail_activity_type_data.xml',
        'data/mail_message_subtype_data.xml',
        'data/utm_source_data.xml',
        'data/crm_stage_ritmo_data.xml',
        'data/ir_cron_data.xml',
        'views/crm_lead_views.xml',
        'views/crm_stage_views.xml',
        'views/crm_reporting_views.xml',
        'views/related_views.xml',
        'views/webhook_log_views.xml',
        'views/res_config_settings_views.xml',
        'views/crm_seguimiento_views.xml',
        'views/pagina_vendedor.xml',
        'views/menus.xml',
        'wizard/financing_simulation_wizard_views.xml',
    ],
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
