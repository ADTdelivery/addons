# -*- coding: utf-8 -*-
"""Transferencia vehicular (acción JS: adt_flota_360_transferencias).

Seguimiento de los clientes que ya terminaron de pagar su crédito (o están por terminar) hasta
que la moto queda a su nombre. Ciclo de vida de cada gestión:

    Por iniciar → Documentos → Levantamiento de garantía → Firma en notaría
    → Inscripción SUNARP → Entrega al cliente → Completado          (o Anulado)

* Candidatos: cuentas pagadas, o que terminan en los próximos N días, sin gestión registrada.
* Cada gestión tiene responsable, fecha límite, prioridad, checklist de documentos (con archivo),
  datos de levantamiento, notaría, SUNARP, GPS, gastos y entrega, y una bitácora de todo lo hecho.
* Para entrar a una etapa deben estar recibidos los documentos obligatorios de esa etapa, y desde
  el levantamiento en adelante el crédito debe estar pagado.
* Ficha PDF por cliente (una o muchas) y relación de tareas por responsable para entregar el trabajo.
"""
import base64
import mimetypes
from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.osv import expression

ETAPAS = [
    ('pendiente', 'Por iniciar'),
    ('documentos', 'Documentos'),
    ('levantamiento', 'Levantamiento de garantía'),
    ('notaria', 'Firma en notaría'),
    ('sunarp', 'Inscripción SUNARP'),
    ('entrega', 'Entrega al cliente'),
    ('completado', 'Completado'),
    ('anulado', 'Anulado'),
]
ORDEN = [e[0] for e in ETAPAS if e[0] != 'anulado']
EN_GESTION = ('pendiente', 'documentos', 'levantamiento', 'notaria', 'sunarp', 'entrega')
REQUIEREN_PAGO = ('levantamiento', 'notaria', 'sunarp', 'entrega', 'completado')
ESTADOS_DOC = [
    ('pendiente', 'Pendiente'),
    ('recibido', 'Recibido'),
    ('observado', 'Observado'),
    ('no_aplica', 'No aplica'),
]
DOC_LISTO = ('recibido', 'no_aplica')
TIPOS_EVENTO = [
    ('etapa', 'Cambio de etapa'),
    ('asignacion', 'Asignación'),
    ('documento', 'Documento'),
    ('datos', 'Datos del trámite'),
    ('nota', 'Nota'),
    ('llamada', 'Llamada al cliente'),
    ('whatsapp', 'WhatsApp'),
    ('visita', 'Visita / cita'),
    ('sistema', 'Sistema'),
]
PRIORIDADES = [('0', 'Normal'), ('1', 'Alta'), ('2', 'Urgente')]

PARAM = 'adt_flota_360.transferencia_'
PARAMETROS = {
    # clave: (valor por defecto, etiqueta)
    'dias_anticipacion': (60, 'Días antes de la última cuota para mostrarlo como candidato'),
    'dias_limite': (30, 'Días de plazo para completar una gestión (fecha límite por defecto)'),
    'dias_alerta_etapa': (15, 'Días en una misma etapa para marcarla como detenida'),
    'dias_historico': (730, 'Antigüedad máxima (días) de un crédito pagado para listarlo como candidato; 0 = todos'),
    'atraso_max': (30, 'Atraso máximo (días) de un crédito por terminar para considerarlo candidato'),
}
# Campos del trámite que el JS puede editar (y su tipo, para normalizar).
CAMPOS_EDITABLES = {
    'prioridad': 'sel', 'fecha_limite': 'date', 'notas': 'text',
    'carta_no_adeudo_fecha': 'date',
    'lev_entidad': 'char', 'lev_fecha_solicitud': 'date', 'lev_fecha_emision': 'date', 'lev_numero': 'char',
    'notaria': 'char', 'notaria_direccion': 'char', 'notaria_telefono': 'char', 'notaria_kardex': 'char',
    'notaria_fecha_cita': 'date', 'notaria_fecha_firma': 'date',
    'sunarp_oficina': 'char', 'sunarp_titulo': 'char', 'sunarp_fecha_presentacion': 'date',
    'sunarp_observado': 'bool', 'sunarp_observacion': 'text', 'sunarp_fecha_inscripcion': 'date',
    'sunarp_partida': 'char', 'tive_numero': 'char',
    'gps_retirado': 'bool', 'gps_fecha_retiro': 'date', 'gps_nota': 'char',
    'gastos_a_cargo': 'sel', 'costo_notaria': 'float', 'costo_sunarp': 'float', 'costo_otros': 'float',
    'gastos_pagados': 'bool', 'gastos_fecha_pago': 'date', 'gastos_operacion': 'char',
    'entrega_fecha': 'date', 'entrega_recibido_por': 'char', 'entrega_documento': 'char',
}
GRUPOS_GESTION = ('fleet.fleet_group_user', 'adt_comercial.group_access_adt_comercial_gerencia', 'base.group_system')
POR_PAGINA = 80


class AdtTransferenciaTipoDocumento(models.Model):
    _name = 'adt.flota360.transferencia.tipo'
    _description = 'Transferencia vehicular: documento requerido'
    _order = 'sequence, id'

    name = fields.Char(string='Documento', required=True)
    codigo = fields.Char(string='Código')
    sequence = fields.Integer(default=10)
    etapa_requerida = fields.Selection([e for e in ETAPAS if e[0] not in ('pendiente', 'anulado')],
                                       string='Se exige para entrar a', default='notaria', required=True)
    obligatorio = fields.Boolean(default=True)
    descripcion = fields.Char(string='Indicaciones')
    active = fields.Boolean(default=True)


