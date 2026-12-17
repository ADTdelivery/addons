# -*- coding: utf-8 -*-
"""Oportunidad de venta ADT.

Una oportunidad = una moto. Avanza a mano en las primeras etapas (Kanban) y sola en las
últimas, siguiendo a la simulación, Sentinel, el expediente y la cuenta comercial
(ver los modelos de este módulo que heredan a cada uno).

Regla de las automatizaciones: **solo avanzan**. Nunca regresan una oportunidad que la
asesora movió más adelante, y nunca tocan una oportunidad ganada o perdida.
"""
import difflib
import logging
import re
import unicodedata
from datetime import timedelta

from markupsafe import escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.adt_clientes_extension.models.res_partner import (
    ClienteInvalido, _documento, _telefono, _texto)

_logger = logging.getLogger(__name__)

CANALES = [
    ('whatsapp', 'WhatsApp'),
    ('llamada', 'Llamada'),
    ('tienda', 'Tienda'),
    ('referido', 'Referido'),
    ('facebook', 'Facebook'),
    ('web', 'Página web'),
    ('app', 'App de asesoras'),
    ('recompra', 'Recompra'),
    ('link', 'Link del vendedor'),
]
# Fuente UTM de cada canal: así los reportes nativos de Odoo (por "Fuente") también sirven.
FUENTE_CANAL = {clave: 'adt_crm.utm_source_%s' % clave for clave, _label in CANALES}

TIPOS_OPORTUNIDAD = [('nueva', 'Cliente nuevo'), ('recompra', 'Recompra')]
PERFILES = [('mototaxista', 'Mototaxista'), ('otro', 'Otro')]

ESTADOS_CUENTA_ACTIVOS = ('aprobado', 'en_curso')


# Partes de apellidos compuestos que no identifican a nadie («De la Cruz»).
PALABRAS_VACIAS = {'de', 'del', 'la', 'las', 'los', 'el', 'y'}
# Parecido mínimo entre dos palabras: tolera errores de escritura («Gonzales» / «González»).
PARECIDO_PALABRA = 0.8
# Parte de las palabras del nombre más corto que debe coincidir (3 de 4, 2 de 2…).
PARECIDO_NOMBRE = 0.75


def _palabras_nombre(nombre):
    """Palabras del nombre en minúsculas y sin tildes, para comparar personas."""
    texto = unicodedata.normalize('NFKD', nombre or '').encode('ascii', 'ignore').decode('ascii').lower()
    return {p for p in re.findall(r'[a-z]+', texto) if len(p) > 1 and p not in PALABRAS_VACIAS}


