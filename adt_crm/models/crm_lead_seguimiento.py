# -*- coding: utf-8 -*-
"""Seguimiento del vendedor, propiedad del prospecto, reparto y comisiones.

Reglas (ver doc/flujo-crm.excalidraw):

* **Siempre hay una próxima acción.** Al crear, asignar o cambiar de etapa una oportunidad sin
  actividad pendiente se agenda la sugerida para su etapa (ritmo configurado en la etapa). En la app, cada contacto se
  cierra con un resultado (avanzó, pidió tiempo, no contestó, no le interesa) que agenda lo
  siguiente o la cierra.
* **3 intentos sin respuesta = perdida** por «No contesta».
* **Pausa:** «pidió tiempo» la deja en pausa hasta una fecha (máx. 90 días) con la llamada
  agendada ese día. En pausa no cuenta como estancada.
* **Dueño del prospecto:** el vendedor asignado. La protección se cuenta desde el último
  contacto realizado (no desde una actividad agendada); vence a los N días (15) sin contacto y
  la oportunidad vuelve a la bandeja del supervisor. Una pausa la extiende hasta 3 días después
  de la fecha de la pausa.
* **Reparto:** los prospectos que entran solos (página de Facebook, web, WhatsApp de la
  empresa) se reparten por turnos entre los miembros del equipo entrante. Si el vendedor no
  intenta contactarlo en X horas hábiles (2), pasa al siguiente; tras 2 reasignaciones va a la
  bandeja del supervisor.
* **Comisión:** al ganar se guarda el vendedor; es comisionable si la oportunidad se registró
  antes del expediente (no la creó el expediente). El supervisor la valida u observa.
"""
import logging
from datetime import datetime, time, timedelta

import pytz
import requests
from markupsafe import escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.osv import expression

_logger = logging.getLogger(__name__)

ZONA = 'America/Lima'
RESULTADOS = [
    ('avanzo', 'Avanzó'),
    ('pidio_tiempo', 'Pidió tiempo'),
    ('no_contesto', 'No contestó'),
    ('no_interesa', 'No le interesa'),
]
ESTADOS_COMISION = [
    ('pendiente', 'Por validar'),
    ('validada', 'Validada'),
    ('observada', 'Observada'),
    ('no_aplica', 'No aplica'),
]
# Etapas en las que el prospecto es del vendedor y puede perder la protección. Desde el
# expediente la oportunidad sigue al expediente y ya no se libera.
ETAPAS_PROTEGIDAS = ('nuevo', 'contactado', 'simulado', 'evaluacion')
# Etapas que el vendedor mueve a mano (las siguientes las mueve el sistema).
ETAPAS_MANUALES = ('nuevo', 'contactado', 'simulado', 'evaluacion')
# Canales que entran sin dueño y se reparten.
CANALES_REPARTO = ('facebook', 'web', 'whatsapp')
# Avisos que abren la ficha del prospecto; el resto abre la agenda o Mis ventas.
TIPOS_PUSH_FICHA = ('crm_lead', 'crm_por_vencer', 'crm_actividad')
# Mensajes del historial que cuentan un cambio de vendedor.
SUBTIPO_CAMBIO_VENDEDOR = 'adt_crm.mt_cambio_vendedor'
# Reglas configurables (Ajustes › CRM › Reglas comerciales ADT): ver _adt_parametros. El ritmo de
# seguimiento por etapa se configura en cada etapa (crm.stage.adt_seguimiento_*).
PLAZOS_SIMULACION = '12,18,24,36'


def _lima(dt):
    """Datetime UTC naive de Odoo → hora de Lima (aware)."""
    return pytz.utc.localize(dt).astimezone(pytz.timezone(ZONA))


def _utc(dt_lima):
    return dt_lima.astimezone(pytz.utc).replace(tzinfo=None)