class AdtTransferencia(models.Model):
    _name = 'adt.flota360.transferencia'
    _description = 'Transferencia vehicular al cliente'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'prioridad desc, fecha_limite asc, id desc'

    name = fields.Char(string='Código', default='Nuevo', readonly=True, copy=False, index=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    cuenta_id = fields.Many2one('adt.comercial.cuentas', string='Crédito', required=True, ondelete='cascade', index=True)
    partner_id = fields.Many2one(related='cuenta_id.partner_id', string='Cliente', store=True, index=True)
    vehiculo_id = fields.Many2one(related='cuenta_id.vehiculo_id', string='Moto', store=True)
    financiera_id = fields.Many2one(related='cuenta_id.tipo_financiera_id', string='Financiera', store=True)
    placa = fields.Char(related='vehiculo_id.license_plate', string='Placa')

    estado = fields.Selection(ETAPAS, default='pendiente', required=True, tracking=True, index=True)
    estado_anterior = fields.Char(copy=False)
    prioridad = fields.Selection(PRIORIDADES, default='0', required=True, tracking=True)
    user_id = fields.Many2one('res.users', string='Responsable', tracking=True, index=True)
    fecha_asignacion = fields.Date(string='Asignado el')
    fecha_inicio = fields.Date(string='Inicio de la gestión', default=fields.Date.context_today)
    fecha_limite = fields.Date(string='Fecha límite', tracking=True)
    fecha_etapa = fields.Datetime(string='En la etapa desde', default=fields.Datetime.now)
    fecha_completado = fields.Date(string='Completado el', tracking=True)
    motivo_anulacion = fields.Text(string='Motivo de anulación')
    notas = fields.Text(string='Notas')

    carta_no_adeudo_fecha = fields.Date(string='Carta de no adeudo emitida el')
    # Levantamiento de la garantía mobiliaria a favor de la financiera
    lev_entidad = fields.Char(string='Entidad que levanta la garantía')
    lev_fecha_solicitud = fields.Date(string='Levantamiento solicitado el')
    lev_fecha_emision = fields.Date(string='Levantamiento emitido el')
    lev_numero = fields.Char(string='N.º constancia / asiento')
    # Notaría
    notaria = fields.Char(string='Notaría', tracking=True)
    notaria_direccion = fields.Char(string='Dirección de la notaría')
    notaria_telefono = fields.Char(string='Teléfono de la notaría')
    notaria_kardex = fields.Char(string='Kardex / N.º de acta')
    notaria_fecha_cita = fields.Date(string='Cita en notaría')
    notaria_fecha_firma = fields.Date(string='Firma en notaría', tracking=True)
    # SUNARP
    sunarp_oficina = fields.Char(string='Oficina registral')
    sunarp_titulo = fields.Char(string='N.º de título')
    sunarp_fecha_presentacion = fields.Date(string='Presentado a SUNARP el')
    sunarp_observado = fields.Boolean(string='Título observado', tracking=True)
    sunarp_observacion = fields.Text(string='Observación de SUNARP')
    sunarp_fecha_inscripcion = fields.Date(string='Inscrito el', tracking=True)
    sunarp_partida = fields.Char(string='Partida registral')
    tive_numero = fields.Char(string='N.º de la nueva tarjeta (TIVE)')
    # GPS (el contrato exige devolverlo antes del traspaso)
    gps_retirado = fields.Boolean(string='GPS retirado', tracking=True)
    gps_fecha_retiro = fields.Date(string='GPS retirado el')
    gps_nota = fields.Char(string='Nota del GPS')
    # Gastos notariales y registrales
    gastos_a_cargo = fields.Selection([('cliente', 'Cliente'), ('empresa', 'Empresa')], default='cliente', required=True)
    costo_notaria = fields.Monetary(string='Costo notaría')
    costo_sunarp = fields.Monetary(string='Costo SUNARP')
    costo_otros = fields.Monetary(string='Otros gastos')
    costo_total = fields.Monetary(string='Total de gastos', compute='_compute_costo_total', store=True)
    gastos_pagados = fields.Boolean(string='Gastos pagados', tracking=True)
    gastos_fecha_pago = fields.Date(string='Gastos pagados el')
    gastos_operacion = fields.Char(string='N.º de operación')
    # Entrega final
    entrega_fecha = fields.Date(string='Entregado al cliente el', tracking=True)
    entrega_recibido_por = fields.Char(string='Recibido por')
    entrega_documento = fields.Char(string='Documento de quien recibe')

    documento_ids = fields.One2many('adt.flota360.transferencia.documento', 'transferencia_id', string='Documentos')
    evento_ids = fields.One2many('adt.flota360.transferencia.evento', 'transferencia_id', string='Bitácora')
    docs_total = fields.Integer(compute='_compute_docs')
    docs_listos = fields.Integer(compute='_compute_docs')

    _sql_constraints = [
        ('cuenta_unica', 'unique(cuenta_id)', 'Ese crédito ya tiene una gestión de transferencia.'),
    ]

    @api.depends('costo_notaria', 'costo_sunarp', 'costo_otros')
    def _compute_costo_total(self):
        for r in self:
            r.costo_total = r.costo_notaria + r.costo_sunarp + r.costo_otros

    @api.depends('documento_ids.estado', 'documento_ids.obligatorio')
    def _compute_docs(self):
        for r in self:
            obligatorios = r.documento_ids.filtered('obligatorio')
            r.docs_total = len(obligatorios)
            r.docs_listos = len(obligatorios.filtered(lambda d: d.estado in DOC_LISTO))

    def name_get(self):
        return [(r.id, '%s · %s' % (r.name, r.partner_id.name or '')) for r in self]

    # ------------------------------------------------------------------ reglas
    @staticmethod
    def credito_terminado(cuenta):
        """Terminó de pagar: cuenta pagada, o en curso sin cuotas ni mora por pagar."""
        cuenta = cuenta.sudo()
        if cuenta.state == 'pagado':
            return True
        cuotas = cuenta.cuota_ids.filtered(lambda q: q.type == 'cuota' and q.state != 'anulada')
        return (cuenta.state == 'en_curso' and bool(cuotas)
                and not cuotas.filtered(lambda q: q.state in ('pendiente', 'a_cuenta', 'retrasado'))
                and not cuenta.mora_pendiente)

    @api.constrains('estado', 'cuenta_id')
    def _check_credito_pagado(self):
        for r in self:
            if r.estado in REQUIEREN_PAGO and not self.credito_terminado(r.cuenta_id):
                raise ValidationError(_(
                    'El crédito %s aún no termina de pagar: hasta pagar su última cuota (y la mora) '
                    'solo se puede avanzar hasta «Documentos».') % (r.cuenta_id.reference_no or r.cuenta_id.display_name))

    def faltantes_para(self, estado):
        """Lo que impide entrar a la etapa `estado` (lista de textos)."""
        self.ensure_one()
        if estado not in ORDEN:
            return []
        faltan = []
        if estado in REQUIEREN_PAGO and not self.credito_terminado(self.cuenta_id):
            faltan.append(_('El crédito aún tiene cuotas o mora por pagar'))
        hasta = ORDEN.index(estado)
        for d in self.documento_ids:
            if d.obligatorio and d.estado not in DOC_LISTO and d.etapa_requerida in ORDEN \
                    and ORDEN.index(d.etapa_requerida) <= hasta:
                faltan.append(_('Documento: %s%s') % (d.name, _(' (observado)') if d.estado == 'observado' else ''))
        if hasta >= ORDEN.index('sunarp') and self.sunarp_observado and estado != 'sunarp':
            faltan.append(_('El título está observado en SUNARP'))
        return faltan

    # ------------------------------------------------------------------ ciclo de vida
    @api.model_create_multi
    def create(self, vals_list):
        seq = self.env['ir.sequence']
        for vals in vals_list:
            if vals.get('name', 'Nuevo') == 'Nuevo':
                vals['name'] = seq.next_by_code('adt.flota360.transferencia') or 'TRF'
            if vals.get('user_id') and not vals.get('fecha_asignacion'):
                vals['fecha_asignacion'] = fields.Date.context_today(self)
            if not vals.get('fecha_limite'):
                dias = self._param('dias_limite')
                vals['fecha_limite'] = fields.Date.context_today(self) + timedelta(days=dias)
        registros = super().create(vals_list)
        tipos = self.env['adt.flota360.transferencia.tipo'].search([])
        for r in registros:
            r.documento_ids = [(0, 0, {
                'tipo_id': t.id, 'name': t.name, 'sequence': t.sequence, 'obligatorio': t.obligatorio,
                'etapa_requerida': t.etapa_requerida, 'descripcion': t.descripcion,
            }) for t in tipos]
            if not r.lev_entidad and r.financiera_id:
                r.lev_entidad = r.financiera_id.name
            r._log('sistema', _('Gestión iniciada%s') % (
                (_(' · responsable: %s') % r.user_id.name) if r.user_id else ''))
        return registros

    def _log(self, tipo, texto, resultado=False):
        Evento = self.env['adt.flota360.transferencia.evento']
        for r in self:
            Evento.create({'transferencia_id': r.id, 'tipo': tipo, 'texto': texto,
                           'resultado': resultado or False, 'etapa': r.estado})

    def mover(self, estado, nota=None):
        """Lleva la gestión a la etapa `estado` (hacia adelante valida; hacia atrás siempre se puede)."""
        etiquetas = dict(ETAPAS)
        hoy = fields.Date.context_today(self)
        for r in self:
            if estado == r.estado:
                continue
            if estado == 'anulado':
                raise UserError(_('Para anular usa «Anular» e indica el motivo.'))
            if r.estado == 'anulado':
                raise UserError(_('La gestión está anulada: primero reábrela.'))
            if estado not in ORDEN:
                raise UserError(_('Etapa inválida.'))
            adelante = ORDEN.index(estado) > ORDEN.index(r.estado)
            if adelante:
                faltan = r.faltantes_para(estado)
                if faltan:
                    raise UserError(_('No se puede pasar a «%s»:\n• %s') % (etiquetas[estado], '\n• '.join(faltan)))
            vals = {'estado': estado, 'fecha_etapa': fields.Datetime.now(), 'estado_anterior': r.estado}
            # Las fechas de cada hito se completan solas al avanzar (se pueden corregir luego).
            if adelante:
                auto = {
                    'levantamiento': ('lev_fecha_solicitud', 'carta_no_adeudo_fecha'),
                    'notaria': ('lev_fecha_emision',),
                    'sunarp': ('notaria_fecha_firma', 'sunarp_fecha_presentacion'),
                    'entrega': ('sunarp_fecha_inscripcion',),
                    'completado': ('entrega_fecha', 'fecha_completado'),
                }
                for i in range(ORDEN.index(r.estado) + 1, ORDEN.index(estado) + 1):
                    for campo in auto.get(ORDEN[i], ()):
                        if not r[campo] and campo not in vals:
                            vals[campo] = hoy
            if estado != 'completado':
                vals['fecha_completado'] = False
            r.write(vals)
            r._log('etapa', _('%s → %s') % (etiquetas.get(vals['estado_anterior']), etiquetas[estado]), nota)
        return True

    def anular(self, motivo):
        if not (motivo or '').strip():
            raise UserError(_('Indica el motivo de la anulación.'))
        for r in self.filtered(lambda x: x.estado != 'anulado'):
            r.write({'estado_anterior': r.estado, 'estado': 'anulado', 'motivo_anulacion': motivo.strip(),
                     'fecha_etapa': fields.Datetime.now()})
            r._log('etapa', _('Gestión anulada'), motivo.strip())
        return True

    def reabrir(self):
        for r in self.filtered(lambda x: x.estado == 'anulado'):
            destino = r.estado_anterior if r.estado_anterior in EN_GESTION else 'pendiente'
            if destino in REQUIEREN_PAGO and not self.credito_terminado(r.cuenta_id):
                destino = 'documentos'
            r.write({'estado': destino, 'motivo_anulacion': False, 'fecha_etapa': fields.Datetime.now()})
            r._log('etapa', _('Gestión reabierta en «%s»') % dict(ETAPAS)[destino])
        return True

    def asignar(self, user_id, fecha_limite=None):
        usuario = self.env['res.users'].browse(int(user_id)) if user_id else self.env['res.users']
        hoy = fields.Date.context_today(self)
        for r in self:
            vals = {}
            if usuario != r.user_id:
                vals.update({'user_id': usuario.id or False, 'fecha_asignacion': hoy if usuario else False})
            if fecha_limite:
                vals['fecha_limite'] = fecha_limite
            if not vals:
                continue
            r.write(vals)
            partes = []
            if 'user_id' in vals:
                partes.append(_('Responsable: %s') % (usuario.name if usuario else _('sin asignar')))
            if fecha_limite:
                partes.append(_('fecha límite %s') % fields.Date.to_date(fecha_limite).strftime('%d/%m/%Y'))
            r._log('asignacion', ' · '.join(partes))
            if 'user_id' in vals:
                r._programar_actividad()
        return True

    def _programar_actividad(self):
        """Avisa al responsable con una actividad «Por hacer» (si no es quien asigna)."""
        for r in self.filtered(lambda x: x.user_id and x.user_id != self.env.user):
            r.activity_schedule(
                'mail.mail_activity_data_todo',
                date_deadline=r.fecha_limite or fields.Date.context_today(r), user_id=r.user_id.id,
                summary=_('Transferencia vehicular de %s') % (r.partner_id.name or ''),
                note=_('Se te asignó la transferencia %s (placa %s).') % (r.name, r.placa or _('sin placa')))

    @api.model
    def _param(self, clave):
        defecto = PARAMETROS[clave][0]
        valor = self.env['ir.config_parameter'].sudo().get_param(PARAM + clave)
        try:
            return int(valor) if valor not in (None, False, '') else defecto
        except (TypeError, ValueError):
            return defecto

    # ------------------------------------------------------------------ reporte
    def datos_reporte(self):
        """Datos de la ficha impresa (los mismos que ve el JS)."""
        self.ensure_one()
        return self.env['adt.flota360']._tr_detalle_dict(self, para_reporte=True)


class AdtTransferenciaDocumento(models.Model):
    _name = 'adt.flota360.transferencia.documento'
    _description = 'Transferencia vehicular: documento'
    _order = 'sequence, id'

    transferencia_id = fields.Many2one('adt.flota360.transferencia', required=True, ondelete='cascade', index=True)
    tipo_id = fields.Many2one('adt.flota360.transferencia.tipo', string='Tipo', ondelete='set null')
    name = fields.Char(string='Documento', required=True)
    sequence = fields.Integer(default=50)
    descripcion = fields.Char(string='Indicaciones')
    obligatorio = fields.Boolean(default=True)
    etapa_requerida = fields.Selection([e for e in ETAPAS if e[0] not in ('pendiente', 'anulado')],
                                       default='notaria', required=True)
    estado = fields.Selection(ESTADOS_DOC, default='pendiente', required=True)
    fecha = fields.Date(string='Recibido el')
    nota = fields.Char()
    archivo = fields.Binary(attachment=True)
    archivo_nombre = fields.Char()
    user_id = fields.Many2one('res.users', string='Actualizado por')


class AdtTransferenciaEvento(models.Model):
    _name = 'adt.flota360.transferencia.evento'
    _description = 'Transferencia vehicular: bitácora'
    _order = 'fecha desc, id desc'

    transferencia_id = fields.Many2one('adt.flota360.transferencia', required=True, ondelete='cascade', index=True)
    fecha = fields.Datetime(default=fields.Datetime.now, required=True)
    user_id = fields.Many2one('res.users', default=lambda self: self.env.user)
    tipo = fields.Selection(TIPOS_EVENTO, required=True, default='nota')
    etapa = fields.Selection(ETAPAS)
    texto = fields.Text(required=True)
    resultado = fields.Text()


# ====================================================================== API de la acción JS
class AdtFlota360Transferencias(models.AbstractModel):
    _inherit = 'adt.flota360'

    def _tr_check(self, escribir=False):
        if not any(self.env.user.has_group(g) for g in GRUPOS_GESTION):
            raise AccessError(_('No tienes acceso a las transferencias vehiculares.'))
        if escribir:
            self.env['adt.flota360.transferencia'].check_access_rights('write')

    def _tr_modelo(self):
        return self.env['adt.flota360.transferencia']

    def _tr_get(self, transferencia_id):
        r = self._tr_modelo().browse(int(transferencia_id)).exists()
        if not r:
            raise UserError(_('La gestión ya no existe.'))
        return r

    # ------------------------------------------------------------------ resumen del crédito en SQL
    def _tr_resumen_cuotas(self, cuenta_ids):
        if not cuenta_ids:
            return {}
        hoy = fields.Date.context_today(self)
        self.env['adt.comercial.cuotas'].flush(['cuenta_id', 'fecha_cronograma', 'state', 'type', 'monto', 'saldo'])
        self.env['account.payment'].flush(['cuota_id', 'move_id'])
        self.env['account.move'].flush(['date', 'state'])
        self.env.cr.execute("""
            WITH pago AS (
                SELECT ap.cuota_id, MAX(am.date) AS fecha
                  FROM account_payment ap JOIN account_move am ON am.id = ap.move_id
                 WHERE am.state = 'posted' AND ap.cuota_id IS NOT NULL
                 GROUP BY ap.cuota_id
            )
            SELECT q.cuenta_id,
                   COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE q.state = 'pagado') AS pagadas,
                   COUNT(*) FILTER (WHERE q.state IN ('pendiente', 'a_cuenta', 'retrasado')) AS restantes,
                   COALESCE(SUM(q.saldo) FILTER (WHERE q.state IN ('pendiente', 'a_cuenta', 'retrasado')), 0) AS saldo,
                   MAX(q.fecha_cronograma) AS ultima_fecha,
                   MIN(q.fecha_cronograma) FILTER (WHERE q.state IN ('pendiente', 'a_cuenta', 'retrasado')) AS proxima,
                   COALESCE(MAX(%(hoy)s::date - q.fecha_cronograma)
                            FILTER (WHERE q.state IN ('pendiente', 'a_cuenta', 'retrasado')
                                    AND q.fecha_cronograma < %(hoy)s), 0) AS deuda_dias,
                   MAX(p.fecha) AS ultimo_pago
              FROM adt_comercial_cuotas q
              LEFT JOIN pago p ON p.cuota_id = q.id
             WHERE q.type = 'cuota' AND q.state != 'anulada' AND q.cuenta_id = ANY(%(ids)s)
             GROUP BY q.cuenta_id
        """, {'ids': list(cuenta_ids), 'hoy': hoy})
        return {r['cuenta_id']: r for r in self.env.cr.dictfetchall()}

    def _tr_papeletas_impagas(self, vehiculo_ids):
        if 'adt.papeleta' not in self.env or not vehiculo_ids:
            return {}
        out = defaultdict(lambda: {'n': 0, 'monto': 0.0})
        for p in self.env['adt.papeleta'].sudo().search_read(
                [('vehicle_id', 'in', list(vehiculo_ids)), ('state', '!=', 'pagado')], ['vehicle_id', 'monto']):
            d = out[p['vehicle_id'][0]]
            d['n'] += 1
            d['monto'] += p['monto'] or 0.0
        return out

    @staticmethod
    def _tr_terminado(cuenta_state, mora, q):
        return cuenta_state == 'pagado' or (bool(q) and not q.get('restantes') and not mora)

    # ------------------------------------------------------------------ tablero
    def _tr_dominio_busqueda(self, busqueda):
        """Dominio sobre adt.comercial.cuentas: cada palabra debe aparecer en algún dato del cliente, la moto o el crédito."""
        dominio = []
        for palabra in (busqueda or '').split():
            dominio = expression.AND([dominio, expression.OR([[(c, 'ilike', palabra)] for c in (
                'partner_id.name', 'partner_id.vat', 'partner_id.mobile', 'partner_id.phone',
                'vehiculo_id.license_plate', 'vehiculo_id.vin_sn', 'reference_no')])])
        return dominio

    def _tr_candidatos(self, busqueda=''):
        """Créditos sin gestión que ya terminaron de pagar o terminan pronto."""
        T = self._tr_modelo()
        hoy = fields.Date.context_today(self)
        anticipacion = T._param('dias_anticipacion')
        historico = T._param('dias_historico')
        atraso_max = T._param('atraso_max')
        Cuenta = self.env['adt.comercial.cuentas'].sudo()
        con_gestion = T.sudo().with_context(active_test=False).search([]).mapped('cuenta_id').ids
        dominio = [('state', 'in', ('en_curso', 'pagado')), ('partner_id', '!=', False), ('id', 'not in', con_gestion)]
        dominio += self._tr_dominio_busqueda(busqueda)
        cuentas = Cuenta.search_read(dominio, [
            'reference_no', 'partner_id', 'partner_document', 'mobile', 'state', 'tipo_financiera_id',
            'vehiculo_id', 'moto_modelo', 'moto_marca', 'moto_placa', 'mora_pendiente', 'fecha_desembolso', 'qty_cuotas'])
        resumen = self._tr_resumen_cuotas([c['id'] for c in cuentas])
        papeletas = self._tr_papeletas_impagas({c['vehiculo_id'][0] for c in cuentas if c['vehiculo_id']})
        out = []
        for c in cuentas:
            q = resumen.get(c['id'], {})
            terminado = self._tr_terminado(c['state'], c['mora_pendiente'], q)
            fin = q.get('ultima_fecha')
            if terminado:
                if historico and fin and fin < hoy - timedelta(days=historico):
                    continue
                grupo = 'pagado'
            elif fin and fin <= hoy + timedelta(days=anticipacion) and q.get('deuda_dias', 0) <= atraso_max:
                grupo = 'por_terminar'
            else:
                continue
            item = self._tr_item_cuenta(c, q, papeletas, terminado)
            item.update({'tipo': 'candidato', 'grupo': grupo})
            out.append(item)
        out.sort(key=lambda i: (i['grupo'] != 'pagado', i['fin'] or '9999'))
        return out

    def _tr_item_cuenta(self, c, q, papeletas, terminado):
        pap = papeletas.get(c['vehiculo_id'][0], {}) if c['vehiculo_id'] else {}
        alertas = []
        if not c['moto_placa']:
            alertas.append({'nivel': 'atencion', 'texto': _('Moto sin placa')})
        if pap.get('n'):
            alertas.append({'nivel': 'critico', 'texto': _('%d papeleta(s) impaga(s)') % pap['n']})
        if not terminado and q.get('deuda_dias'):
            alertas.append({'nivel': 'critico', 'texto': _('Cuotas atrasadas %d días') % q['deuda_dias']})
        if c['mora_pendiente']:
            alertas.append({'nivel': 'atencion', 'texto': _('Mora pendiente S/ %.2f') % c['mora_pendiente']})
        return {
            'cuenta_id': c['id'],
            'referencia': c['reference_no'] or '',
            'cliente': c['partner_id'][1] if c['partner_id'] else '',
            'cliente_id': c['partner_id'][0] if c['partner_id'] else False,
            'documento': c['partner_document'] or '',
            'telefono': c['mobile'] or '',
            'financiera': c['tipo_financiera_id'][1] if c['tipo_financiera_id'] else '',
            'moto': ' '.join(filter(None, [c.get('moto_marca'), c.get('moto_modelo')])),
            'placa': c['moto_placa'] or '',
            'terminado': terminado,
            'pagadas': q.get('pagadas', 0),
            'total_cuotas': q.get('total', 0) or c.get('qty_cuotas') or 0,
            'restantes': q.get('restantes', 0),
            'saldo': q.get('saldo', 0.0),
            'fin': fields.Date.to_string(q['ultima_fecha']) if q.get('ultima_fecha') else '',
            'ultimo_pago': fields.Date.to_string(q['ultimo_pago']) if q.get('ultimo_pago') else '',
            'alertas': alertas,
        }

    def _tr_dominio_gestion(self, vista, busqueda='', responsable=None, filtro=None):
        if vista == 'completadas':
            dominio = [('estado', '=', 'completado')]
        elif vista == 'anuladas':
            dominio = [('estado', '=', 'anulado')]
        elif vista in EN_GESTION:
            dominio = [('estado', '=', vista)]
        else:
            dominio = [('estado', 'in', EN_GESTION)]
        hoy = fields.Date.context_today(self)
        if filtro == 'vencidas':
            dominio += [('fecha_limite', '<', hoy), ('estado', 'in', EN_GESTION)]
        elif filtro == 'sin_responsable':
            dominio += [('user_id', '=', False)]
        elif filtro == 'urgentes':
            dominio += [('prioridad', '!=', '0')]
        elif filtro == 'observadas':
            dominio += ['|', ('sunarp_observado', '=', True), ('documento_ids.estado', '=', 'observado')]
        if responsable == 'yo':
            dominio += [('user_id', '=', self.env.uid)]
        elif responsable == 'ninguno':
            dominio += [('user_id', '=', False)]
        elif responsable:
            dominio += [('user_id', '=', int(responsable))]
        if (busqueda or '').strip():
            # Los créditos se buscan con sudo: sus reglas de acceso no deben ocultar la gestión al buscar.
            cuentas = self.env['adt.comercial.cuentas'].sudo().search(self._tr_dominio_busqueda(busqueda))
            dominio = expression.AND([dominio, [('cuenta_id', 'in', cuentas.ids)]])
        return dominio

    def _tr_items_gestion(self, registros):
        T = self._tr_modelo()
        hoy = fields.Date.context_today(self)
        alerta_etapa = T._param('dias_alerta_etapa')
        cuentas = {c['id']: c for c in self.env['adt.comercial.cuentas'].sudo().search_read(
            [('id', 'in', registros.mapped('cuenta_id').ids)], [
                'reference_no', 'partner_id', 'partner_document', 'mobile', 'state', 'tipo_financiera_id',
                'vehiculo_id', 'moto_modelo', 'moto_marca', 'moto_placa', 'mora_pendiente', 'qty_cuotas'])}
        resumen = self._tr_resumen_cuotas(list(cuentas))
        papeletas = self._tr_papeletas_impagas({c['vehiculo_id'][0] for c in cuentas.values() if c['vehiculo_id']})
        etiquetas = dict(ETAPAS)
        out = []
        for r in registros:
            c = cuentas.get(r.cuenta_id.id)
            if not c:
                continue
            q = resumen.get(c['id'], {})
            terminado = self._tr_terminado(c['state'], c['mora_pendiente'], q)
            item = self._tr_item_cuenta(c, q, papeletas, terminado)
            dias_etapa = (fields.Datetime.now() - r.fecha_etapa).days if r.fecha_etapa else 0
            activa = r.estado in EN_GESTION
            if activa and r.fecha_limite and r.fecha_limite < hoy:
                item['alertas'].insert(0, {'nivel': 'critico', 'texto': _('Vencida hace %d días') % (hoy - r.fecha_limite).days})
            if activa and not r.user_id:
                item['alertas'].append({'nivel': 'atencion', 'texto': _('Sin responsable')})
            if activa and dias_etapa >= alerta_etapa:
                item['alertas'].append({'nivel': 'atencion', 'texto': _('%d días en la etapa') % dias_etapa})
            if r.sunarp_observado and activa:
                item['alertas'].append({'nivel': 'critico', 'texto': _('Observado en SUNARP')})
            observados = r.documento_ids.filtered(lambda d: d.estado == 'observado')
            if observados and activa:
                item['alertas'].append({'nivel': 'critico', 'texto': _('%d documento(s) observado(s)') % len(observados)})
            if activa and not r.gps_retirado and ORDEN.index(r.estado) >= ORDEN.index('levantamiento'):
                item['alertas'].append({'nivel': 'atencion', 'texto': _('GPS sin retirar')})
            if not activa:
                item['alertas'] = []
            item.update({
                'tipo': 'gestion',
                'id': r.id,
                'codigo': r.name,
                'estado': r.estado,
                'estado_texto': etiquetas[r.estado],
                'paso': ORDEN.index(r.estado) if r.estado in ORDEN else -1,
                'prioridad': r.prioridad,
                'responsable': r.user_id.name or '',
                'responsable_id': r.user_id.id or False,
                'fecha_limite': fields.Date.to_string(r.fecha_limite) if r.fecha_limite else '',
                'vencida': bool(activa and r.fecha_limite and r.fecha_limite < hoy),
                'dias_limite': (r.fecha_limite - hoy).days if r.fecha_limite else None,
                'dias_etapa': dias_etapa,
                'docs_total': r.docs_total,
                'docs_listos': r.docs_listos,
                'fecha_completado': fields.Date.to_string(r.fecha_completado) if r.fecha_completado else '',
                'inicio': fields.Date.to_string(r.fecha_inicio) if r.fecha_inicio else '',
            })
            out.append(item)
        return out

    @api.model
    def tr_tablero(self, vista='gestion', busqueda='', responsable=None, filtro=None, offset=0):
        """Contadores por etapa y la lista de la vista pedida.

        vista: 'candidatos', 'gestion' (todas en curso), una etapa de EN_GESTION, 'completadas' o 'anuladas'."""
        self._tr_check()
        T = self._tr_modelo()
        hoy = fields.Date.context_today(self)
        offset = int(offset or 0)
        candidatos = self._tr_candidatos(busqueda if vista == 'candidatos' else '')
        if vista == 'candidatos':
            if filtro in ('pagado', 'por_terminar'):
                candidatos_vista = [c for c in candidatos if c['grupo'] == filtro]
            else:
                candidatos_vista = candidatos
            items = candidatos_vista[offset:offset + POR_PAGINA]
            total = len(candidatos_vista)
        else:
            dominio = self._tr_dominio_gestion(vista, busqueda, responsable, filtro)
            registros = T.search(dominio, offset=offset, limit=POR_PAGINA)
            items = self._tr_items_gestion(registros)
            total = T.search_count(dominio)
        conteo_etapas = {g['estado']: g['estado_count'] for g in T.read_group([], ['estado'], ['estado'])}
        if vista == 'candidatos' and busqueda:
            todos = self._tr_candidatos('')
        else:
            todos = candidatos
        activos = [('estado', 'in', EN_GESTION)]
        usuarios = self.env['res.users'].search([('share', '=', False), ('groups_id', 'in', [
            self.env.ref('fleet.fleet_group_user').id])], order='name')
        return {
            'vista': vista,
            'items': items,
            'total': total,
            'hay_mas': offset + len(items) < total,
            'hoy': fields.Date.to_string(hoy),
            'etapas': [{'codigo': k, 'nombre': v} for k, v in ETAPAS],
            'orden': ORDEN,
            'conteos': {
                'candidatos': len(todos),
                'pagados': sum(1 for c in todos if c['grupo'] == 'pagado'),
                'por_terminar': sum(1 for c in todos if c['grupo'] == 'por_terminar'),
                'gestion': sum(conteo_etapas.get(e, 0) for e in EN_GESTION),
                'completadas': conteo_etapas.get('completado', 0),
                'anuladas': conteo_etapas.get('anulado', 0),
                'etapas': {e: conteo_etapas.get(e, 0) for e in EN_GESTION},
                'vencidas': T.search_count(activos + [('fecha_limite', '<', hoy)]),
                'sin_responsable': T.search_count(activos + [('user_id', '=', False)]),
                'mias': T.search_count(activos + [('user_id', '=', self.env.uid)]),
                'completadas_mes': T.search_count([('estado', '=', 'completado'),
                                                   ('fecha_completado', '>=', hoy.replace(day=1))]),
            },
            'usuarios': [{'id': u.id, 'nombre': u.name} for u in usuarios],
            'uid': self.env.uid,
            'puede_editar': T.check_access_rights('write', raise_exception=False),
            'puede_configurar': self.env.user.has_group('adt_comercial.group_access_adt_comercial_gerencia')
                                or self.env.user.has_group('base.group_system'),
        }

    # ------------------------------------------------------------------ detalle
    def _tr_cuenta_dict(self, cuenta):
        c = cuenta.sudo()
        q = self._tr_resumen_cuotas([c.id]).get(c.id, {})
        terminado = self._tr_terminado(c.state, c.mora_pendiente, q)
        cuotas = c.cuota_ids.filtered(lambda x: x.type == 'cuota' and x.state != 'anulada').sorted(
            lambda x: (x.fecha_cronograma or fields.Date.today(), x.id))
        estados_cuota = dict(self.env['adt.comercial.cuotas']._fields['state']._description_selection(self.env))
        estados_cuenta = dict(c._fields['state']._description_selection(self.env))
        return {
            'id': c.id,
            'referencia': c.reference_no or '',
            'estado': c.state,
            'estado_texto': estados_cuenta.get(c.state, ''),
            'terminado': terminado,
            'financiera': c.tipo_financiera_id.name or '',
            'desembolso': fields.Date.to_string(c.fecha_desembolso) if c.fecha_desembolso else '',
            'entrega': fields.Date.to_string(c.fecha_entrega) if c.fecha_entrega else '',
            'monto_total': c.monto_total,
            'inicial': c.monto_inicial,
            'monto_cuota': c.monto_cuota,
            'periodicidad': dict(c._fields['periodicidad']._description_selection(self.env)).get(c.periodicidad, '')
            if c.periodicidad else '',
            'total_cuotas': q.get('total', 0) or c.qty_cuotas,
            'pagadas': q.get('pagadas', 0),
            'restantes': q.get('restantes', 0),
            'saldo': q.get('saldo', 0.0),
            'mora': c.mora_pendiente,
            'fin': fields.Date.to_string(q['ultima_fecha']) if q.get('ultima_fecha') else '',
            'proxima': fields.Date.to_string(q['proxima']) if q.get('proxima') else '',
            'ultimo_pago': fields.Date.to_string(q['ultimo_pago']) if q.get('ultimo_pago') else '',
            'deuda_dias': q.get('deuda_dias', 0),
            'gps_chip': c.gps_chip or '',
            'gps_activo': c.gps_activo,
            'soat': c.soat_activo,
            'tarjeta': c.moto_tarjeta or '',
            'asesor': c.user_id.name if 'user_id' in c._fields and c.user_id else '',
            'cronograma': [{
                'n': q2.name or str(i + 1),
                'fecha': fields.Date.to_string(q2.fecha_cronograma) if q2.fecha_cronograma else '',
                'monto': q2.monto,
                'saldo': q2.saldo,
                'estado': q2.state,
                'estado_texto': estados_cuota.get(q2.state, ''),
                'pago': q2.real_date or '',
            } for i, q2 in enumerate(cuotas)],
        }

    def _tr_cliente_dict(self, p):
        p = p.sudo()
        g = lambda campo: p[campo] if campo in p._fields else False
        direccion = ', '.join(filter(None, [p.street, p.street2, p.city, p.state_id.name if p.state_id else '']))
        return {
            'id': p.id,
            'nombre': p.name or '',
            'documento': p.vat or g('document_number') or '',
            'tipo_documento': dict(p._fields['adt_doc_tipo']._description_selection(self.env)).get(g('adt_doc_tipo'), '')
            if g('adt_doc_tipo') else '',
            'verificado': bool(g('adt_doc_verificado')),
            'telefono': p.mobile or '',
            'telefono2': p.phone if p.phone and p.phone != p.mobile else '',
            'email': p.email or '',
            'direccion': direccion,
            'ocupacion': dict(p._fields['occupation']._description_selection(self.env)).get(g('occupation'), '')
            if g('occupation') else '',
        }

    def _tr_vehiculo_dict(self, v):
        if not v:
            return {}
        v = v.sudo()
        g = lambda campo: v[campo] if campo in v._fields else False
        return {
            'id': v.id,
            'marca': v.model_id.brand_id.name or '',
            'modelo': v.model_id.name or '',
            'anio': g('model_year') or '',
            'color': g('color') or '',
            'placa': v.license_plate or '',
            'chasis': v.vin_sn or '',
            'motor': g('x_motor_sn') or '',
            'conductor': v.driver_id.name or '',
        }

    def _tr_papeletas_lista(self, vehiculo):
        if 'adt.papeleta' not in self.env or not vehiculo:
            return []
        return [{
            'numero': p.name, 'fecha': fields.Date.to_string(p.fecha_papeleta) if p.fecha_papeleta else '',
            'monto': p.monto, 'pagada': p.state == 'pagado',
        } for p in self.env['adt.papeleta'].sudo().search([('vehicle_id', '=', vehiculo.id)], order='fecha_papeleta desc')]

    def _tr_documento_dict(self, d):
        nombre = d.archivo_nombre or ''
        mimetype = mimetypes.guess_type(nombre)[0] or '' if nombre else ''
        url = '/web/content?model=adt.flota360.transferencia.documento&id=%d&field=archivo&filename_field=archivo_nombre' % d.id
        return {
            'id': d.id,
            'nombre': d.name,
            'descripcion': d.descripcion or '',
            'obligatorio': d.obligatorio,
            'etapa': d.etapa_requerida,
            'estado': d.estado,
            'fecha': fields.Date.to_string(d.fecha) if d.fecha else '',
            'nota': d.nota or '',
            'archivo': bool(d.archivo_nombre),
            'archivo_nombre': nombre,
            'imagen': mimetype.startswith('image/'),
            'pdf': mimetype == 'application/pdf',
            'url': url if d.archivo_nombre else '',
            'descarga': url + '&download=true' if d.archivo_nombre else '',
            'usuario': d.user_id.name or '',
        }

    def _tr_detalle_dict(self, r, para_reporte=False):
        etiquetas = dict(ETAPAS)
        hoy = fields.Date.context_today(self)
        item = (self._tr_items_gestion(r) or [{}])[0]
        hitos = {
            'pendiente': r.fecha_inicio, 'documentos': None, 'levantamiento': r.lev_fecha_emision or r.lev_fecha_solicitud,
            'notaria': r.notaria_fecha_firma or r.notaria_fecha_cita, 'sunarp': r.sunarp_fecha_inscripcion or r.sunarp_fecha_presentacion,
            'entrega': r.entrega_fecha, 'completado': r.fecha_completado,
        }
        paso = ORDEN.index(r.estado) if r.estado in ORDEN else (
            ORDEN.index(r.estado_anterior) if r.estado_anterior in ORDEN else 0)
        siguiente = ORDEN[paso + 1] if r.estado in ORDEN and paso + 1 < len(ORDEN) else None
        eventos = r.evento_ids.sorted(lambda e: (e.fecha, e.id), reverse=True)
        datos = {}
        for k, t in CAMPOS_EDITABLES.items():
            v = r[k]
            if t == 'date':
                v = fields.Date.to_string(v) if v else ''
            elif t in ('char', 'text', 'sel'):
                v = v or ''
            elif t == 'float':
                v = v or 0.0
            datos[k] = v
        return dict(item, **{
            'id': r.id,
            'codigo': r.name,
            'estado': r.estado,
            'estado_texto': etiquetas[r.estado],
            'estado_anterior': r.estado_anterior or '',
            'motivo_anulacion': r.motivo_anulacion or '',
            'responsable': r.user_id.name or '',
            'responsable_id': r.user_id.id or False,
            'fecha_asignacion': fields.Date.to_string(r.fecha_asignacion) if r.fecha_asignacion else '',
            'inicio': fields.Date.to_string(r.fecha_inicio) if r.fecha_inicio else '',
            'fecha_etapa': fields.Datetime.to_string(r.fecha_etapa) if r.fecha_etapa else '',
            'pasos': [{
                'codigo': e, 'nombre': etiquetas[e],
                'estado': 'hecho' if i < paso or r.estado == 'completado' else ('actual' if i == paso else 'pendiente'),
                'fecha': fields.Date.to_string(hitos[e]) if hitos.get(e) else '',
            } for i, e in enumerate(ORDEN)],
            'siguiente': {'codigo': siguiente, 'nombre': etiquetas[siguiente],
                          'faltan': r.faltantes_para(siguiente)} if siguiente else None,
            'anterior': ORDEN[paso - 1] if r.estado in ORDEN and paso > 0 else None,
            'datos': datos,
            'costo_total': r.costo_total,
            'documentos': [self._tr_documento_dict(d) for d in r.documento_ids],
            'eventos': [{
                'id': e.id, 'fecha': fields.Datetime.to_string(e.fecha), 'usuario': e.user_id.name or '',
                'tipo': e.tipo, 'tipo_texto': dict(TIPOS_EVENTO).get(e.tipo, ''), 'texto': e.texto,
                'resultado': e.resultado or '', 'etapa': etiquetas.get(e.etapa, ''),
            } for e in eventos[:25 if para_reporte else None]],
            'cliente_datos': self._tr_cliente_dict(r.partner_id),
            'vehiculo': self._tr_vehiculo_dict(r.vehiculo_id),
            'credito': self._tr_cuenta_dict(r.cuenta_id),
            'papeletas': self._tr_papeletas_lista(r.vehiculo_id),
            'hoy': fields.Date.to_string(hoy),
        })

    @api.model
    def tr_detalle(self, transferencia_id):
        self._tr_check()
        return self._tr_detalle_dict(self._tr_get(transferencia_id))

    @api.model
    def tr_detalle_cuenta(self, cuenta_id):
        """Candidato (aún sin gestión): todos los datos del cliente, la moto y el crédito."""
        self._tr_check()
        cuenta = self.env['adt.comercial.cuentas'].sudo().browse(int(cuenta_id)).exists()
        if not cuenta:
            raise UserError(_('El crédito ya no existe.'))
        existente = self._tr_modelo().search([('cuenta_id', '=', cuenta.id)], limit=1)
        if existente:
            return self._tr_detalle_dict(existente)
        credito = self._tr_cuenta_dict(cuenta)
        return {
            'tipo': 'candidato',
            'cuenta_id': cuenta.id,
            'cliente': cuenta.partner_id.name or '',
            'referencia': cuenta.reference_no or '',
            'terminado': credito['terminado'],
            'cliente_datos': self._tr_cliente_dict(cuenta.partner_id),
            'vehiculo': self._tr_vehiculo_dict(cuenta.vehiculo_id),
            'credito': credito,
            'papeletas': self._tr_papeletas_lista(cuenta.vehiculo_id),
            'pasos': [{'codigo': e, 'nombre': dict(ETAPAS)[e], 'estado': 'pendiente', 'fecha': ''} for e in ORDEN],
            'hoy': fields.Date.to_string(fields.Date.context_today(self)),
        }

    # ------------------------------------------------------------------ acciones
    def _tr_resultado(self, registros, funcion):
        """Aplica `funcion` a cada registro por separado y junta los errores (acciones masivas)."""
        ok, errores = [], []
        for r in registros:
            try:
                with self.env.cr.savepoint():
                    funcion(r)
                ok.append(r.id)
            except (UserError, ValidationError) as e:
                errores.append({'id': r.id, 'cliente': r.partner_id.name or r.name,
                                'mensaje': e.args[0] if e.args else str(e)})
        return {'ok': ok, 'errores': errores}

    @api.model
    def tr_iniciar(self, cuenta_ids, user_id=None, fecha_limite=None, prioridad='0', nota=None):
        """Crea la gestión de uno o varios créditos (candidatos)."""
        self._tr_check(escribir=True)
        T = self._tr_modelo()
        cuentas = self.env['adt.comercial.cuentas'].sudo().browse([int(i) for i in cuenta_ids or []]).exists()
        if not cuentas:
            raise UserError(_('Selecciona al menos un cliente.'))
        existentes = set(T.search([('cuenta_id', 'in', cuentas.ids)]).mapped('cuenta_id').ids)
        creadas = T
        for c in cuentas.filtered(lambda x: x.id not in existentes):
            vals = {'cuenta_id': c.id, 'prioridad': prioridad or '0', 'user_id': int(user_id) if user_id else False}
            if fecha_limite:
                vals['fecha_limite'] = fecha_limite
            r = T.create(vals)
            if nota:
                r._log('nota', nota)
            r._programar_actividad()
            creadas |= r
        return {'creadas': creadas.ids, 'omitidas': len(existentes)}

    @api.model
    def tr_asignar(self, ids, user_id=None, fecha_limite=None):
        self._tr_check(escribir=True)
        registros = self._tr_modelo().browse([int(i) for i in ids or []]).exists()
        return self._tr_resultado(registros, lambda r: r.asignar(user_id, fecha_limite or None))

    @api.model
    def tr_prioridad(self, ids, prioridad):
        self._tr_check(escribir=True)
        if prioridad not in dict(PRIORIDADES):
            raise UserError(_('Prioridad inválida.'))
        registros = self._tr_modelo().browse([int(i) for i in ids or []]).exists()
        registros.write({'prioridad': prioridad})
        registros._log('datos', _('Prioridad: %s') % dict(PRIORIDADES)[prioridad])
        return True

    @api.model
    def tr_mover(self, ids, estado, nota=None):
        self._tr_check(escribir=True)
        registros = self._tr_modelo().browse([int(i) for i in ids or []]).exists()
        return self._tr_resultado(registros, lambda r: r.mover(estado, nota))

    @api.model
    def tr_anular(self, ids, motivo):
        self._tr_check(escribir=True)
        registros = self._tr_modelo().browse([int(i) for i in ids or []]).exists()
        registros.anular(motivo)
        return True

    @api.model
    def tr_reabrir(self, transferencia_id):
        self._tr_check(escribir=True)
        self._tr_get(transferencia_id).reabrir()
        return self.tr_detalle(transferencia_id)

    @api.model
    def tr_guardar(self, transferencia_id, valores):
        """Guarda los datos del trámite (levantamiento, notaría, SUNARP, GPS, gastos, entrega)."""
        self._tr_check(escribir=True)
        r = self._tr_get(transferencia_id)
        if not isinstance(valores, dict):
            raise UserError(_('Datos inválidos.'))
        vals = {}
        for k, v in valores.items():
            tipo = CAMPOS_EDITABLES.get(k)
            if not tipo:
                continue
            if tipo == 'bool':
                v = bool(v)
            elif tipo == 'float':
                try:
                    v = float(v or 0)
                except (TypeError, ValueError):
                    raise UserError(_('Monto inválido en %s.') % r._fields[k].string)
                if v < 0:
                    raise UserError(_('El monto de %s no puede ser negativo.') % r._fields[k].string)
            else:
                v = (v.strip() if isinstance(v, str) else v) or False
            actual = r[k]
            if tipo == 'date' and actual:
                actual = fields.Date.to_string(actual)
            if (actual or False) != v:
                vals[k] = v
        if vals.get('prioridad') and vals['prioridad'] not in dict(PRIORIDADES):
            raise UserError(_('Prioridad inválida.'))
        if vals.get('gastos_a_cargo') and vals['gastos_a_cargo'] not in ('cliente', 'empresa'):
            raise UserError(_('Valor inválido para «gastos a cargo de».'))
        if vals.get('gastos_pagados') and not (vals.get('gastos_fecha_pago') or r.gastos_fecha_pago):
            vals['gastos_fecha_pago'] = fields.Date.context_today(self)
        if vals.get('gps_retirado') and not (vals.get('gps_fecha_retiro') or r.gps_fecha_retiro):
            vals['gps_fecha_retiro'] = fields.Date.context_today(self)
        if vals:
            r.write(vals)
            nombres = [r._fields[k].string for k in vals if k != 'notas']
            if nombres:
                r._log('datos', _('Actualizó: %s') % ', '.join(nombres))
        return self.tr_detalle(r.id)

    @api.model
    def tr_documento(self, documento_id, valores):
        """Cambia el estado, la nota o el archivo de un documento del checklist."""
        self._tr_check(escribir=True)
        d = self.env['adt.flota360.transferencia.documento'].browse(int(documento_id)).exists()
        if not d:
            raise UserError(_('El documento ya no existe.'))
        vals = {'user_id': self.env.uid}
        log = []
        if 'estado' in valores:
            if valores['estado'] not in dict(ESTADOS_DOC):
                raise UserError(_('Estado inválido.'))
            vals['estado'] = valores['estado']
            if valores['estado'] == 'recibido' and not d.fecha:
                vals['fecha'] = fields.Date.context_today(self)
            if valores['estado'] in ('pendiente', 'no_aplica'):
                vals['fecha'] = False
            log.append(dict(ESTADOS_DOC)[valores['estado']].lower())
        if 'nota' in valores:
            vals['nota'] = (valores['nota'] or '').strip() or False
            if vals['nota']:
                log.append(_('nota: %s') % vals['nota'])
        if valores.get('archivo'):
            try:
                base64.b64decode(valores['archivo'], validate=True)
            except Exception:
                raise UserError(_('El archivo no es válido.'))
            vals.update({'archivo': valores['archivo'], 'archivo_nombre': valores.get('archivo_nombre') or 'archivo'})
            if 'estado' not in valores and d.estado in ('pendiente', 'observado'):
                vals.update({'estado': 'recibido', 'fecha': fields.Date.context_today(self)})
            log.append(_('archivo «%s»') % vals['archivo_nombre'])
        if valores.get('quitar_archivo'):
            vals.update({'archivo': False, 'archivo_nombre': False})
            log.append(_('quitó el archivo'))
        d.write(vals)
        if log:
            d.transferencia_id._log('documento', '%s: %s' % (d.name, ', '.join(log)))
        return self.tr_detalle(d.transferencia_id.id)

    @api.model
    def tr_documento_agregar(self, transferencia_id, nombre, obligatorio=False, etapa='notaria'):
        self._tr_check(escribir=True)
        r = self._tr_get(transferencia_id)
        if not (nombre or '').strip():
            raise UserError(_('Escribe el nombre del documento.'))
        if etapa not in ORDEN or etapa == 'pendiente':
            etapa = 'notaria'
        self.env['adt.flota360.transferencia.documento'].create({
            'transferencia_id': r.id, 'name': nombre.strip(), 'obligatorio': bool(obligatorio),
            'etapa_requerida': etapa, 'sequence': 100})
        r._log('documento', _('Agregó el documento «%s»') % nombre.strip())
        return self.tr_detalle(r.id)

    @api.model
    def tr_documento_quitar(self, documento_id):
        self._tr_check(escribir=True)
        d = self.env['adt.flota360.transferencia.documento'].browse(int(documento_id)).exists()
        if not d:
            raise UserError(_('El documento ya no existe.'))
        if d.tipo_id and d.obligatorio:
            raise UserError(_('Es un documento obligatorio del catálogo: márcalo como «No aplica».'))
        r = d.transferencia_id
        r._log('documento', _('Quitó el documento «%s»') % d.name)
        d.unlink()
        return self.tr_detalle(r.id)

    @api.model
    def tr_evento(self, transferencia_id, tipo, texto, resultado=None):
        """Agrega una nota, llamada, WhatsApp o visita a la bitácora."""
        self._tr_check(escribir=True)
        r = self._tr_get(transferencia_id)
        if tipo not in ('nota', 'llamada', 'whatsapp', 'visita'):
            raise UserError(_('Tipo de registro inválido.'))
        if not (texto or '').strip():
            raise UserError(_('Escribe el detalle.'))
        r._log(tipo, texto.strip(), (resultado or '').strip() or False)
        return self.tr_detalle(r.id)

    @api.model
    def tr_imprimir(self, ids, formato='ficha'):
        """Acción del PDF: 'ficha' (una hoja por cliente) o 'relacion' (lista de tareas por responsable)."""
        self._tr_check()
        registros = self._tr_modelo().browse([int(i) for i in ids or []]).exists()
        if not registros:
            raise UserError(_('Selecciona al menos una gestión para imprimir.'))
        ref = 'adt_flota_360.action_report_transferencia_relacion' if formato == 'relacion' \
            else 'adt_flota_360.action_report_transferencia_ficha'
        return self.env.ref(ref).report_action(registros)

    @api.model
    def tr_ids_vista(self, vista='gestion', busqueda='', responsable=None, filtro=None):
        """Todos los ids de la vista actual (para «seleccionar todo» e imprimir en masa)."""
        self._tr_check()
        if vista == 'candidatos':
            items = self._tr_candidatos(busqueda)
            if filtro in ('pagado', 'por_terminar'):
                items = [c for c in items if c['grupo'] == filtro]
            return [c['cuenta_id'] for c in items]
        return self._tr_modelo().search(self._tr_dominio_gestion(vista, busqueda, responsable, filtro)).ids

    # ------------------------------------------------------------------ configuración
    @api.model
    def tr_config(self):
        self._tr_check()
        T = self._tr_modelo()
        Tipo = self.env['adt.flota360.transferencia.tipo'].with_context(active_test=False)
        return {
            'parametros': [{'clave': k, 'etiqueta': v[1], 'valor': T._param(k)} for k, v in PARAMETROS.items()],
            'tipos': [{'id': t.id, 'nombre': t.name, 'etapa': t.etapa_requerida, 'obligatorio': t.obligatorio,
                       'descripcion': t.descripcion or '', 'activo': t.active, 'secuencia': t.sequence}
                      for t in Tipo.search([])],
            'etapas': [{'codigo': k, 'nombre': v} for k, v in ETAPAS if k not in ('pendiente', 'anulado')],
        }

    @api.model
    def tr_config_guardar(self, parametros=None, tipos=None):
        if not (self.env.user.has_group('adt_comercial.group_access_adt_comercial_gerencia')
                or self.env.user.has_group('base.group_system')):
            raise AccessError(_('Solo gerencia puede cambiar la configuración de transferencias.'))
        Param = self.env['ir.config_parameter'].sudo()
        for clave, valor in (parametros or {}).items():
            if clave in PARAMETROS:
                try:
                    valor = max(0, int(valor))
                except (TypeError, ValueError):
                    raise UserError(_('Valor inválido: %s') % PARAMETROS[clave][1])
                Param.set_param(PARAM + clave, valor)
        Tipo = self.env['adt.flota360.transferencia.tipo'].sudo().with_context(active_test=False)
        etapas_validas = [e for e in ORDEN if e != 'pendiente']
        for i, t in enumerate(tipos or []):
            nombre = (t.get('nombre') or '').strip()
            if not nombre:
                continue
            vals = {
                'name': nombre, 'sequence': (i + 1) * 10,
                'etapa_requerida': t.get('etapa') if t.get('etapa') in etapas_validas else 'notaria',
                'obligatorio': bool(t.get('obligatorio')), 'descripcion': (t.get('descripcion') or '').strip() or False,
                'active': bool(t.get('activo', True)),
            }
            if t.get('id'):
                Tipo.browse(int(t['id'])).write(vals)
            else:
                Tipo.create(vals)
        return self.tr_config()
