# -*- coding: utf-8 -*-
from datetime import datetime, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

ZONA = 'America/Lima'
# Tareas programadas cuya hora y estado se manejan desde Ajustes.
CRON_AGENDA = 'adt_crm.ir_cron_adt_crm_agenda'
CRON_TARDE = 'adt_crm.ir_cron_adt_crm_agenda_tarde'


def proxima_ejecucion(hora, ahora=None):
    """Próxima vez (UTC naive, como guarda Odoo) en que en Lima son las `hora` (float, 8.5 = 8:30)."""
    tz = pytz.timezone(ZONA)
    ahora_lima = pytz.utc.localize(ahora or fields.Datetime.now()).astimezone(tz)
    h, m = int(hora), int(round((hora - int(hora)) * 60))
    objetivo = tz.localize(datetime.combine(ahora_lima.date(), datetime.min.time()).replace(hour=h % 24, minute=m % 60))
    if objetivo <= ahora_lima:
        objetivo = tz.localize(datetime.combine(ahora_lima.date() + timedelta(days=1), objetivo.time()))
    return objetivo.astimezone(pytz.utc).replace(tzinfo=None)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    adt_crm_dias_sin_contacto = fields.Integer(
        string='Días para alertar un prospecto sin contactar', default=1,
        config_parameter='adt_crm.dias_sin_contacto')
    adt_crm_dias_estancado = fields.Integer(
        string='Días para alertar una oportunidad sin movimiento', default=7,
        config_parameter='adt_crm.dias_estancado')
    adt_crm_dias_proteccion = fields.Integer(
        string='Días de protección del prospecto', default=15, config_parameter='adt_crm.dias_proteccion',
        help='Si el vendedor no registra un contacto en estos días, el prospecto vuelve a la bandeja.')
    adt_crm_pausa_max_dias = fields.Integer(
        string='Pausa máxima (días)', default=90, config_parameter='adt_crm.pausa_max_dias')
    adt_crm_horas_contacto = fields.Float(
        string='Horas para contactar un prospecto repartido', default=2.0,
        config_parameter='adt_crm.horas_contacto',
        help='Horas hábiles. Si el vendedor no lo intenta en ese plazo, pasa al siguiente.')
    adt_crm_max_reasignaciones = fields.Integer(
        string='Reasignaciones antes de ir a la bandeja', default=2,
        config_parameter='adt_crm.max_reasignaciones')
    adt_crm_hora_inicio = fields.Integer(string='Inicio del horario de atención', default=8,
                                         config_parameter='adt_crm.hora_inicio')
    adt_crm_hora_fin = fields.Integer(string='Fin del horario de atención', default=20,
                                      config_parameter='adt_crm.hora_fin')
    adt_crm_reparto_manual = fields.Boolean(
        string='Repartir a mano', config_parameter='adt_crm.reparto_manual',
        help='Sin reparto automático: los prospectos de Facebook y la web quedan en la bandeja '
             'del supervisor.')
    adt_crm_equipo_entrante_id = fields.Many2one(
        'crm.team', string='Equipo para prospectos entrantes',
        config_parameter='adt_crm.equipo_entrante_id',
        help='Equipo al que entran los prospectos de la web, Facebook y WhatsApp. Se reparten por '
             'turnos entre sus miembros; su líder es el supervisor que recibe la bandeja.')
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

    # ------------------------------------------------------------------ reglas comerciales ADT
    adt_crm_max_intentos = fields.Integer(
        string='Intentos sin respuesta antes de cerrar', default=3, config_parameter='adt_crm.max_intentos',
        help='Al llegar a este número de «No contestó» seguidos, la oportunidad se cierra como perdida.')
    adt_crm_dias_extra_pausa = fields.Integer(
        string='Días de gracia después de una pausa', default=3, config_parameter='adt_crm.dias_extra_pausa',
        help='Cuando termina la pausa («pidió tiempo»), el vendedor tiene estos días más antes de perder el prospecto.')
    adt_crm_dias_aviso_proteccion = fields.Integer(
        string='Avisar antes de liberar (días)', default=3, config_parameter='adt_crm.dias_aviso_proteccion',
        help='Días antes de que el prospecto vuelva a la bandeja en que se avisa al vendedor (aviso al '
             'celular y mensaje en la ficha). 0: sin aviso.')
    adt_crm_proteccion_pausada = fields.Boolean(
        string='No liberar prospectos (transición)', config_parameter='adt_crm.proteccion_pausada',
        help='Los prospectos sin contacto no vuelven a la bandeja; el vendedor igual recibe el aviso. '
             'Útil mientras los vendedores empiezan a usar la app.')
    adt_crm_comision_solo_prospecto_previo = fields.Boolean(
        string='Solo comisión con prospecto previo', config_parameter='adt_crm.comision_solo_prospecto_previo',
        help='Activado: la venta directa por expediente (cliente que llega listo para financiar y nadie '
             'tenía) no cuenta para comisión. Desactivado: cuenta, y el supervisor la valida como las demás.')
    adt_crm_url_privacidad = fields.Char(
        string='Política de privacidad', config_parameter='adt_crm.url_privacidad',
        help='Enlace que se muestra junto a la casilla de aceptación en la página del link del vendedor.')
    adt_crm_plazos_simulacion = fields.Char(
        string='Plazos de simulación en la app (meses)', default='12,18,24,36',
        config_parameter='adt_crm.plazos_simulacion', help='Separados por coma.')
    adt_crm_hora_agenda = fields.Float(
        string='Hora del aviso de la agenda', default=8.0, config_parameter='adt_crm.hora_agenda')
    adt_crm_hora_recordatorio = fields.Float(
        string='Hora del recordatorio de pendientes', default=15.5, config_parameter='adt_crm.hora_recordatorio')
    adt_crm_agenda_activa = fields.Boolean(string='Aviso de la agenda cada mañana')
    adt_crm_recordatorio_activo = fields.Boolean(string='Recordatorio de pendientes por la tarde')

    @api.model
    def get_values(self):
        res = super().get_values()
        agenda = self.env.ref(CRON_AGENDA, raise_if_not_found=False)
        tarde = self.env.ref(CRON_TARDE, raise_if_not_found=False)
        res.update(adt_crm_agenda_activa=bool(agenda and agenda.sudo().active),
                   adt_crm_recordatorio_activo=bool(tarde and tarde.sudo().active))
        return res

    def set_values(self):
        self._adt_crm_validar()
        super().set_values()
        for xmlid, activo, hora in ((CRON_AGENDA, self.adt_crm_agenda_activa, self.adt_crm_hora_agenda),
                                    (CRON_TARDE, self.adt_crm_recordatorio_activo, self.adt_crm_hora_recordatorio)):
            cron = self.env.ref(xmlid, raise_if_not_found=False)
            if not cron:
                continue
            cron = cron.sudo().with_context(active_test=False)
            vals = {'active': activo}
            if activo:
                vals['nextcall'] = proxima_ejecucion(hora)
            cron.write(vals)

    @api.model
    def _adt_crm_programar_avisos(self):
        """Deja la agenda y el recordatorio en su próxima hora real (hora de Lima de Ajustes), para que
        no salgan apenas se instala o actualiza el módulo si la hora de hoy ya pasó."""
        ICP = self.env['ir.config_parameter'].sudo()
        for xmlid, clave, defecto in ((CRON_AGENDA, 'adt_crm.hora_agenda', 8.0),
                                      (CRON_TARDE, 'adt_crm.hora_recordatorio', 15.5)):
            cron = self.env.ref(xmlid, raise_if_not_found=False)
            if not cron:
                continue
            try:
                hora = float(ICP.get_param(clave) or defecto)
            except (TypeError, ValueError):
                hora = defecto
            cron.sudo().with_context(active_test=False).write({'nextcall': proxima_ejecucion(hora)})

    def _adt_crm_validar(self):
        for rec in self:
            if not 0 <= rec.adt_crm_hora_inicio < rec.adt_crm_hora_fin <= 24:
                raise ValidationError(_('El horario de atención debe ir de una hora menor a una mayor (0 a 24).'))
            for hora in (rec.adt_crm_hora_agenda, rec.adt_crm_hora_recordatorio):
                if not 0 <= hora < 24:
                    raise ValidationError(_('Las horas de los avisos van de 00:00 a 23:59.'))
            if rec.adt_crm_max_intentos < 1:
                raise ValidationError(_('Debe haber al menos 1 intento sin respuesta antes de cerrar.'))
            if rec.adt_crm_dias_proteccion < 1:
                raise ValidationError(_('Los días de protección deben ser al menos 1.'))
            if rec.adt_crm_dias_extra_pausa < 0 or rec.adt_crm_dias_aviso_proteccion < 0:
                raise ValidationError(_('Los días no pueden ser negativos.'))
            plazos = [x.strip() for x in (rec.adt_crm_plazos_simulacion or '').split(',') if x.strip()]
            if not plazos or not all(x.isdigit() and 0 < int(x) <= 120 for x in plazos):
                raise ValidationError(_('Los plazos de simulación deben ser meses separados por coma, por ejemplo 12,18,24,36.'))