class CrmLeadSeguimiento(models.Model):
    _inherit = 'crm.lead'

    # ------------------------------------------------------------------ seguimiento
    adt_ultimo_contacto = fields.Datetime(
        string='Último contacto', readonly=True, copy=False,
        help='Última vez que el vendedor habló con el prospecto (avanzó o pidió tiempo). '
             'La protección del prospecto se cuenta desde aquí.')
    adt_ultimo_intento = fields.Datetime(
        string='Último intento de contacto', readonly=True, copy=False,
        help='Último resultado registrado, aunque no haya contestado.')
    adt_ultimo_resultado = fields.Selection(RESULTADOS, string='Último resultado', readonly=True, copy=False)
    adt_intentos_sin_respuesta = fields.Integer(string='Intentos sin respuesta', readonly=True, copy=False)
    adt_pausa_hasta = fields.Date(
        string='En pausa hasta', copy=False, tracking=True, index=True,
        help='El prospecto pidió tiempo: no se le insiste hasta esta fecha.')

    # ------------------------------------------------------------------ propiedad y reparto
    adt_fecha_asignacion = fields.Datetime(string='Asignada el', readonly=True, copy=False)
    adt_asignacion_auto = fields.Boolean(string='Asignada por reparto', readonly=True, copy=False)
    adt_asignados_ids = fields.Many2many(
        'res.users', 'adt_crm_lead_asignados_rel', 'lead_id', 'user_id',
        string='Vendedores que la tuvieron', readonly=True, copy=False,
        context={'active_test': False})  # también los que ya no trabajan
    adt_vendedor_anterior_id = fields.Many2one(
        'res.users', string='Vendedor anterior', readonly=True, copy=False,
        help='Quién la atendía antes del último cambio de vendedor.')
    adt_proteccion_hasta = fields.Datetime(
        string='Protegida hasta', compute='_compute_adt_proteccion_hasta',
        help='Si hasta esta fecha no hay un nuevo contacto, vuelve a la bandeja del supervisor.')
    # Ley 29733 (protección de datos personales): el prospecto que deja sus datos en la página
    # del vendedor acepta que se le contacte; queda constancia de cuándo.
    adt_acepta_datos = fields.Boolean(string='Aceptó el uso de sus datos', readonly=True, copy=False)
    adt_acepta_datos_fecha = fields.Datetime(string='Fecha de aceptación', readonly=True, copy=False)
    adt_creada_por_expediente = fields.Boolean(
        string='Creada por el expediente', readonly=True, copy=False,
        help='No se registró como prospecto: se creó sola al registrar el expediente.')

    # ------------------------------------------------------------------ comisión
    adt_comision_user_id = fields.Many2one('res.users', string='Vendedor de la venta', copy=False, tracking=True)
    adt_comisionable = fields.Boolean(string='Comisionable', copy=False, tracking=True)
    adt_comision_estado = fields.Selection(ESTADOS_COMISION, string='Comisión', copy=False, tracking=True, index=True)
    adt_comision_nota = fields.Char(string='Nota de comisión', copy=False)

    # ================================================================== computes
    @api.depends('user_id', 'adt_ultimo_contacto', 'adt_fecha_asignacion', 'adt_pausa_hasta', 'create_date')
    def _compute_adt_proteccion_hasta(self):
        params = self._adt_parametros()
        dias = params['dias_proteccion']
        for lead in self:
            if not lead.user_id:
                lead.adt_proteccion_hasta = False
                continue
            base = max([d for d in (lead.adt_ultimo_contacto, lead.adt_fecha_asignacion, lead.create_date) if d]
                       or [fields.Datetime.now()])
            hasta = base + timedelta(days=dias)
            if lead.adt_pausa_hasta:
                hasta = max(hasta, datetime.combine(lead.adt_pausa_hasta, time.max).replace(microsecond=0)
                            + timedelta(days=params['dias_extra_pausa']))
            lead.adt_proteccion_hasta = hasta

    # ================================================================== parámetros
    @api.model
    def _adt_parametros(self):
        params = super()._adt_parametros()
        ICP = self.env['ir.config_parameter'].sudo()

        def entero(clave, defecto):
            try:
                return int(ICP.get_param(clave) or defecto)
            except (TypeError, ValueError):
                return defecto

        try:
            horas = float(ICP.get_param('adt_crm.horas_contacto') or 2)
        except (TypeError, ValueError):
            horas = 2.0
        plazos = sorted({int(x) for x in (ICP.get_param('adt_crm.plazos_simulacion') or PLAZOS_SIMULACION)
                         .replace(' ', '').split(',') if x.isdigit() and 0 < int(x) <= 120}) or [12, 18, 24, 36]
        params.update({
            'max_intentos': max(1, entero('adt_crm.max_intentos', 3)),
            'dias_extra_pausa': max(0, entero('adt_crm.dias_extra_pausa', 3)),
            'dias_aviso_proteccion': max(0, entero('adt_crm.dias_aviso_proteccion', 3)),
            'proteccion_pausada': bool(ICP.get_param('adt_crm.proteccion_pausada')),
            'comision_solo_previo': bool(ICP.get_param('adt_crm.comision_solo_prospecto_previo')),
            'plazos_simulacion': plazos,
            'dias_proteccion': entero('adt_crm.dias_proteccion', 15),
            'pausa_max_dias': entero('adt_crm.pausa_max_dias', 90),
            'horas_contacto': horas,
            'max_reasignaciones': entero('adt_crm.max_reasignaciones', 2),
            'hora_inicio': entero('adt_crm.hora_inicio', 8),
            'hora_fin': entero('adt_crm.hora_fin', 20),
            'reparto': not ICP.get_param('adt_crm.reparto_manual'),
        })
        return params

    # ================================================================== create / write
    @api.model_create_multi
    def create(self, vals_list):
        ahora = fields.Datetime.now()
        auto = self.env.context.get('adt_asignacion_auto')
        for vals in vals_list:
            if vals.get('user_id'):
                vals.setdefault('adt_fecha_asignacion', ahora)
                vals['adt_asignados_ids'] = [(4, vals['user_id'])]
                if auto:
                    vals['adt_asignacion_auto'] = True
        leads = super().create(vals_list)
        if not self.env.context.get('adt_sin_autoprogramar'):
            leads._adt_asegurar_proxima_accion()
        leads.filtered(lambda l: l.user_id and l.user_id != self.env.user)._adt_avisar_asignacion()
        return leads

    def write(self, vals):
        # Solo cuenta como asignación si de verdad cambia el vendedor (guardar la ficha con el
        # mismo vendedor no renueva la protección).
        asignacion = 'user_id' in vals and any(lead.user_id.id != (vals['user_id'] or False) for lead in self)
        previos = {lead.id: lead.user_id for lead in self} if asignacion else {}
        if asignacion:
            vals = dict(vals)
            vals['adt_fecha_asignacion'] = fields.Datetime.now()
            vals['adt_asignacion_auto'] = bool(self.env.context.get('adt_asignacion_auto'))
            # Los intentos del vendedor anterior no le cuentan al nuevo.
            vals.setdefault('adt_intentos_sin_respuesta', 0)
            if vals.get('user_id'):
                vals['adt_asignados_ids'] = [(4, vals['user_id'])]
        if vals.get('stage_id') and 'adt_pausa_hasta' not in vals:
            # Avanzar de etapa saca la oportunidad de la pausa.
            vals = dict(vals, adt_pausa_hasta=False)
        res = super().write(vals)
        if asignacion:
            cambiados = self.filtered(lambda l: l.user_id != previos.get(l.id))
            for lead in cambiados.sudo():
                # Las actividades pendientes pasan al nuevo dueño.
                anterior = previos.get(lead.id)
                if lead.user_id and not anterior:
                    # Sale de la bandeja: se cierra el «Asignar prospecto» del supervisor.
                    revisar = self.env.ref('adt_crm.actividad_revisar')
                    lead.activity_ids.filtered(lambda a: a.activity_type_id == revisar).action_feedback(
                        feedback=_('Asignado a %s') % lead.user_id.name)
                if lead.user_id and anterior:
                    lead.activity_ids.filtered(lambda a: a.user_id == anterior).with_context(
                        mail_activity_quick_update=True).write({'user_id': lead.user_id.id})
                lead._adt_anotar_cambio_vendedor(anterior)
            cambiados.filtered(lambda l: l.user_id and l.user_id != self.env.user)._adt_avisar_asignacion()
        if (asignacion or vals.get('stage_id')) and not self.env.context.get('adt_sin_autoprogramar'):
            self._adt_asegurar_proxima_accion()
        return res

    # ================================================================== cambio de vendedor
    def _adt_anotar_cambio_vendedor(self, anterior):
        """Todo cambio de vendedor, venga de donde venga (app, Flota 360, ficha de Odoo, reparto o
        baja del vendedor), queda en el historial: quién la tenía, quién la tiene, por qué, qué quedó
        pendiente y quién lo hizo (el autor del mensaje). El motivo llega en el contexto
        `adt_motivo_cambio`."""
        self.ensure_one()
        nuevo = self.user_id
        if anterior:
            super(CrmLeadSeguimiento, self).write({'adt_vendedor_anterior_id': anterior.id})
        antes = anterior or self.adt_vendedor_anterior_id
        if not nuevo:
            titulo = _('Quedó libre: ya no lo atiende %s.') % anterior.name
        elif nuevo == self.env.user:
            titulo = _('Lo tomó %s (antes lo atendía %s).') % (nuevo.name, antes.name) \
                if antes and antes != nuevo else _('Lo tomó %s.') % nuevo.name
        elif anterior:
            titulo = _('Pasó de %s a %s.') % (anterior.name, nuevo.name)
        else:
            titulo = _('Asignado a %s (antes lo atendía %s).') % (nuevo.name, antes.name) \
                if antes and antes != nuevo else _('Asignado a %s.') % nuevo.name
        lineas = [titulo]
        if self.env.context.get('adt_motivo_cambio'):
            lineas.append(self.env.context['adt_motivo_cambio'])
        if nuevo:
            expedientes = self._adt_traspasar_expedientes()
            if expedientes:
                lineas.append(_('Su expediente %s también pasó a %s.') % (
                    ', '.join('OD-%04d' % x.id for x in expedientes), nuevo.name))
        else:
            # Sus pendientes ya no aplican (el próximo vendedor recibe su propia acción), pero se anotan.
            pendientes = self.activity_ids.filtered(lambda a: a.user_id == anterior)
            if pendientes:
                lineas.append(_('Quedó pendiente: %s.') % ', '.join(
                    '%s (%s)' % (a.summary or a.activity_type_id.name, a.date_deadline.strftime('%d/%m'))
                    for a in pendientes.sorted('date_deadline')))
                pendientes.unlink()
        self.message_post(body=''.join('<p>%s</p>' % escape(linea) for linea in lineas),
                          message_type='notification', subtype_xmlid=SUBTIPO_CAMBIO_VENDEDOR)

    def _adt_traspasar_expedientes(self):
        """El expediente en curso sigue al prospecto: en la app cada vendedor solo ve los suyos. Solo
        los que eran de un vendedor que tuvo este prospecto."""
        self.ensure_one()
        expedientes = self.adt_expediente_ids.filtered(
            lambda x: x.state not in ('completo', 'rechazado') and x.asesora_id != self.user_id
            and x.asesora_id in self.adt_asignados_ids)
        if expedientes:
            expedientes.write({'asesora_id': self.user_id.id})
        return expedientes

    def _adt_libre(self):
        """Sin vendedor, o con uno que ya no trabaja (usuario archivado): otro puede tomarla."""
        self.ensure_one()
        return not self.user_id or not self.user_id.active

    @api.model
    def _adt_dominio_disponibles(self):
        inactivos = self.env['res.users'].sudo().with_context(active_test=False).search([('active', '=', False)])
        return [('type', '=', 'opportunity'), ('active', '=', True), ('stage_id.is_won', '=', False),
                '|', ('user_id', '=', False), ('user_id', 'in', inactivos.ids)]

    def adt_tomar(self):
        """El vendedor toma un prospecto libre. Si dos lo toman a la vez, gana el primero: al otro
        la base le rechaza la escritura, Odoo reintenta y encuentra que ya tiene vendedor."""
        self.ensure_one()
        if not self.active or self.stage_id.is_won:
            raise UserError(_('Este prospecto ya está cerrado.'))
        if self.user_id == self.env.user:
            return True
        if not self._adt_libre():
            raise UserError(_('Este prospecto ya lo atiende %s.') % self.user_id.name)
        return self.write({'user_id': self.env.uid})

    # ================================================================== próxima acción
    def _adt_sugerencia(self):
        """Próxima acción sugerida para la etapa: {'tipo': mail.activity.type, 'fecha', 'resumen'}."""
        self.ensure_one()
        hoy = fields.Date.context_today(self)
        etapa = self.stage_id
        tipo = etapa.adt_seguimiento_tipo_id
        if tipo:
            fecha, resumen = hoy + timedelta(days=etapa.adt_seguimiento_dias), etapa.adt_seguimiento_resumen or tipo.name
        else:  # etapa sin ritmo: se sugiere una llamada para mañana
            tipo, fecha, resumen = self.env.ref('adt_crm.actividad_llamar'), hoy + timedelta(days=1), _('Seguimiento')
        if self.adt_pausa_hasta and self.adt_pausa_hasta > fecha:
            fecha, resumen = self.adt_pausa_hasta, _('Retomar: pidió tiempo')
        return {'tipo': tipo, 'fecha': fecha, 'resumen': resumen}

    def _adt_agendar(self, tipo, fecha, resumen=None, nota=None, usuario=None):
        """Agenda una actividad para el dueño de la oportunidad, sin correo de aviso."""
        self.ensure_one()
        if isinstance(tipo, str):
            tipo = self.env.ref(tipo)
        elif isinstance(tipo, int):
            tipo = self.env['mail.activity.type'].browse(tipo).exists()
        if not tipo:
            raise UserError(_('Elige el tipo de actividad.'))
        return self.env['mail.activity'].sudo().with_context(mail_activity_quick_update=True).create({
            'res_model_id': self.env['ir.model']._get_id('crm.lead'),
            'res_id': self.id,
            'activity_type_id': tipo.id,
            'date_deadline': fecha or fields.Date.context_today(self),
            'summary': resumen or False,
            'note': nota or False,
            'user_id': (usuario or self.user_id or self.env.user).id,
            'automated': True,  # la agendó el sistema: no es un encargo de otra persona
        })

    def _adt_asegurar_proxima_accion(self):
        """Toda oportunidad abierta con dueño tiene una próxima acción (salvo en pausa)."""
        hoy = fields.Date.context_today(self)
        for lead in self.sudo():
            if (not lead.active or lead.type != 'opportunity' or lead.stage_id.is_won or not lead.user_id
                    or lead.activity_ids.filtered(lambda a: a.user_id == lead.user_id)
                    or (lead.adt_pausa_hasta and lead.adt_pausa_hasta >= hoy)
                    or not lead.stage_id.adt_seguimiento_tipo_id):
                continue
            sug = lead._adt_sugerencia()
            lead._adt_agendar(sug['tipo'], sug['fecha'], sug['resumen'])

    # ================================================================== resultado del contacto
    def adt_registrar_resultado(self, resultado, comentario=None, siguiente=None, pausa_hasta=None,
                                motivo_id=None, etapa=None, actividad_id=None):
        """Cierra el contacto con el prospecto y deja lo que sigue.

        - avanzo: `siguiente` = {'tipo_id', 'fecha', 'resumen'} (si falta, la sugerida para la
          etapa). `etapa` opcional para moverla (solo hacia adelante y hasta Evaluación). Si
          estaba en Nuevo pasa a Contactado.
        - pidio_tiempo: `pausa_hasta` (YYYY-MM-DD, máx. 90 días): queda en pausa y se agenda
          la llamada para ese día.
        - no_contesto: suma un intento; al tercero se marca perdida por «No contesta».
        - no_interesa: se marca perdida (`motivo_id` o «Ya no le interesa»).
        """
        self.ensure_one()
        etiquetas = dict(RESULTADOS)
        if resultado not in etiquetas:
            raise UserError(_('Resultado no válido.'))
        if not self.active or self.stage_id.is_won:
            raise UserError(_('La oportunidad ya está cerrada.'))
        params = self._adt_parametros()
        ahora = fields.Datetime.now()
        hoy = fields.Date.context_today(self)
        comentario = (comentario or '').strip()

        fecha_pausa = None
        if resultado == 'pidio_tiempo':
            fecha_pausa = fields.Date.to_date(pausa_hasta) if pausa_hasta else None
            if not fecha_pausa or fecha_pausa <= hoy:
                raise UserError(_('Indica hasta cuándo pidió tiempo.'))
            if fecha_pausa > hoy + timedelta(days=params['pausa_max_dias']):
                raise UserError(_('La pausa puede ser de hasta %d días.') % params['pausa_max_dias'])
        motivo = self.env['crm.lost.reason']
        if resultado == 'no_interesa':
            motivo = motivo.browse(int(motivo_id or 0)).exists() or self.env.ref('adt_crm.motivo_no_interesa')
        destino = None
        if resultado == 'avanzo':
            clave = etapa or ('contactado' if self.stage_id.adt_clave == 'nuevo' else None)
            if clave:
                if clave not in ETAPAS_MANUALES:
                    raise UserError(_('Esa etapa se actualiza sola desde el expediente o la cuenta.'))
                destino = self._adt_etapa(clave)
                if destino and self.stage_id and destino.sequence <= self.stage_id.sequence:
                    destino = None
                self._adt_validar_evaluacion(destino)

        # 1. Cerrar la actividad pendiente (o dejar el resultado en el historial).
        pendientes = self.activity_ids.sorted(lambda a: (a.date_deadline, a.id))
        actividad = pendientes.filtered(lambda a: a.id == int(actividad_id)) if actividad_id else \
            (pendientes.filtered(lambda a: a.user_id == self.env.user)[:1] or pendientes[:1])
        texto = etiquetas[resultado] + (': %s' % comentario if comentario else '')
        if actividad:
            actividad.action_feedback(feedback=texto)
        else:
            self.message_post(body=_('Resultado del contacto: %s') % texto,
                              message_type='notification', subtype_xmlid='mail.mt_note')

        lead = self.with_context(adt_sin_autoprogramar=True)
        vals = {'adt_ultimo_intento': ahora, 'adt_ultimo_resultado': resultado}

        # 2. Lo que sigue.
        if resultado == 'avanzo':
            vals.update(adt_ultimo_contacto=ahora, adt_intentos_sin_respuesta=0, adt_pausa_hasta=False)
            if destino:
                vals['stage_id'] = destino.id
            lead.write(vals)
            siguiente = siguiente or {}
            if siguiente.get('tipo_id'):
                tipo = self.env['mail.activity.type'].browse(int(siguiente['tipo_id'])).exists()
                fecha = fields.Date.to_date(siguiente.get('fecha')) or hoy
                if fecha < hoy:
                    raise UserError(_('La próxima acción no puede ser en una fecha pasada.'))
                self._adt_agendar(tipo, fecha, (siguiente.get('resumen') or '').strip() or False)
            else:
                sug = self._adt_sugerencia()
                self._adt_agendar(sug['tipo'], sug['fecha'], sug['resumen'])
        elif resultado == 'pidio_tiempo':
            vals.update(adt_ultimo_contacto=ahora, adt_intentos_sin_respuesta=0, adt_pausa_hasta=fecha_pausa)
            lead.write(vals)
            self._adt_agendar('adt_crm.actividad_llamar', fecha_pausa, _('Retomar: pidió tiempo'), nota=comentario)
        elif resultado == 'no_contesto':
            intentos = self.adt_intentos_sin_respuesta + 1
            vals['adt_intentos_sin_respuesta'] = intentos
            lead.write(vals)
            maximo = self._adt_parametros()['max_intentos']
            if intentos >= maximo:
                self.adt_marcar_perdida('adt_crm.motivo_no_contesta',
                                        nota=_('%d intentos sin respuesta.') % intentos)
            else:
                self._adt_agendar('adt_crm.actividad_llamar', hoy + timedelta(days=1),
                                  _('Reintento %d de %d') % (intentos + 1, maximo))
        else:  # no_interesa
            lead.write(vals)
            self.action_set_lost(lost_reason=motivo.id)
            self.message_post(body=_('Perdida: %s.%s') % (motivo.name, ' %s' % comentario if comentario else ''),
                              message_type='notification', subtype_xmlid='mail.mt_note')
        return True

    # ================================================================== dominios de alertas
    @api.model
    def _adt_dominio_sin_contactar(self):
        """Nuevas, con más de N días y sin ningún intento de contacto registrado."""
        limite = fields.Datetime.now() - timedelta(days=self._adt_parametros()['dias_sin_contacto'])
        return [('type', '=', 'opportunity'), ('active', '=', True), ('stage_id.is_won', '=', False),
                ('stage_id.adt_clave', '=', 'nuevo'), ('create_date', '<=', limite),
                ('adt_ultimo_intento', '=', False)]

    @api.model
    def _adt_dominio_estancadas(self):
        """Sin cambiar de etapa en N días y sin próxima acción (o con la próxima ya vencida);
        las que están en pausa no cuentan."""
        hoy = fields.Date.context_today(self)
        ahora = fields.Datetime.now()
        etapas = self.env['crm.stage'].search([('is_won', '=', False), ('adt_clave', '!=', 'nuevo')])
        # Cada etapa tiene su propio tiempo máximo.
        fuera_de_ritmo = expression.OR([
            [('stage_id', '=', etapa.id),
             ('date_last_stage_update', '<=', ahora - timedelta(days=etapa._adt_tiempo_maximo()))]
            for etapa in etapas]) if etapas else [(0, '=', 1)]
        return expression.AND([[
            ('type', '=', 'opportunity'), ('active', '=', True), ('stage_id.is_won', '=', False),
            '|', ('activity_ids', '=', False), ('activity_date_deadline', '<', hoy),
            '|', ('adt_pausa_hasta', '=', False), ('adt_pausa_hasta', '<', hoy)], fuera_de_ritmo])

    # ================================================================== reparto
    def _adt_equipo_entrante(self):
        equipo_id = int(self.env['ir.config_parameter'].sudo().get_param('adt_crm.equipo_entrante_id') or 0)
        return self.env['crm.team'].sudo().browse(equipo_id).exists()

    @api.model
    def _adt_vendedores_reparto(self):
        """Miembros activos del equipo entrante con acceso al CRM, en orden de turno."""
        equipo = self._adt_equipo_entrante()
        if not equipo:
            return self.env['res.users']
        vendedores = equipo.member_ids.filtered(
            lambda u: u.active and not u.share and u.has_group('sales_team.group_sale_salesman'))
        return vendedores.sorted(lambda u: (u.adt_crm_ultima_asignacion or datetime.min, u.id))

    def _adt_repartir(self, sin_limite=False):
        """Asigna cada oportunidad al siguiente vendedor que aún no la tuvo; si no queda
        ninguno (o se agotaron las reasignaciones) va a la bandeja del supervisor.
        `sin_limite`: reparto pedido por el supervisor, no cuenta las reasignaciones."""
        params = self._adt_parametros()
        for lead in self.sudo():
            vendedores = self._adt_vendedores_reparto() - lead.adt_asignados_ids - lead.user_id
            motivo = self.env.context.get('adt_motivo_cambio')
            if not vendedores or (not sin_limite and len(lead.adt_asignados_ids) > params['max_reasignaciones']):
                lead._adt_a_bandeja(motivo or (_('Nadie lo contactó a tiempo.') if lead.adt_asignados_ids
                                               else _('No hay vendedores en el equipo de reparto.')))
                continue
            elegido = vendedores[0]
            anterior = lead.user_id
            if not motivo:
                motivo = _('%s no lo contactó a tiempo.') % anterior.name if anterior and not sin_limite \
                    else _('Reparto por turno.')
            lead.with_context(adt_asignacion_auto=True, adt_motivo_cambio=motivo).write({'user_id': elegido.id})
            # El turno se guarda con precisión de segundos: si entran varios a la vez se
            # avanza un segundo sobre el último para que el orden no empate.
            ultimas = [u.adt_crm_ultima_asignacion for u in self._adt_vendedores_reparto() if u.adt_crm_ultima_asignacion]
            turno = max([fields.Datetime.now()] + [u + timedelta(seconds=1) for u in ultimas])
            elegido.sudo().write({'adt_crm_ultima_asignacion': turno})

    def _adt_a_bandeja(self, motivo):
        """Sin dueño, en el equipo entrante, con una actividad para el supervisor."""
        equipo = self._adt_equipo_entrante()
        for lead in self.sudo():
            anterior = lead.user_id
            vals = {'user_id': False}
            if equipo:
                vals['team_id'] = equipo.id
            lead.with_context(adt_sin_autoprogramar=True, adt_motivo_cambio=motivo).write(vals)
            if not anterior:  # no cambió de vendedor: solo se anota por qué sigue en la bandeja
                lead.message_post(body=escape(_('En la bandeja del supervisor. %s') % motivo),
                                  message_type='notification', subtype_xmlid='mail.mt_note')
            supervisor = (equipo or lead.team_id).user_id
            if supervisor:
                lead._adt_programar('adt_crm.actividad_revisar', supervisor, _('Asignar prospecto'), motivo)

    def _adt_vence_contacto(self, desde, params):
        """Fecha (UTC) en que vence el plazo para contactar, contando solo horas hábiles."""
        inicio, fin = params['hora_inicio'], params['hora_fin']
        restante = timedelta(hours=params['horas_contacto'])
        actual = _lima(desde)
        for _i in range(30):
            apertura = actual.replace(hour=inicio, minute=0, second=0, microsecond=0)
            cierre = actual.replace(hour=fin, minute=0, second=0, microsecond=0)
            if actual < apertura:
                actual = apertura
            if actual >= cierre:
                actual = (apertura + timedelta(days=1))
                continue
            disponible = cierre - actual
            if restante <= disponible:
                return _utc(actual + restante)
            restante -= disponible
            actual = apertura + timedelta(days=1)
        return _utc(actual)

    @api.model
    def adt_registrar_entrante(self, datos, canal, ref=None, ip=None):
        lead, creada = super().adt_registrar_entrante(datos, canal, ref=ref, ip=ip)
        if creada and not lead.user_id and self._adt_parametros()['reparto']:
            lead._adt_repartir()
        return lead, creada

    @api.model
    def _adt_cron_reparto(self, ahora=None):
        """Cada 30 minutos: reparte los entrantes sin dueño y reasigna los que nadie
        contactó a tiempo (solo en horario de atención)."""
        params = self._adt_parametros()
        ahora = ahora or fields.Datetime.now()
        hora = _lima(ahora).hour
        if not (params['hora_inicio'] <= hora < params['hora_fin']):
            return
        Lead = self.sudo()
        abiertas = [('type', '=', 'opportunity'), ('active', '=', True), ('stage_id.is_won', '=', False),
                    ('stage_id.adt_clave', '=', 'nuevo')]
        if params['reparto'] and self._adt_vendedores_reparto():
            Lead.search(abiertas + [('user_id', '=', False), ('adt_asignados_ids', '=', False),
                                    ('adt_canal', 'in', CANALES_REPARTO)])._adt_repartir()
        limite = ahora - timedelta(hours=params['horas_contacto'])
        candidatas = Lead.search(abiertas + [('adt_asignacion_auto', '=', True), ('user_id', '!=', False),
                                             ('adt_ultimo_intento', '=', False),
                                             ('adt_fecha_asignacion', '<=', limite)])
        vencidas = candidatas.filtered(lambda l: self._adt_vence_contacto(l.adt_fecha_asignacion, params) <= ahora)
        for lead in vencidas:
            anterior = lead.user_id
            lead._adt_repartir()
            if lead.user_id != anterior:
                lead._adt_push(anterior, _('Prospecto reasignado'),
                               _('%s pasó a otro vendedor: no se contactó a tiempo.') % (
                                   lead.contact_name or lead.name), tipo='crm_agenda')

    # ================================================================== protección
    @api.model
    def _adt_cron_proteccion(self):
        """Diario: devuelve a la bandeja los prospectos sin contacto en N días."""
        params = self._adt_parametros()
        ahora = fields.Datetime.now()
        hoy = fields.Date.context_today(self)
        limite = ahora - timedelta(days=params['dias_proteccion'])
        dominio = [
            ('type', '=', 'opportunity'), ('active', '=', True), ('stage_id.is_won', '=', False),
            ('user_id', '!=', False), ('stage_id.adt_clave', 'in', ETAPAS_PROTEGIDAS),
            '|', ('adt_ultimo_contacto', '<', limite),
            '&', ('adt_ultimo_contacto', '=', False),
            '|', ('adt_fecha_asignacion', '<', limite),
            '&', ('adt_fecha_asignacion', '=', False), ('create_date', '<', limite),
            '|', ('adt_pausa_hasta', '=', False),
            ('adt_pausa_hasta', '<', hoy - timedelta(days=params['dias_extra_pausa'])),
        ]
        if params['proteccion_pausada']:
            # Transición: nadie pierde prospectos, pero se avisa igual para crear el hábito.
            self._adt_avisar_por_vencer(ahora)
            return
        for lead in self.sudo().search(dominio).filtered(lambda l: l.adt_proteccion_hasta < ahora):
            anterior = lead.user_id
            lead._adt_a_bandeja(_('Pasaron %d días sin contacto.') % params['dias_proteccion'])
            lead._adt_push(anterior, _('Prospecto liberado'),
                           _('%s volvió a la bandeja: %d días sin contacto.') % (
                               lead.contact_name or lead.name, params['dias_proteccion']), tipo='crm_agenda')
        self._adt_avisar_por_vencer(ahora)

    def _adt_avisar_por_vencer(self, ahora):
        """Aviso con N días de anticipación (Ajustes: dias_aviso_proteccion; el cron corre una vez al
        día, así que cada prospecto avisa una sola vez): «registra un contacto o vuelve a la bandeja»."""
        dias_aviso = self._adt_parametros()['dias_aviso_proteccion']
        if not dias_aviso:
            return
        desde = ahora + timedelta(days=dias_aviso - 1)
        hasta = ahora + timedelta(days=dias_aviso)
        leads = self.sudo().search([
            ('type', '=', 'opportunity'), ('active', '=', True), ('user_id', '!=', False),
            ('stage_id.is_won', '=', False), ('stage_id.adt_clave', 'in', ETAPAS_PROTEGIDAS),
        ]).filtered(lambda l: l.adt_proteccion_hasta and desde < l.adt_proteccion_hasta <= hasta)
        for usuario in leads.user_id:
            suyos = leads.filtered(lambda l: l.user_id == usuario)
            if len(suyos) == 1:
                suyos._adt_push(usuario, _('Registra un contacto con %s') % (suyos.contact_name or suyos.name),
                                _('En %d días vuelve a la bandeja si no registras qué pasó.') % dias_aviso,
                                tipo='crm_por_vencer')
            else:
                self.browse()._adt_push(usuario, _('%d prospectos por vencer') % len(suyos),
                                        _('En %d días vuelven a la bandeja si no registras un contacto.')
                                        % dias_aviso, tipo='crm_agenda')

    # ================================================================== comisión
    def _adt_al_ganar(self):
        super()._adt_al_ganar()
        solo_previo = self._adt_parametros()['comision_solo_previo']
        for lead in self.sudo().filtered(lambda l: l.stage_id.is_won and not l.adt_comision_estado):
            expediente = lead.adt_expediente_ids.sorted('id')[:1]
            if lead.adt_creada_por_expediente:
                # Venta directa: el cliente llegó listo para financiar y nadie lo tenía (si otro vendedor
                # lo tenía abierto, el expediente se enlaza a esa oportunidad y no se crea esta).
                comisionable = bool(lead.user_id) and not solo_previo
            else:
                comisionable = bool(lead.user_id) and (not expediente or lead.create_date <= expediente.create_date)
            lead.write({
                'adt_comision_user_id': lead.user_id.id,
                'adt_comisionable': comisionable,
                'adt_comision_estado': 'pendiente' if comisionable else 'no_aplica',
            })

    def action_adt_validar_comision(self):
        leads = self.filtered(lambda l: l.stage_id.is_won and l.adt_comisionable)
        leads.write({'adt_comision_estado': 'validada'})
        for lead in leads:
            lead._adt_push(lead.adt_comision_user_id, _('Comisión validada'),
                           _('Tu venta a %s fue validada.') % (lead.contact_name or lead.name), tipo='crm_comision')
        return True

    def action_adt_observar_comision(self):
        leads = self.filtered(lambda l: l.stage_id.is_won)
        leads.write({'adt_comision_estado': 'observada'})
        for lead in leads:
            lead._adt_push(lead.adt_comision_user_id, _('Comisión observada'),
                           _('El supervisor observó tu venta a %s. Revisa la nota en Mis ventas.')
                           % (lead.contact_name or lead.name), tipo='crm_comision')
        return True

    @api.onchange('adt_comisionable')
    def _onchange_adt_comisionable(self):
        if self.stage_id.is_won:
            self.adt_comision_estado = 'pendiente' if self.adt_comisionable else 'no_aplica'

    # ================================================================== notificaciones push
    def _adt_avisar_asignacion(self):
        for lead in self:
            titulo = _('Nuevo prospecto de tu link') if lead.adt_canal == 'link' else _('Nuevo prospecto asignado')
            lead._adt_push(lead.user_id, titulo,
                           '%s%s' % (lead.contact_name or lead.partner_id.name or lead.name,
                                     ' · %s' % lead.adt_vehiculo_id.name if lead.adt_vehiculo_id else ''))

    @api.model
    def _adt_deep_link(self, tipo, lead_id=None):
        if tipo == 'crm_comision':
            return 'adt://ventas/mis-ventas'
        if lead_id and tipo in TIPOS_PUSH_FICHA:
            return 'adt://ventas/prospecto/%d' % lead_id
        return 'adt://ventas/prospectos'

    def _adt_push(self, usuarios, titulo, cuerpo, tipo='crm_lead'):
        """Notificación a la app de ventas por el mismo servicio que usan los expedientes
        (parámetro notification.service.url). Se envía al confirmar la transacción y nunca
        interrumpe la operación."""
        if self.env.context.get('adt_sin_push') or not usuarios:
            return
        Device = self.env.get('adt.fcm.device')
        if Device is None:
            return
        tokens = []
        for usuario in usuarios:
            try:
                tokens += Device.sudo().get_active_tokens_for_user(usuario.id) or []
            except Exception:  # noqa: BLE001 - el aviso es accesorio
                _logger.exception('ADT CRM: no se pudieron leer los dispositivos de %s', usuario.id)
        if not tokens:
            return
        url = self.env['ir.config_parameter'].sudo().get_param('notification.service.url', 'http://localhost:8030/send')
        lead_id = self[:1].id
        data = {
            'type': tipo, 'lead_id': str(lead_id or ''), 'title': titulo, 'message': cuerpo,
            # El host de la app (composeApp) abre la app de ventas con estos enlaces.
            'deep_link': self._adt_deep_link(tipo, lead_id),
            # Canal de Android que crea la app (CrmAvisos.CANAL_ID); el relay lo usa con la app cerrada.
            'android_channel_id': 'adt_ventas_prospectos',
        }

        def enviar():
            for token in tokens:
                try:
                    requests.post(url, json={'token': token, 'title': titulo, 'body': cuerpo, 'data': data}, timeout=5)
                except requests.RequestException as e:
                    _logger.warning('ADT CRM: no se pudo enviar la notificación: %s', e)

        self.env.cr.postcommit.add(enviar)

    @api.model
    def _adt_cron_agenda(self, momento='manana'):
        """Cada mañana: a cada vendedor, cuántas acciones tiene vencidas y para hoy. Por la tarde
        (momento='tarde') solo a quien aún tiene pendientes de hoy o vencidas."""
        hoy = fields.Date.context_today(self)
        Activity = self.env['mail.activity'].sudo()
        grupos = Activity.read_group([('res_model', '=', 'crm.lead'), ('date_deadline', '<=', hoy)],
                                     ['user_id'], ['user_id'], lazy=False)
        for g in grupos:
            if not g['user_id']:
                continue
            usuario = self.env['res.users'].browse(g['user_id'][0])
            vencidas = Activity.search_count([('res_model', '=', 'crm.lead'), ('user_id', '=', usuario.id),
                                              ('date_deadline', '<', hoy)])
            para_hoy = g['__count'] - vencidas
            partes = []
            if vencidas:
                partes.append(_('%d vencida(s)') % vencidas)
            if para_hoy:
                partes.append(_('%d para hoy') % para_hoy)
            titulo = _('Te quedan pendientes de hoy') if momento == 'tarde' else _('Tu agenda de hoy')
            self.browse()._adt_push(usuario, titulo, ' · '.join(partes), tipo='crm_agenda')

    # ================================================================== API
    def adt_api_dict(self, detalle=False):
        datos = super().adt_api_dict(detalle=detalle)
        hoy = fields.Date.context_today(self)
        # La más próxima del vendedor; si no tiene, la más próxima de cualquiera (como la agenda).
        pendientes = self.activity_ids.sorted(lambda a: (a.date_deadline, a.id))
        actividad = pendientes.filtered(lambda a: a.user_id == self.user_id)[:1] or pendientes[:1]
        datos.update({
            'actividad_id': actividad.id or None,
            'proxima_actividad': {
                'id': actividad.id,
                'tipo_id': actividad.activity_type_id.id,
                'tipo': actividad.activity_type_id.name,
                'fecha': fields.Date.to_string(actividad.date_deadline),
                'resumen': actividad.summary or actividad.activity_type_id.name,
                'vencida': actividad.date_deadline < hoy,
            } if actividad else None,
            'pausa_hasta': fields.Date.to_string(self.adt_pausa_hasta)
            if self.adt_pausa_hasta and self.adt_pausa_hasta >= hoy else None,
            'intentos_sin_respuesta': self.adt_intentos_sin_respuesta,
            'ultimo_contacto': fields.Datetime.to_string(self.adt_ultimo_contacto) if self.adt_ultimo_contacto else None,
            'ultimo_resultado': self.adt_ultimo_resultado or None,
        })
        if detalle:
            abierta = self.active and not self.stage_id.is_won
            sug = self._adt_sugerencia() if abierta else None
            datos.update({
                'sugerencia': {'tipo_id': sug['tipo'].id, 'tipo': sug['tipo'].name,
                               'fecha': fields.Date.to_string(sug['fecha']), 'resumen': sug['resumen']}
                if sug else None,
                'proteccion_hasta': fields.Datetime.to_string(self.adt_proteccion_hasta)
                if abierta and self.adt_proteccion_hasta and self.stage_id.adt_clave in ETAPAS_PROTEGIDAS else None,
                'comision': {
                    'comisionable': self.adt_comisionable,
                    'estado': self.adt_comision_estado,
                    'nota': self.adt_comision_nota or None,
                } if self.stage_id.is_won else None,
            })
        return datos
