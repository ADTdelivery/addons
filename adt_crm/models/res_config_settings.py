# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    adt_crm_dias_sin_contacto = fields.Integer(
        string='Días para alertar un prospecto sin contactar', default=1,
        config_parameter='adt_crm.dias_sin_contacto')
    adt_crm_dias_estancado = fields.Integer(
        string='Días para alertar una oportunidad sin movimiento', default=7,
        config_parameter='adt_crm.dias_estancado')
    adt_crm_equipo_entrante_id = fields.Many2one(
        'crm.team', string='Equipo para prospectos entrantes',
        config_parameter='adt_crm.equipo_entrante_id',
        help='Equipo al que entran los prospectos de la web, Facebook y WhatsApp. Con la '
             'asignación automática de Odoo activada se reparten entre sus miembros.')
    adt_crm_web_origenes = fields.Char(
        string='Dominios permitidos del formulario web', config_parameter='adt_crm.web_origenes',
        help='Separados por coma, por ejemplo: https://adt.pe,https://www.adt.pe. Vacío: solo '
             'se aceptan envíos sin cabecera Origin (servidor a servidor).')
    adt_crm_web_limite_ip = fields.Integer(
        string='Máximo de prospectos por IP y hora', default=5, config_parameter='adt_crm.web_limite_ip')
    adt_crm_meta_verify_token = fields.Char(
        string='Token de verificación del webhook', config_parameter='adt_crm.meta_verify_token')
    adt_crm_meta_app_secret = fields.Char(
        string='App secret de Meta', config_parameter='adt_crm.meta_app_secret',
        help='Se usa para comprobar la firma X-Hub-Signature-256. Sin él, el webhook rechaza los eventos.')
    adt_crm_meta_page_token = fields.Char(
        string='Token de página (Lead Ads)', config_parameter='adt_crm.meta_page_token')
    adt_crm_meta_graph_version = fields.Char(
        string='Versión de Graph API', default='v21.0', config_parameter='adt_crm.meta_graph_version')