def _palabra_parecida(a, b):
    return a == b or (abs(len(a) - len(b)) <= 2 and
                      difflib.SequenceMatcher(None, a, b).ratio() >= PARECIDO_PALABRA)


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    # ------------------------------------------------------------------ prospecto
    adt_documento = fields.Char(
        string='DNI / CE', index=True, tracking=True,
        help='DNI (8 dígitos) o Carnet de Extranjería (9 a 12). Sirve para detectar duplicados, '
             'buscar Sentinel y registrar al cliente.')
    adt_tipo_documento = fields.Selection(
        [('dni', 'DNI'), ('ce', 'Carnet de Extranjería')], string='Tipo de documento',
        compute='_compute_adt_tipo_documento', store=True)
    adt_nombres = fields.Char(string='Nombres')
    adt_apellido_paterno = fields.Char(string='Apellido paterno')
    adt_apellido_materno = fields.Char(string='Apellido materno')
    adt_celular = fields.Char(
        string='Celular (normalizado)', compute='_compute_adt_celular', store=True, index=True,
        help='Solo dígitos, sin +51. Se usa para encontrar al mismo prospecto en WhatsApp o web.')
    adt_canal = fields.Selection(CANALES, string='Canal', tracking=True, index=True)
    adt_referido_por_id = fields.Many2one('res.partner', string='Referido por')
    adt_tipo_oportunidad = fields.Selection(
        TIPOS_OPORTUNIDAD, string='Tipo', default='nueva', required=True, tracking=True)
    adt_perfil = fields.Selection(PERFILES, string='Perfil')
    adt_vehiculo_id = fields.Many2one('financing.vehicle', string='Moto de interés', tracking=True)
    adt_inicial_disponible = fields.Monetary(
        string='Inicial disponible', currency_field='company_currency')
    adt_ingreso_estimado = fields.Monetary(
        string='Ingreso mensual estimado', currency_field='company_currency')

    # ------------------------------------------------------------------ enlaces
    adt_simulacion_ids = fields.One2many('financing.simulation', 'lead_id', string='Simulaciones')
    adt_simulacion_count = fields.Integer(compute='_compute_adt_enlaces', string='N° simulaciones')
    adt_expediente_ids = fields.One2many('adt.expediente', 'lead_id', string='Expedientes')
    adt_expediente_id = fields.Many2one(
        'adt.expediente', compute='_compute_adt_enlaces', string='Expediente')
    adt_expediente_estado = fields.Char(compute='_compute_adt_enlaces', string='Estado del expediente')
    adt_cuenta_ids = fields.One2many('adt.comercial.cuentas', 'lead_id', string='Cuentas')
    adt_cuenta_id = fields.Many2one(
        'adt.comercial.cuentas', compute='_compute_adt_enlaces', string='Cuenta comercial')
    adt_cuenta_estado = fields.Char(compute='_compute_adt_enlaces', string='Estado de la cuenta')
    adt_sentinel_id = fields.Many2one(
        'adt.sentinel.report', compute='_compute_adt_sentinel', string='Reporte Sentinel')
    adt_sentinel_estado = fields.Selection(
        [('vigente', 'Vigente'), ('vencido', 'Vencido'), ('sin_reporte', 'Sin reporte')],
        compute='_compute_adt_sentinel', string='Sentinel')
    adt_seguimiento_id = fields.Many2one(
        'adt.cliente.seguimiento', string='Seguimiento de recompra', copy=False, index=True)

    # ------------------------------------------------------------------ avisos
    adt_alerta_cliente = fields.Char(compute='_compute_adt_alerta_cliente', string='Aviso')
    adt_duplicado_id = fields.Many2one(
        'crm.lead', compute='_compute_adt_duplicado', string='Posible duplicado')

    # ------------------------------------------------------------------ canales externos
    adt_ref_externa = fields.Char(
        string='Referencia externa', copy=False, index=True, readonly=True,
        help='Id del lead de Facebook o del primer mensaje de WhatsApp que creó la oportunidad.')
    adt_ip_origen = fields.Char(string='IP de origen', copy=False, readonly=True)

    # ================================================================== computes
    @api.depends('adt_documento')
    def _compute_adt_tipo_documento(self):
        Partner = self.env['res.partner']
        for lead in self:
            lead.adt_tipo_documento = Partner.adt_tipo_documento(lead.adt_documento) or False

    @api.depends('mobile', 'phone')
    def _compute_adt_celular(self):
        for lead in self:
            lead.adt_celular = _telefono(lead.mobile or lead.phone) or False

    @api.depends('adt_simulacion_ids', 'adt_expediente_ids.state', 'adt_cuenta_ids.state')
    def _compute_adt_enlaces(self):
        for lead in self:
            expediente = lead.adt_expediente_ids.sorted('id', reverse=True)[:1]
            cuenta = lead.adt_cuenta_ids.sorted('id', reverse=True)[:1]
            lead.adt_simulacion_count = len(lead.adt_simulacion_ids)
            lead.adt_expediente_id = expediente
            lead.adt_expediente_estado = _etiqueta(expediente, 'state')
            lead.adt_cuenta_id = cuenta
            lead.adt_cuenta_estado = _etiqueta(cuenta, 'state')

    @api.depends('adt_documento')
    def _compute_adt_sentinel(self):
        Sentinel = self.env['adt.sentinel.report'].sudo()
        for lead in self:
            reporte = Sentinel.browse()
            if lead.adt_documento:
                reporte = Sentinel.search([('document_number', '=', lead.adt_documento)],
                                          order='query_date desc, id desc', limit=1)
            lead.adt_sentinel_id = reporte
            lead.adt_sentinel_estado = reporte.state if reporte else 'sin_reporte'

    @api.depends('partner_id')
    def _compute_adt_alerta_cliente(self):
        Cuenta = self.env['adt.comercial.cuentas'].sudo()
        Seguimiento = self.env['adt.cliente.seguimiento'].sudo()
        for lead in self:
            avisos = []
            if lead.partner_id:
                seguimiento = Seguimiento.search([('partner_id', '=', lead.partner_id.id)], limit=1)
                if seguimiento.clasificacion_manual == 'no_prestar':
                    avisos.append(_('Cliente marcado como «No prestar»%s.') % (
                        ': %s' % seguimiento.motivo_manual if seguimiento.motivo_manual else ''))
                cuentas = Cuenta.search([('partner_id', '=', lead.partner_id.id),
                                         ('state', 'in', ESTADOS_CUENTA_ACTIVOS)])
                cuentas -= lead.adt_cuenta_ids
                if cuentas:
                    avisos.append(_('Ya tiene %s: %s.') % (
                        _('un crédito activo') if len(cuentas) == 1 else _('%d créditos activos') % len(cuentas),
                        ', '.join(cuentas.mapped('display_name'))))
            lead.adt_alerta_cliente = ' '.join(avisos) or False

    @api.depends('adt_documento', 'adt_celular')
    def _compute_adt_duplicado(self):
        for lead in self:
            lead.adt_duplicado_id = self._adt_buscar_abierta(
                documento=lead.adt_documento, celular=lead.adt_celular,
                excluir=lead._origin or lead)

    # ================================================================== create / write
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._adt_preparar_vals(vals, nuevo=True)
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) & {'adt_documento', 'adt_nombres', 'adt_apellido_paterno', 'adt_apellido_materno',
                        'adt_canal', 'partner_id'}:
            for lead in self:
                propios = dict(vals)
                lead._adt_preparar_vals(propios, nuevo=False)
                super(CrmLead, lead).write(propios)
            res = True
        else:
            res = super().write(vals)
        if vals.get('stage_id'):
            self._adt_al_ganar()
        return res

    def _adt_preparar_vals(self, vals, nuevo):
        """Normaliza documento, nombre y canal, y enlaza al cliente si ya existe."""
        lead = self[:1]
        Partner = self.env['res.partner'].sudo()

        if 'adt_documento' in vals:
            vals['adt_documento'] = _documento(vals['adt_documento'])
        for campo in ('adt_nombres', 'adt_apellido_paterno', 'adt_apellido_materno'):
            if campo in vals:
                vals[campo] = _texto(vals[campo])

        partner_id = vals.get('partner_id', lead.partner_id.id if lead else False)
        documento = vals.get('adt_documento', lead.adt_documento if lead else False)
        if partner_id and not documento:
            documento = Partner.browse(partner_id).document_number
            if documento:
                vals['adt_documento'] = documento
        if documento and not partner_id and 'partner_id' not in vals:
            existente = Partner._adt_buscar_duplicado(documento)
            if existente and existente.active:
                vals['partner_id'] = existente.id

        partes = [vals.get(c, lead[c] if lead else False)
                  for c in ('adt_nombres', 'adt_apellido_paterno', 'adt_apellido_materno')]
        if any(partes) and (nuevo or {'adt_nombres', 'adt_apellido_paterno', 'adt_apellido_materno'} & set(vals)):
            vals['contact_name'] = ' '.join(p for p in partes if p)

        if vals.get('adt_canal') and not vals.get('source_id'):
            fuente = self.env.ref(FUENTE_CANAL[vals['adt_canal']], raise_if_not_found=False)
            if fuente:
                vals['source_id'] = fuente.id
        if vals.get('adt_canal') == 'recompra':
            vals.setdefault('adt_tipo_oportunidad', 'recompra')

        if nuevo:
            vals.setdefault('type', 'opportunity')
            if not vals.get('name'):
                contacto = vals.get('contact_name') or (
                    Partner.browse(vals['partner_id']).name if vals.get('partner_id') else False)
                moto = self.env['financing.vehicle'].browse(vals['adt_vehiculo_id']).name \
                    if vals.get('adt_vehiculo_id') else _('Moto')
                vals['name'] = '%s — %s' % (contacto or vals.get('mobile') or _('Prospecto'), moto)
        return vals

    @api.onchange('partner_id')
    def _onchange_adt_partner(self):
        if self.partner_id and not self.adt_documento:
            self.adt_documento = self.partner_id.document_number
        if self.partner_id and not self.adt_nombres:
            self.adt_nombres = self.partner_id.nombre_completo
            self.adt_apellido_paterno = self.partner_id.apellido_paterno
            self.adt_apellido_materno = self.partner_id.apellido_materno

    @api.onchange('adt_documento')
    def _onchange_adt_documento(self):
        if not self.adt_documento:
            return
        documento = _documento(self.adt_documento)
        if not self.env['res.partner'].adt_tipo_documento(documento):
            return {'warning': {'title': _('Documento no válido'),
                                'message': _('El DNI tiene 8 dígitos y el Carnet de Extranjería de 9 a 12.')}}
        duplicado = self._adt_buscar_abierta(documento=documento, excluir=self._origin)
        if duplicado:
            return {'warning': {
                'title': _('Prospecto ya registrado'),
                'message': _('Ya hay una oportunidad abierta con este documento: %s (asesora: %s). '
                             'Continúa esa en lugar de crear otra.') % (
                    duplicado.name, duplicado.user_id.name or _('sin asignar'))}}

    # ================================================================== búsqueda
    @api.model
    def _adt_buscar_abierta(self, partner=None, documento=None, celular=None, excluir=None):
        """Oportunidad abierta (ni ganada ni perdida) del mismo cliente, documento o celular."""
        base = [('type', '=', 'opportunity'), ('stage_id.is_won', '=', False)]
        if excluir and excluir.id:
            base.append(('id', '!=', excluir.id))
        criterios = []
        if partner:
            criterios.append([('partner_id', '=', partner.id)])
        if documento:
            criterios.append([('adt_documento', '=', _documento(documento))])
        if celular:
            criterios.append([('adt_celular', '=', _telefono(celular))])
        Lead = self.sudo()
        for criterio in criterios:
            lead = Lead.search(base + criterio, order='create_date desc, id desc', limit=1)
            if lead:
                return lead
        return Lead.browse()

    @api.model
    def _adt_buscar_sin_identificar(self, partner, asesora):
        """Oportunidad abierta de la asesora registrada sin documento ni cliente, con el
        celular de `partner`. Una con otro documento es otra persona, y una de otra asesora
        no se toca aunque comparta el celular."""
        celulares = {c for c in (_telefono(partner.mobile), _telefono(partner.phone))
                     if c and len(re.sub(r'\D', '', c)) >= 9}
        if not celulares or not asesora:
            return self.sudo().browse()
        del_cliente = _palabras_nombre(partner.name)
        return self.sudo().search([
            ('type', '=', 'opportunity'), ('stage_id.is_won', '=', False), ('user_id', '=', asesora.id),
            ('partner_id', '=', False), ('adt_documento', 'in', (False, '')),
            ('adt_celular', 'in', list(celulares)),
        ], order='create_date desc, id desc').filtered(
            # Familiares que comparten el número: sin ninguna palabra parecida es otra persona.
            lambda l: not l.contact_name or any(
                _palabra_parecida(a, b) for a in _palabras_nombre(l.contact_name) for b in del_cliente))[:1]

    def _adt_identificar(self, partner):
        """El prospecto ya dio su documento: toma el cliente, el documento y los nombres
        correctos, que mandan sobre los que se anotaron al registrarlo (también en el título).
        El nombre con que se registró queda en el historial."""
        self.ensure_one()
        anterior = self.contact_name
        vals = {'partner_id': partner.id, 'adt_documento': partner.document_number, 'contact_name': partner.name}
        if partner.nombre_completo:
            # contact_name se arma con las partes (ver _adt_preparar_vals).
            vals.update(adt_nombres=partner.nombre_completo, adt_apellido_paterno=partner.apellido_paterno,
                        adt_apellido_materno=partner.apellido_materno)
        self.write(vals)
        if anterior and anterior != self.contact_name:
            if (self.name or '').startswith('%s — ' % anterior):  # título automático; uno escrito a mano se respeta
                self.name = self.contact_name + self.name[len(anterior):]
            self.message_post(body=_('Identificado como %s (%s). Se había registrado como «%s».') % (
                escape(self.contact_name or ''), escape(partner.document_number or ''), escape(anterior)),
                message_type='notification', subtype_xmlid='mail.mt_note')

    @api.model
    def _adt_buscar_parecidos(self, nombre=None, celular=None, excluir_id=None, limite=5):
        """Oportunidades (abiertas, ganadas o perdidas, de cualquier vendedor) que podrían ser
        la misma persona: mismo celular, o un nombre parecido con al menos dos palabras en
        común. Devuelve [(oportunidad, coincide)], con coincide = 'celular' | 'nombre' | 'ambos';
        primero las del mismo celular, luego las de nombre más parecido y las más recientes."""
        Lead = self.sudo().with_context(active_test=False)
        celular = _telefono(celular)
        por_celular = set()
        if celular and len(re.sub(r'\D', '', celular)) >= 9:
            por_celular = set(Lead.search([('type', '=', 'opportunity'), ('adt_celular', '=', celular)]).ids)

        puntajes = {}
        buscadas = _palabras_nombre(nombre)
        if len(buscadas) >= 2:
            Lead.flush(['type', 'contact_name', 'partner_id'])
            self.env['res.partner'].flush(['name'])
            self.env.cr.execute("""
                SELECT l.id, COALESCE(NULLIF(l.contact_name, ''), p.name)
                  FROM crm_lead l LEFT JOIN res_partner p ON p.id = l.partner_id
                 WHERE l.type = 'opportunity'
                   AND COALESCE(NULLIF(l.contact_name, ''), p.name) IS NOT NULL""")
            nombres = {lead_id: _palabras_nombre(n) for lead_id, n in self.env.cr.fetchall()}
            # Se compara contra cada palabra distinta una sola vez: los nombres se repiten mucho.
            vocabulario = set().union(*nombres.values()) if nombres else set()
            parecidas = {
                b: {v for v in vocabulario if v == b or (
                    abs(len(v) - len(b)) <= 2 and
                    difflib.SequenceMatcher(None, b, v).ratio() >= PARECIDO_PALABRA)}
                for b in buscadas}
            for lead_id, palabras in nombres.items():
                if len(palabras) < 2:
                    continue
                comunes = min(sum(1 for b in buscadas if parecidas[b] & palabras),
                              sum(1 for p in palabras if any(p in parecidas[b] for b in buscadas)))
                puntaje = comunes / min(len(buscadas), len(palabras))
                if comunes >= 2 and puntaje >= PARECIDO_NOMBRE:
                    puntajes[lead_id] = (puntaje, comunes)

        ids = (por_celular | set(puntajes)) - {excluir_id}
        orden = sorted(ids, key=lambda i: (i in por_celular, puntajes.get(i, (0, 0)), i), reverse=True)
        return [(Lead.browse(i), ('ambos' if i in puntajes else 'celular') if i in por_celular else 'nombre')
                for i in orden[:limite]]

    @api.model
    def _adt_etapa(self, clave):
        return self.env['crm.stage'].sudo().search([('adt_clave', '=', clave)], limit=1)

    # ================================================================== automatizaciones
    def adt_avanzar(self, clave, motivo=None):
        """Mueve a la etapa `clave` solo si es posterior a la actual. Devuelve las que se movieron."""
        etapa = self._adt_etapa(clave)
        if not etapa:
            _logger.warning('ADT CRM: no existe la etapa con clave %s', clave)
            return self.browse()
        movidas = self.browse()
        for lead in self.sudo():
            if not lead.active or lead.stage_id.is_won or lead.type != 'opportunity':
                continue
            if lead.stage_id and lead.stage_id.sequence >= etapa.sequence:
                continue
            lead.write({'stage_id': etapa.id})
            lead.message_post(body=_('Pasó a «%s» automáticamente%s.') % (
                etapa.name, ': %s' % motivo if motivo else ''))
            movidas |= lead
        return movidas

    def adt_marcar_perdida(self, motivo_xmlid, nota=None):
        motivo = self.env.ref(motivo_xmlid)
        for lead in self.sudo().filtered(lambda l: l.active and not l.stage_id.is_won):
            lead.action_set_lost(lost_reason=motivo.id)
            lead.message_post(body=_('Marcada como perdida automáticamente: %s.%s') % (
                motivo.name, ' %s' % nota if nota else ''))

    def _adt_al_ganar(self):
        """Una recompra ganada cierra el seguimiento del cliente."""
        for lead in self.sudo().filtered(lambda l: l.stage_id.is_won and l.adt_seguimiento_id):
            if lead.adt_seguimiento_id.estado != 'nuevo_prestamo':
                lead.adt_seguimiento_id.write({'estado': 'nuevo_prestamo'})

    # ================================================================== entradas externas
    @api.model
    def adt_registrar_entrante(self, datos, canal, ref=None, ip=None):
        """Registra un contacto que llega por un canal (web, Facebook, WhatsApp, app).

        Si ya hay una oportunidad abierta del mismo documento o celular, no se duplica:
        se deja el mensaje en su historial. Devuelve (oportunidad, creada).
        `datos`: nombre, nombres, apellido_paterno, apellido_materno, celular, email,
        documento, vehiculo_id, mensaje, user_id, utm_campaign, utm_medium.
        """
        Lead = self.sudo()
        if ref:
            previa = Lead.with_context(active_test=False).search([('adt_ref_externa', '=', ref)], limit=1)
            if previa:
                return previa, False

        celular = _telefono(datos.get('celular'))
        documento = _documento(datos.get('documento'))
        mensaje = _texto(datos.get('mensaje'))
        existente = self._adt_buscar_abierta(documento=documento, celular=celular)
        if existente:
            cuerpo = _('Nuevo contacto por %s.') % dict(CANALES).get(canal, canal)
            if mensaje:
                cuerpo += '<br/>' + _escape(mensaje)
            existente.message_post(body=cuerpo)
            if existente.user_id and canal == 'whatsapp':
                existente._adt_programar('adt_crm.actividad_responder', existente.user_id,
                                         _('Responder WhatsApp'))
            return existente, False

        ICP = self.env['ir.config_parameter'].sudo()
        equipo_id = int(ICP.get_param('adt_crm.equipo_entrante_id') or 0)
        vals = {
            'adt_canal': canal,
            'adt_documento': documento or False,
            'adt_nombres': datos.get('nombres') or False,
            'adt_apellido_paterno': datos.get('apellido_paterno') or False,
            'adt_apellido_materno': datos.get('apellido_materno') or False,
            'contact_name': _texto(datos.get('nombre')) or False,
            'mobile': celular or False,
            'email_from': _texto(datos.get('email')) or False,
            'adt_vehiculo_id': datos.get('vehiculo_id') or False,
            'description': mensaje or False,
            'adt_ref_externa': ref or False,
            'adt_ip_origen': ip or False,
            'user_id': datos.get('user_id') or False,
        }
        if equipo_id and not datos.get('user_id'):
            vals['team_id'] = equipo_id
        for campo, modelo in (('utm_campaign', 'utm.campaign'), ('utm_medium', 'utm.medium')):
            nombre = _texto(datos.get(campo))
            if nombre:
                registro = self.env[modelo].sudo().search([('name', '=', nombre)], limit=1) \
                    or self.env[modelo].sudo().create({'name': nombre})
                vals[campo.replace('utm_', '') + '_id'] = registro.id
        lead = Lead.create(vals)
        return lead, True

    def _adt_programar(self, xmlid_tipo, usuario, resumen, nota=None):
        """Programa una actividad para hoy, si no hay ya una del mismo tipo pendiente."""
        tipo = self.env.ref(xmlid_tipo)
        # mail_activity_quick_update: sin correo de "te asignaron una actividad" por cada alerta.
        for lead in self.sudo().with_context(mail_activity_quick_update=True):
            if lead.activity_ids.filtered(lambda a: a.activity_type_id == tipo):
                continue
            lead.activity_schedule(xmlid_tipo, date_deadline=fields.Date.context_today(lead),
                                   summary=resumen, note=nota or '', user_id=usuario.id)

    # ================================================================== cron
    @api.model
    def _adt_parametros(self):
        ICP = self.env['ir.config_parameter'].sudo()
        return {
            'dias_sin_contacto': int(ICP.get_param('adt_crm.dias_sin_contacto') or 1),
            'dias_estancado': int(ICP.get_param('adt_crm.dias_estancado') or 7),
        }

    @api.model
    def _adt_dominio_sin_contactar(self):
        limite = fields.Datetime.now() - timedelta(days=self._adt_parametros()['dias_sin_contacto'])
        return [('type', '=', 'opportunity'), ('active', '=', True), ('stage_id.is_won', '=', False),
                ('stage_id.adt_clave', '=', 'nuevo'), ('create_date', '<=', limite),
                ('activity_ids', '=', False)]

    @api.model
    def _adt_dominio_estancadas(self):
        limite = fields.Datetime.now() - timedelta(days=self._adt_parametros()['dias_estancado'])
        return [('type', '=', 'opportunity'), ('active', '=', True), ('stage_id.is_won', '=', False),
                ('stage_id.adt_clave', 'not in', ('nuevo', 'ganado')),
                ('date_last_stage_update', '<=', limite), ('activity_ids', '=', False)]

    @api.model
    def _adt_cron_seguimiento(self):
        """Diario: prospectos sin contactar y oportunidades sin movimiento ni próxima acción."""
        params = self._adt_parametros()
        Lead = self.sudo()
        for lead in Lead.search(self._adt_dominio_sin_contactar()):
            responsable = lead.user_id or lead.team_id.user_id
            if responsable:
                lead._adt_programar('adt_crm.actividad_llamar', responsable, _('Prospecto sin contactar'),
                                    _('Lleva más de %d día(s) sin contacto.') % params['dias_sin_contacto'])
        for lead in Lead.search(self._adt_dominio_estancadas()):
            responsable = lead.team_id.user_id or lead.user_id
            if responsable:
                lead._adt_programar('adt_crm.actividad_revisar', responsable, _('Oportunidad sin movimiento'),
                                    _('Más de %d días en «%s» y sin próxima acción.') % (
                                        lead.stage_id._adt_tiempo_maximo(), lead.stage_id.name))

    # ================================================================== botones
    def action_adt_simular(self):
        self.ensure_one()
        contexto = {
            'default_lead_id': self.id,
            'default_partner_id': self.partner_id.id,
        }
        if self.adt_vehiculo_id:
            contexto['default_vehicle_id'] = self.adt_vehiculo_id.id
        accion = self.env['ir.actions.act_window']._for_xml_id(
            'adt_simulador_prospecto_financiamiento.action_financing_simulation_wizard')
        accion['context'] = contexto
        accion['target'] = 'new'
        return accion

    def action_adt_consultar_documento(self):
        """Completa los nombres con RENIEC / Migraciones (json.pe, con caché de 30 días)."""
        self.ensure_one()
        if not self.adt_documento:
            raise UserError(_('Ingresa el DNI o Carnet de Extranjería.'))
        res = self.env['res.partner'].adt_consultar_documento(self.adt_documento)
        if res['estado'] in ('invalido', 'no_encontrado', 'error'):
            raise UserError(res['mensaje'])
        vals = {'adt_nombres': res['nombres'], 'adt_apellido_paterno': res['apellido_paterno'],
                'adt_apellido_materno': res['apellido_materno']}
        if res['estado'] == 'existente' and res.get('cliente_existente'):
            vals['partner_id'] = res['cliente_existente']['id']
        self.write({k: v for k, v in vals.items() if v})
        return _notificacion(res['mensaje'])

    def action_adt_crear_cliente(self):
        """Registra al prospecto como cliente con las reglas de adt_clientes_extension."""
        self.ensure_one()
        if self.partner_id:
            return _notificacion(_('La oportunidad ya tiene cliente: %s.') % self.partner_id.name)
        datos = {
            'document_number': self.adt_documento,
            'nombre_completo': self.adt_nombres,
            'apellido_paterno': self.adt_apellido_paterno,
            'apellido_materno': self.adt_apellido_materno,
            'mobile': self.mobile or self.phone,
            'email': self.email_from,
        }
        try:
            partner = self.env['res.partner'].adt_guardar_cliente(datos, usuario=self.env.user)
        except ClienteInvalido as e:
            duplicado = [x for x in e.errores if x.get('code') == 'DOCUMENTO_DUPLICADO']
            if not duplicado:
                raise UserError('\n'.join(x['message'] for x in e.errores))
            partner = self.env['res.partner'].browse(duplicado[0]['partner_id'])
        self.partner_id = partner
        return _notificacion(_('Cliente %s enlazado a la oportunidad.') % partner.name)

    def action_adt_abrir_expediente(self):
        self.ensure_one()
        if self.adt_expediente_id:
            return _abrir(self.adt_expediente_id)
        if not self.partner_id:
            raise UserError(_('Primero registra al cliente (botón «Crear cliente»).'))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'adt.expediente',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_cliente_id': self.partner_id.id,
                'default_asesora_id': (self.user_id or self.env.user).id,
                'default_lead_id': self.id,
            },
        }

    def action_adt_ver_simulaciones(self):
        self.ensure_one()
        accion = self.env['ir.actions.act_window']._for_xml_id(
            'adt_simulador_prospecto_financiamiento.action_financing_simulation')
        accion.update(domain=[('lead_id', '=', self.id)], context={'create': False})
        return accion

    def action_adt_ver_sentinel(self):
        self.ensure_one()
        if not self.adt_sentinel_id:
            raise UserError(_('No hay reporte Sentinel para este documento.'))
        return _abrir(self.adt_sentinel_id)

    def action_adt_ver_cuenta(self):
        self.ensure_one()
        return _abrir(self.adt_cuenta_id)

    # ================================================================== API
    def adt_api_dict(self, detalle=False):
        """Representación de la oportunidad para la app de asesoras."""
        self.ensure_one()
        datos = {
            'id': self.id,
            'nombre': self.name,
            'contacto': self.contact_name or self.partner_id.name or False,
            'documento': self.adt_documento,
            'celular': self.adt_celular,
            'canal': self.adt_canal,
            'tipo': self.adt_tipo_oportunidad,
            'etapa': {'id': self.stage_id.id, 'clave': self.stage_id.adt_clave, 'nombre': self.stage_id.name},
            'estado': 'ganada' if self.stage_id.is_won else ('perdida' if not self.active else 'abierta'),
            'vehiculo': {'id': self.adt_vehiculo_id.id, 'nombre': self.adt_vehiculo_id.name}
            if self.adt_vehiculo_id else None,
            'monto': self.expected_revenue,
            'asesora': {'id': self.user_id.id, 'nombre': self.user_id.name} if self.user_id else None,
            'cliente_id': self.partner_id.id,
            'expediente_id': self.adt_expediente_id.id,
            'expediente_estado': self.adt_expediente_estado,
            'proxima_actividad': {
                'fecha': fields.Date.to_string(self.activity_date_deadline),
                'resumen': self.activity_summary or self.activity_type_id.name,
            } if self.activity_date_deadline else None,
            'actualizado': fields.Datetime.to_string(self.write_date),
        }
        if detalle:
            mensajes = self.message_ids.filtered(lambda m: m.message_type in ('comment', 'notification'))
            recientes = mensajes[:30]
            # Los cambios de vendedor van siempre, aunque sean más antiguos.
            cambio_vendedor = self.env.ref('adt_crm.mt_cambio_vendedor', raise_if_not_found=False)
            datos.update({
                'nombres': self.adt_nombres,
                'apellido_paterno': self.adt_apellido_paterno,
                'apellido_materno': self.adt_apellido_materno,
                'email': self.email_from,
                'perfil': self.adt_perfil,
                'inicial_disponible': self.adt_inicial_disponible,
                'ingreso_estimado': self.adt_ingreso_estimado,
                'referido_por': self.adt_referido_por_id.name,
                'notas': self.description,
                'alerta': self.adt_alerta_cliente,
                'motivo_perdida': self.lost_reason.name,
                'sentinel': {
                    'estado': self.adt_sentinel_estado,
                    'fecha': fields.Date.to_string(self.adt_sentinel_id.query_date),
                },
                'cuenta': {'id': self.adt_cuenta_id.id, 'nombre': self.adt_cuenta_id.display_name,
                           'estado': self.adt_cuenta_estado} if self.adt_cuenta_id else None,
                'simulaciones': [{
                    'id': s.id, 'nombre': s.name, 'vehiculo': s.vehicle_id.name,
                    'cuota_inicial': s.cuota_inicial, 'plazo_meses': s.plazo_meses,
                    'frecuencia': s.frecuencia, 'cuota_mensual': s.cuota_mensual,
                    'cuota_semanal': s.cuota_semanal, 'cuota_diaria': s.cuota_diaria,
                    'fecha': fields.Datetime.to_string(s.fecha),
                } for s in self.adt_simulacion_ids.sorted('id', reverse=True)],
                'actividades': [{
                    'id': a.id, 'tipo': a.activity_type_id.name, 'resumen': a.summary,
                    'fecha': fields.Date.to_string(a.date_deadline), 'nota': a.note,
                    'estado': a.state, 'responsable': a.user_id.name,
                    'del_vendedor': a.user_id == self.user_id,
                    # Quién se la encargó (None si la agendó el vendedor o el sistema).
                    'encargada_por': a.create_uid.name
                    if not a.automated and a.create_uid != a.user_id else None,
                } for a in self.activity_ids.sorted('date_deadline')],
                'historial': [{
                    'fecha': fields.Datetime.to_string(m.date), 'autor': m.author_id.name,
                    'tipo': 'vendedor' if m.subtype_id == cambio_vendedor
                    else ('nota' if m.message_type == 'comment' else 'sistema'),
                    'texto': m.body, 'cambios': [
                        {'campo': t.field_desc, 'antes': t.old_value_char, 'despues': t.new_value_char}
                        for t in m.tracking_value_ids],
                } for m in mensajes if m in recientes or m.subtype_id == cambio_vendedor],
            })
        return datos


def _etiqueta(registro, campo):
    if not registro or not registro[campo]:
        return False
    return dict(registro._fields[campo]._description_selection(registro.env)).get(registro[campo])


def _escape(texto):
    from markupsafe import escape
    return str(escape(texto))


def _notificacion(mensaje, tipo='success'):
    return {
        'type': 'ir.actions.client',
        'tag': 'display_notification',
        'params': {'message': mensaje, 'type': tipo, 'sticky': False,
                   'next': {'type': 'ir.actions.act_window_close'}},
    }


def _abrir(registro):
    return {
        'type': 'ir.actions.act_window',
        'res_model': registro._name,
        'res_id': registro.id,
        'view_mode': 'form',
        'target': 'current',
    }
