# -*- coding: utf-8 -*-
"""CRM comercial (acción JS: adt_flota_360_crm).

Pantalla de Flota 360 sobre las oportunidades de adt_crm (crm.lead):

* Indicadores del embudo (abiertas, monto, nuevas, ganadas, conversión, sin contactar,
  estancadas, actividades vencidas).
* Tablero por etapa (Nuevo → … → Aprobado) con arrastrar y soltar, o lista paginada;
  además las vistas Ganadas y Perdidas.
* Ficha de la oportunidad: datos del prospecto, simulaciones, expediente, Sentinel y cuenta,
  actividades (programar y marcar hechas) y bitácora.

La lógica (automatizaciones, deduplicación, creación del cliente) es de adt_crm; aquí solo se
arma lo que pinta la pantalla. Como el resto de Flota 360, si adt_crm no está instalado la
pantalla lo indica y no falla. Las búsquedas usan el entorno del usuario, así que una asesora
solo ve lo que las reglas del CRM le permiten.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.osv import expression
from odoo.tools import html2plaintext

POR_COLUMNA = 40
POR_PAGINA = 60
GRUPO_TODOS = 'sales_team.group_sale_salesman_all_leads'
GRUPO_VENDEDOR = 'sales_team.group_sale_salesman'
# Etapas que se pueden elegir a mano; «Ganado» lo pone la cuenta comercial al pasar a «en curso».
CAMPOS_PROSPECTO = {
    'documento': 'adt_documento',
    'nombres': 'adt_nombres',
    'apellido_paterno': 'adt_apellido_paterno',
    'apellido_materno': 'adt_apellido_materno',
    'celular': 'mobile',
    'email': 'email_from',
    'canal': 'adt_canal',
    'tipo': 'adt_tipo_oportunidad',
    'perfil': 'adt_perfil',
    'vehiculo_id': 'adt_vehiculo_id',
    'inicial': 'adt_inicial_disponible',
    'ingreso': 'adt_ingreso_estimado',
    'user_id': 'user_id',
    'notas': 'description',
}
CAMPOS_ENTEROS = ('vehiculo_id', 'user_id')
CAMPOS_MONTO = ('inicial', 'ingreso')
TIPOS_NOTA = {
    'nota': ('fa-sticky-note-o', 'Nota'),
    'llamada': ('fa-phone', 'Llamada'),
    'whatsapp': ('fa-whatsapp', 'WhatsApp'),
    'visita': ('fa-map-marker', 'Visita'),
}


class AdtFlota360Crm(models.AbstractModel):
    _inherit = 'adt.flota360'

    # ------------------------------------------------------------------ utilidades

    def _crm_disponible(self):
        return self._modelo('crm.lead', 'adt_canal', 'adt_documento') is not None \
            and 'adt_clave' in self.env['crm.stage']._fields

    def _crm_lead_model(self):
        if not self._crm_disponible():
            raise UserError(_('El CRM comercial (adt_crm) no está instalado o no tienes acceso a las oportunidades.'))
        return self.env['crm.lead']

    def _crm_lead(self, lead_id, abiertas=False):
        Lead = self._crm_lead_model().with_context(active_test=False)
        lead = Lead.search([('id', '=', int(lead_id or 0)), ('type', '=', 'opportunity')], limit=1)
        if not lead:
            raise UserError(_('La oportunidad ya no existe o no tienes acceso.'))
        if abiertas and (not lead.active or lead.stage_id.is_won):
            raise UserError(_('La oportunidad ya está cerrada (ganada o perdida).'))
        return lead

    def _crm_etapas(self):
        return self.env['crm.stage'].search([('adt_clave', '!=', False)], order='sequence, id')

    def _crm_seleccion(self, campo):
        Lead = self.env['crm.lead']
        return [[k, v] for k, v in Lead._fields[campo]._description_selection(self.env)]

    def _crm_dominio(self, vista, busqueda='', asesora=None, canal=None, filtro=None):
        Lead = self.env['crm.lead']
        dominio = [('type', '=', 'opportunity')]
        if vista == 'perdidas':
            dominio += [('active', '=', False)]
        elif vista == 'ganadas':
            dominio += [('active', '=', True), ('stage_id.is_won', '=', True)]
        else:
            dominio += [('active', '=', True), ('stage_id.is_won', '=', False)]
            if vista not in (None, '', 'abiertas'):
                dominio += [('stage_id.adt_clave', '=', vista)]
        if asesora == 'yo':
            dominio += [('user_id', '=', self.env.uid)]
        elif asesora == 'ninguna':
            dominio += [('user_id', '=', False)]
        elif asesora:
            dominio += [('user_id', '=', int(asesora))]
        if canal:
            dominio += [('adt_canal', '=', canal)]
        if filtro == 'sin_contactar':
            dominio = expression.AND([dominio, Lead._adt_dominio_sin_contactar()])
        elif filtro == 'estancadas':
            dominio = expression.AND([dominio, Lead._adt_dominio_estancadas()])
        elif filtro == 'vencidas':
            dominio += [('activity_ids.date_deadline', '<', fields.Date.context_today(self))]
        elif filtro == 'sin_actividad':
            dominio += [('activity_ids', '=', False)]
        elif filtro == 'recompra':
            dominio += [('adt_tipo_oportunidad', '=', 'recompra')]
        for palabra in (busqueda or '').split():
            dominio = expression.AND([dominio, [
                '|', '|', '|', '|', '|',
                ('name', 'ilike', palabra),
                ('contact_name', 'ilike', palabra),
                ('partner_id.name', 'ilike', palabra),
                ('adt_documento', 'ilike', palabra),
                ('adt_celular', 'ilike', palabra),
                ('adt_vehiculo_id.name', 'ilike', palabra),
            ]])
        return dominio

    def _crm_alertas(self, lead, hoy, params):
        alertas = []
        if not lead.active or lead.stage_id.is_won:
            return alertas
        if lead.adt_alerta_cliente:
            alertas.append({'nivel': 'critico', 'texto': _('Cliente con crédito o «No prestar»')})
        vencida = lead.activity_ids.filtered(lambda a: a.date_deadline < hoy)
        if vencida:
            alertas.append({'nivel': 'critico', 'texto': _('Actividad vencida')})
        elif not lead.activity_ids:
            limite_contacto = fields.Datetime.now() - timedelta(days=params['dias_sin_contacto'])
            limite_estancada = fields.Datetime.now() - timedelta(days=params['dias_estancado'])
            if lead.stage_id.adt_clave == 'nuevo' and lead.create_date <= limite_contacto:
                alertas.append({'nivel': 'atencion', 'texto': _('Sin contactar')})
            elif lead.date_last_stage_update and lead.date_last_stage_update <= limite_estancada:
                alertas.append({'nivel': 'atencion', 'texto': _('Estancada')})
            else:
                alertas.append({'nivel': 'neutral', 'texto': _('Sin próxima acción')})
        if lead.adt_sentinel_estado == 'vencido' and lead.stage_id.adt_clave in ('evaluacion', 'expediente'):
            alertas.append({'nivel': 'atencion', 'texto': _('Sentinel vencido')})
        return alertas

    def _crm_tarjeta(self, lead, hoy, params, canales, tipos):
        actividad = lead.activity_ids.sorted('date_deadline')[:1]
        dias_etapa = (fields.Datetime.now() - lead.date_last_stage_update).days \
            if lead.date_last_stage_update else 0
        return {
            'id': lead.id,
            'nombre': lead.name or '',
            'cliente': lead.partner_id.name or lead.contact_name or lead.name or '',
            'documento': lead.adt_documento or '',
            'telefono': lead.adt_celular or lead.mobile or lead.phone or '',
            'canal': lead.adt_canal or '',
            'canal_texto': canales.get(lead.adt_canal, ''),
            'tipo': lead.adt_tipo_oportunidad or 'nueva',
            'tipo_texto': tipos.get(lead.adt_tipo_oportunidad, ''),
            'moto': lead.adt_vehiculo_id.name or '',
            'monto': lead.expected_revenue or 0.0,
            'etapa': lead.stage_id.adt_clave or '',
            'etapa_texto': lead.stage_id.name or '',
            'asesora': lead.user_id.name or '',
            'asesora_id': lead.user_id.id or False,
            'sentinel': lead.adt_sentinel_estado or 'sin_reporte',
            'expediente': lead.adt_expediente_estado or '',
            'prioridad': lead.priority or '0',
            'dias_etapa': dias_etapa,
            'creado': fields.Datetime.to_string(lead.create_date),
            'cerrado': fields.Datetime.to_string(lead.date_closed) if lead.date_closed else '',
            'motivo_perdida': lead.lost_reason.name or '',
            'perdida': not lead.active,
            'actividad': {
                'fecha': fields.Date.to_string(actividad.date_deadline),
                'resumen': actividad.summary or actividad.activity_type_id.name or '',
                'icono': actividad.activity_type_id.icon or 'fa-tasks',
                'vencida': actividad.date_deadline < hoy,
                'hoy': actividad.date_deadline == hoy,
            } if actividad else None,
            'alertas': self._crm_alertas(lead, hoy, params),
        }

    # ------------------------------------------------------------------ tablero

    @api.model
    def crm_tablero(self, vista='abiertas', modo='tablero', busqueda='', asesora=None, canal=None,
                    filtro=None, offset=0):
        if not self._crm_disponible():
            return {'instalado': False}
        Lead = self.env['crm.lead'].with_context(active_test=False)
        hoy = fields.Date.context_today(self)
        params = Lead._adt_parametros()
        canales = dict(self._crm_seleccion('adt_canal'))
        tipos = dict(self._crm_seleccion('adt_tipo_oportunidad'))
        etapas = self._crm_etapas()
        abiertas_etapas = etapas.filtered(lambda s: not s.is_won)
        tarjeta = lambda l: self._crm_tarjeta(l, hoy, params, canales, tipos)  # noqa: E731

        # Conteos por etapa con los mismos filtros (sin el de etapa), para la barra de etapas.
        base = self._crm_dominio('abiertas', busqueda, asesora, canal, filtro)
        grupos = Lead.read_group(base, ['stage_id', 'expected_revenue'], ['stage_id'], lazy=False)
        por_etapa = {g['stage_id'][0]: {'n': g['__count'], 'monto': g['expected_revenue'] or 0.0}
                     for g in grupos if g['stage_id']}
        conteos = {
            'abiertas': sum(v['n'] for v in por_etapa.values()),
            'ganadas': Lead.search_count(self._crm_dominio('ganadas', busqueda, asesora, canal)),
            'perdidas': Lead.search_count(self._crm_dominio('perdidas', busqueda, asesora, canal)),
        }

        res = {
            'instalado': True,
            'vista': vista,
            'modo': modo,
            'uid': self.env.uid,
            've_todo': self.env.user.has_group(GRUPO_TODOS),
            'puede_editar': Lead.check_access_rights('write', raise_exception=False),
            'puede_crear': Lead.check_access_rights('create', raise_exception=False),
            'etapas': [{
                'id': s.id, 'clave': s.adt_clave, 'nombre': s.name, 'ganada': s.is_won,
                'n': por_etapa.get(s.id, {}).get('n', 0),
                'monto': por_etapa.get(s.id, {}).get('monto', 0.0),
            } for s in etapas],
            'conteos': conteos,
            'canales': [[k, v] for k, v in canales.items()],
            'filtros_n': {
                'sin_contactar': Lead.search_count(expression.AND([base, Lead._adt_dominio_sin_contactar()]))
                if filtro != 'sin_contactar' else None,
            },
        }

        if modo == 'tablero' and vista in (None, '', 'abiertas'):
            columnas = []
            for s in abiertas_etapas:
                dominio = base + [('stage_id', '=', s.id)]
                leads = Lead.search(dominio, order='priority desc, date_last_stage_update asc, id desc',
                                    limit=POR_COLUMNA)
                n = por_etapa.get(s.id, {}).get('n', 0)
                columnas.append({
                    'clave': s.adt_clave, 'nombre': s.name, 'n': n,
                    'monto': por_etapa.get(s.id, {}).get('monto', 0.0),
                    'items': [tarjeta(l) for l in leads], 'hay_mas': n > len(leads),
                })
            res['columnas'] = columnas
            res['total'] = conteos['abiertas']
        else:
            dominio = self._crm_dominio(vista, busqueda, asesora, canal, filtro)
            orden = 'date_closed desc, id desc' if vista in ('ganadas', 'perdidas') else 'write_date desc, id desc'
            leads = Lead.search(dominio, order=orden, offset=int(offset or 0), limit=POR_PAGINA)
            total = Lead.search_count(dominio)
            res.update({
                'items': [tarjeta(l) for l in leads],
                'total': total,
                'hay_mas': int(offset or 0) + len(leads) < total,
            })
        return res

    @api.model
    def crm_indicadores(self, asesora=None):
        """KPIs del embudo (adt.crm.dashboard); `asesora`: 'yo' o un id para ver solo lo suyo."""
        if not self._crm_disponible():
            return {}
        user_id = self.env.uid if asesora == 'yo' else (int(asesora) if asesora and asesora != 'ninguna' else None)
        return self.env['adt.crm.dashboard'].get_dashboard_data(user_id=user_id)

    @api.model
    def crm_catalogos(self):
        """Listas para los formularios: asesoras, motos, canales, motivos, tipos de actividad."""
        self._crm_lead_model()
        grupo = self.env.ref(GRUPO_VENDEDOR, raise_if_not_found=False)
        usuarios = grupo.users.filtered(lambda u: u.active and not u.share) if grupo else self.env['res.users']
        tipos_act = self.env['mail.activity.type'].search(
            ['|', ('res_model', '=', False), ('res_model', '=', 'crm.lead')], order='sequence, id')
        # Primero las de ADT (Llamar, Enviar simulación…), luego las genéricas de Odoo.
        tipos_act = tipos_act.sorted(lambda t: (t.res_model != 'crm.lead', t.sequence, t.id))
        return {
            'usuarios': [{'id': u.id, 'nombre': u.name} for u in usuarios.sorted('name')],
            'vehiculos': [{'id': v.id, 'nombre': v.name}
                          for v in self.env['financing.vehicle'].search([], order='name')],
            'canales': self._crm_seleccion('adt_canal'),
            'tipos': self._crm_seleccion('adt_tipo_oportunidad'),
            'perfiles': self._crm_seleccion('adt_perfil'),
            'motivos': [{'id': m.id, 'nombre': m.name}
                        for m in self.env['crm.lost.reason'].search([], order='id')],
            'tipos_actividad': [{'id': t.id, 'nombre': t.name, 'icono': t.icon or 'fa-tasks',
                                 'dias': t.delay_count if t.delay_unit == 'days' else 0}
                                for t in tipos_act],
            'etapas': [{'clave': s.adt_clave, 'nombre': s.name, 'ganada': s.is_won} for s in self._crm_etapas()],
            'uid': self.env.uid,
        }

    # ------------------------------------------------------------------ ficha

    @api.model
    def crm_detalle(self, lead_id):
        lead = self._crm_lead(lead_id)
        hoy = fields.Date.context_today(self)
        params = lead._adt_parametros()
        canales = dict(self._crm_seleccion('adt_canal'))
        tipos = dict(self._crm_seleccion('adt_tipo_oportunidad'))
        d = self._crm_tarjeta(lead, hoy, params, canales, tipos)
        # Acceso ya verificado en _crm_lead; sudo porque el historial de cambios de mail.message
        # (tracking_value_ids) en Odoo 15 solo lo lee un administrador.
        api_dict = lead.sudo().adt_api_dict(detalle=True)
        estado = api_dict['estado']
        duplicado = lead.adt_duplicado_id if lead.active and not lead.stage_id.is_won else lead.browse()
        expediente = lead.adt_expediente_id
        d.update({
            'estado': estado,
            'ganada': lead.stage_id.is_won,
            'prospecto': {
                'documento': lead.adt_documento or '',
                'tipo_documento': dict(lead._fields['adt_tipo_documento']._description_selection(self.env)).get(
                    lead.adt_tipo_documento, ''),
                'nombres': lead.adt_nombres or '',
                'apellido_paterno': lead.adt_apellido_paterno or '',
                'apellido_materno': lead.adt_apellido_materno or '',
                'celular': lead.mobile or lead.phone or '',
                'email': lead.email_from or '',
                'canal': lead.adt_canal or '',
                'tipo': lead.adt_tipo_oportunidad or 'nueva',
                'perfil': lead.adt_perfil or '',
                'vehiculo_id': lead.adt_vehiculo_id.id or False,
                'inicial': lead.adt_inicial_disponible or 0.0,
                'ingreso': lead.adt_ingreso_estimado or 0.0,
                'user_id': lead.user_id.id or False,
                'notas': lead.description and html2plaintext(lead.description) or '',
            },
            'cliente_id': lead.partner_id.id or False,
            'cliente_nombre': lead.partner_id.name or '',
            'referido_por': lead.adt_referido_por_id.name or '',
            'alerta_cliente': lead.adt_alerta_cliente or '',
            'duplicado': {'id': duplicado.id, 'nombre': duplicado.name,
                          'asesora': duplicado.user_id.name or ''} if duplicado else None,
            'origen': {
                'fuente': lead.source_id.name or '',
                'campana': lead.campaign_id.name or '',
                'medio': lead.medium_id.name or '',
                'ref': lead.adt_ref_externa or '',
            },
            'proceso': {
                'simulaciones': api_dict['simulaciones'],
                'sentinel': {'id': lead.adt_sentinel_id.id or False, 'estado': lead.adt_sentinel_estado,
                             'fecha': fields.Date.to_string(lead.adt_sentinel_id.query_date)
                             if lead.adt_sentinel_id else ''},
                'expediente': {'id': expediente.id, 'nombre': expediente.display_name,
                               'estado': lead.adt_expediente_estado or ''} if expediente else None,
                'cuenta': api_dict['cuenta'],
            },
            'actividades': [{
                'id': a.id, 'tipo': a.activity_type_id.name or '', 'icono': a.activity_type_id.icon or 'fa-tasks',
                'resumen': a.summary or '', 'nota': a.note and html2plaintext(a.note) or '',
                'fecha': fields.Date.to_string(a.date_deadline), 'responsable': a.user_id.name or '',
                'vencida': a.date_deadline < hoy, 'hoy': a.date_deadline == hoy,
            } for a in lead.activity_ids.sorted('date_deadline')],
            'historial': self._crm_historial(lead),
        })
        return d

    def _crm_historial(self, lead):
        eventos = []
        mensajes = lead.message_ids.filtered(lambda m: m.message_type in ('comment', 'notification'))[:60].sudo()
        for m in mensajes:
            texto = html2plaintext(m.body or '').strip()
            cambios = [{'campo': t.field_desc, 'antes': t.old_value_char or '', 'despues': t.new_value_char or ''}
                       for t in m.tracking_value_ids]
            if not texto and not cambios:
                continue
            tipo = 'sistema'
            if m.message_type == 'comment':
                tipo = 'nota'
                for clave, (_icono, etiqueta) in TIPOS_NOTA.items():
                    if texto.startswith(etiqueta + ':'):
                        tipo = clave
                        break
            elif any(c['campo'] in ('Etapa', 'Stage') for c in cambios):
                tipo = 'etapa'
            eventos.append({
                'id': m.id, 'tipo': tipo, 'fecha': fields.Datetime.to_string(m.date),
                'autor': m.author_id.name or '', 'texto': texto, 'cambios': cambios,
            })
        return eventos

    # ------------------------------------------------------------------ edición

    def _crm_valores(self, valores):
        vals = {}
        for clave, valor in (valores or {}).items():
            campo = CAMPOS_PROSPECTO.get(clave)
            if not campo:
                continue
            if clave in CAMPOS_ENTEROS:
                valor = int(valor) if valor else False
            elif clave in CAMPOS_MONTO:
                try:
                    valor = float(valor or 0)
                except (TypeError, ValueError):
                    raise UserError(_('Monto no válido: %s') % valor)
            elif isinstance(valor, str):
                valor = valor.strip() or False
            vals[campo] = valor
        return vals

    @api.model
    def crm_guardar(self, valores, lead_id=None, forzar=False):
        """Crea o actualiza la oportunidad. Al crear, si ya hay una abierta del mismo documento
        o celular devuelve {'duplicado': …} (salvo `forzar`), como en la app."""
        Lead = self._crm_lead_model()
        vals = self._crm_valores(valores)
        if lead_id:
            lead = self._crm_lead(lead_id)
            lead.write(vals)
            return {'id': lead.id, 'creada': False}
        if not (vals.get('adt_documento') or vals.get('mobile') or vals.get('adt_nombres')):
            raise UserError(_('Indica al menos el documento, el celular o el nombre del prospecto.'))
        if not forzar:
            existente = Lead._adt_buscar_abierta(documento=vals.get('adt_documento'), celular=vals.get('mobile'))
            if existente:
                return {'duplicado': {'id': existente.id, 'nombre': existente.name,
                                      'asesora': existente.user_id.name or '',
                                      'etapa': existente.stage_id.name or ''}}
        vals.setdefault('user_id', self.env.uid)
        vals.setdefault('adt_canal', 'tienda')
        etapa = Lead._adt_etapa('nuevo')
        if etapa:
            vals['stage_id'] = etapa.id
        lead = Lead.create(vals)
        return {'id': lead.id, 'creada': True}

    @api.model
    def crm_mover(self, ids, clave):
        """Cambio de etapa a mano (también hacia atrás). «Ganado» no se elige: lo pone la cuenta."""
        Lead = self._crm_lead_model()
        etapa = Lead._adt_etapa(clave)
        if not etapa:
            raise UserError(_('Etapa no válida.'))
        if etapa.is_won:
            raise UserError(_('La oportunidad se gana sola cuando su cuenta comercial pasa a «en curso».'))
        leads = Lead.search([('id', 'in', [int(i) for i in ids or []]), ('type', '=', 'opportunity'),
                             ('stage_id.is_won', '=', False)])
        leads.filtered(lambda l: l.stage_id != etapa).write({'stage_id': etapa.id})
        return len(leads)

    @api.model
    def crm_asignar(self, ids, user_id):
        leads = self._crm_lead_model().search([('id', 'in', [int(i) for i in ids or []])])
        leads.write({'user_id': int(user_id) if user_id else False})
        return len(leads)

    @api.model
    def crm_prioridad(self, lead_id, prioridad):
        self._crm_lead(lead_id).write({'priority': str(prioridad) if str(prioridad) in ('0', '1', '2', '3') else '0'})
        return True

    @api.model
    def crm_perder(self, ids, motivo_id, nota=None):
        Lead = self._crm_lead_model()
        motivo = self.env['crm.lost.reason'].browse(int(motivo_id or 0)).exists()
        if not motivo:
            raise UserError(_('Elige el motivo de pérdida.'))
        leads = Lead.search([('id', 'in', [int(i) for i in ids or []]), ('stage_id.is_won', '=', False)])
        for lead in leads:
            lead.action_set_lost(lost_reason=motivo.id)
            if nota and nota.strip():
                lead.message_post(body=_('Perdida: %s. %s') % (motivo.name, nota.strip()),
                                  message_type='comment', subtype_xmlid='mail.mt_note')
        return len(leads)

    @api.model
    def crm_reabrir(self, lead_id):
        lead = self._crm_lead(lead_id)
        if lead.active:
            raise UserError(_('La oportunidad no está perdida.'))
        lead.toggle_active()
        return True

    @api.model
    def crm_nota(self, lead_id, texto, tipo='nota'):
        lead = self._crm_lead(lead_id)
        texto = (texto or '').strip()
        if not texto:
            raise UserError(_('Escribe la nota.'))
        if tipo in TIPOS_NOTA and tipo != 'nota':
            texto = '%s: %s' % (TIPOS_NOTA[tipo][1], texto)
        lead.message_post(body=texto, message_type='comment', subtype_xmlid='mail.mt_note')
        return True

    @api.model
    def crm_actividad(self, lead_id, tipo_id, fecha=None, resumen=None, nota=None, user_id=None):
        lead = self._crm_lead(lead_id, abiertas=True)
        tipo = self.env['mail.activity.type'].browse(int(tipo_id or 0)).exists()
        if not tipo:
            raise UserError(_('Elige el tipo de actividad.'))
        self.env['mail.activity'].create({
            'res_model_id': self.env['ir.model']._get_id('crm.lead'),
            'res_id': lead.id,
            'activity_type_id': tipo.id,
            'date_deadline': fields.Date.to_date(fecha) or fields.Date.context_today(self),
            'summary': (resumen or '').strip() or False,
            'note': (nota or '').strip() or False,
            'user_id': int(user_id) if user_id else (lead.user_id.id or self.env.uid),
        })
        return True

    @api.model
    def crm_actividad_hecha(self, actividad_id, comentario=None):
        actividad = self.env['mail.activity'].browse(int(actividad_id or 0)).exists()
        if not actividad or actividad.res_model != 'crm.lead':
            raise UserError(_('La actividad ya no existe.'))
        self._crm_lead(actividad.res_id)
        actividad.action_feedback(feedback=(comentario or '').strip() or False)
        return True

    @api.model
    def crm_accion(self, lead_id, accion):
        """Botones de adt_crm. Devuelve {'accion': dict} para abrir en Odoo o {'mensaje': texto}."""
        lead = self._crm_lead(lead_id)
        metodos = {
            'simular': 'action_adt_simular',
            'consultar': 'action_adt_consultar_documento',
            'crear_cliente': 'action_adt_crear_cliente',
            'expediente': 'action_adt_abrir_expediente',
            'sentinel': 'action_adt_ver_sentinel',
            'simulaciones': 'action_adt_ver_simulaciones',
            'cuenta': 'action_adt_ver_cuenta',
        }
        if accion == 'formulario':
            return {'accion': {'type': 'ir.actions.act_window', 'res_model': 'crm.lead', 'res_id': lead.id,
                               'view_mode': 'form', 'views': [[False, 'form']], 'target': 'current'}}
        if accion == 'cliente':
            if not lead.partner_id:
                raise UserError(_('La oportunidad aún no tiene cliente.'))
            return {'accion': {'type': 'ir.actions.act_window', 'res_model': 'res.partner',
                               'res_id': lead.partner_id.id, 'view_mode': 'form',
                               'views': [[False, 'form']], 'target': 'current'}}
        if accion not in metodos:
            raise UserError(_('Acción no válida.'))
        res = getattr(lead, metodos[accion])()
        if isinstance(res, dict) and res.get('tag') == 'display_notification':
            return {'mensaje': res['params'].get('message') or _('Listo.')}
        return {'accion': res}
