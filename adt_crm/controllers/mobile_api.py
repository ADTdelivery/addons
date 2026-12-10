# -*- coding: utf-8 -*-
"""API del CRM para la app de asesoras.

Usa el mismo token que adt_expedientes (cabecera `Authorization: Bearer <token>`). La
asesora necesita el grupo de Ventas «Usuario: solo sus documentos»; con «Todos los
documentos» ve las oportunidades de todo el equipo.

Todas las rutas son JSON-RPC (POST, `{"jsonrpc": "2.0", "params": {...}}`) y responden
`{"success": true, "data": ...}` o `{"success": false, "error": "...", "code": 4xx}`.
Ver doc/API_CRM_MOVIL.md.
"""
import logging

from odoo import _, fields, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request

from odoo.addons.adt_clientes_extension.models.res_partner import ClienteInvalido
from odoo.addons.adt_expedientes.controllers.json_utils import json_safe

from ..models.crm_lead import CANALES, PERFILES

_logger = logging.getLogger(__name__)

PREFIJO = '/adt_crm/mobile'
GRUPO_USUARIO = 'sales_team.group_sale_salesman'
GRUPO_TODOS = 'sales_team.group_sale_salesman_all_leads'
POR_PAGINA_MAX = 100

# Campos que la app puede escribir en una oportunidad (nombre en la API -> campo en Odoo).
CAMPOS_EDITABLES = {
    'documento': 'adt_documento',
    'nombres': 'adt_nombres',
    'apellido_paterno': 'adt_apellido_paterno',
    'apellido_materno': 'adt_apellido_materno',
    'nombre': 'contact_name',
    'celular': 'mobile',
    'email': 'email_from',
    'canal': 'adt_canal',
    'perfil': 'adt_perfil',
    'vehiculo_id': 'adt_vehiculo_id',
    'inicial_disponible': 'adt_inicial_disponible',
    'ingreso_estimado': 'adt_ingreso_estimado',
    'referido_por_id': 'adt_referido_por_id',
    'notas': 'description',
}


def _error(mensaje, code=400, **extra):
    return dict({'success': False, 'error': mensaje, 'code': code}, **extra)


def _ok(data=None, **extra):
    return dict({'success': True, 'data': data}, **extra)


class AdtCrmMobileAPI(http.Controller):

    # ------------------------------------------------------------------ auth
    def _usuario(self):
        """(usuario, error). Valida el token de la app y el permiso de CRM."""
        auth = request.httprequest.headers.get('Authorization') or ''
        partes = auth.split()
        if len(partes) != 2 or partes[0].lower() != 'bearer':
            return None, _error('Authentication required - Token missing', 401,
                                message='No se proporcionó token de autenticación. Por favor inicia sesión.')
        info = {
            'ip': request.httprequest.remote_addr,
            'endpoint': request.httprequest.path,
            'method': request.httprequest.method,
            'user_agent': request.httprequest.headers.get('User-Agent', ''),
        }
        token = request.env['adt.mobile.token'].sudo().validate_token(partes[1], info)
        if not token or not token.user_id.active:
            return None, _error('Invalid or expired token', 401,
                                message='Tu sesión ha expirado. Por favor inicia sesión nuevamente.')
        user = token.user_id
        if not user.has_group(GRUPO_USUARIO):
            return None, _error('CRM access denied', 403,
                                message='Tu usuario no tiene acceso al CRM. Pide que te asignen el rol de Ventas.')
        return user, None

    def _params(self, kw):
        """Acepta JSON-RPC (params) o un JSON plano en el cuerpo."""
        datos = dict(kw)
        cuerpo = getattr(request, 'jsonrequest', None)
        if isinstance(cuerpo, dict) and 'params' not in cuerpo:
            datos.update(cuerpo)
        return datos

    def _env(self, user):
        """Entorno como la asesora (autoría en el historial) con permisos de sistema; el
        alcance de lo que ve se limita con _dominio_alcance."""
        return request.env(user=user.id, su=True)

    def _dominio_alcance(self, user):
        if user.has_group(GRUPO_TODOS):
            return [('type', '=', 'opportunity')]
        return [('type', '=', 'opportunity'), ('user_id', '=', user.id)]

    def _lead(self, env, user, lead_id, incluir_cerradas=True):
        try:
            lead_id = int(lead_id)
        except (TypeError, ValueError):
            return None, _error('id requerido', 400)
        Lead = env['crm.lead'].with_context(active_test=not incluir_cerradas)
        lead = Lead.search(self._dominio_alcance(user) + [('id', '=', lead_id)], limit=1)
        if not lead:
            return None, _error('Oportunidad no encontrada', 404)
        return lead, None

    def _vals(self, env, datos):
        vals = {}
        for clave, campo in CAMPOS_EDITABLES.items():
            if clave in datos:
                valor = datos[clave]
                vals[campo] = valor if valor not in ('', None) else False
        if vals.get('adt_canal') and vals['adt_canal'] not in dict(CANALES):
            raise ValidationError(_('Canal no válido.'))
        if vals.get('adt_perfil') and vals['adt_perfil'] not in dict(PERFILES):
            raise ValidationError(_('Perfil no válido.'))
        for campo, modelo in (('adt_vehiculo_id', 'financing.vehicle'), ('adt_referido_por_id', 'res.partner')):
            if vals.get(campo):
                vals[campo] = env[modelo].browse(int(vals[campo])).exists().id or False
        return vals

    def _ejecutar(self, kw, funcion):
        """Autentica, ejecuta y traduce los errores de negocio a respuestas para la app."""
        user, err = self._usuario()
        if err:
            return err
        try:
            return funcion(self._env(user), user, self._params(kw))
        except ClienteInvalido as e:
            request.env.cr.rollback()
            return _error('Datos del cliente no válidos', 422, errores=e.errores)
        except (UserError, ValidationError) as e:
            request.env.cr.rollback()
            return _error(str(e.args[0] if e.args else e), 422)
        except (TypeError, ValueError) as e:
            request.env.cr.rollback()
            return _error(_('Parámetro no válido: %s') % e, 400)

    # ------------------------------------------------------------------ catálogos
    @http.route(PREFIJO + '/catalogos', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe('ganada')
    def catalogos(self, **kw):
        def hacer(env, user, datos):
            etapas = env['crm.stage'].search([('adt_clave', '!=', False)], order='sequence')
            return _ok({
                'etapas': [{'id': e.id, 'clave': e.adt_clave, 'nombre': e.name, 'ganada': e.is_won} for e in etapas],
                'canales': [{'clave': k, 'nombre': v} for k, v in CANALES if k != 'recompra'],
                'perfiles': [{'clave': k, 'nombre': v} for k, v in PERFILES],
                'motivos_perdida': [{'id': m.id, 'nombre': m.name} for m in env['crm.lost.reason'].search([])],
                'tipos_actividad': [{'id': t.id, 'nombre': t.name, 'icono': t.icon} for t in env['mail.activity.type'].search(
                    ['|', ('res_model', '=', False), ('res_model', '=', 'crm.lead')])],
                'vehiculos': [{'id': v.id, 'nombre': v.name, 'cuota_inicial': v.cuota_inicial,
                               'importe_financiar': v.importe_financiar}
                              for v in env['financing.vehicle'].search([])],
            })
        return self._ejecutar(kw, hacer)

    # ------------------------------------------------------------------ resumen (inicio)
    @http.route(PREFIJO + '/resumen', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def resumen(self, **kw):
        def hacer(env, user, datos):
            equipo = datos.get('equipo') and user.has_group(GRUPO_TODOS)
            return _ok(env['adt.crm.dashboard'].get_dashboard_data(user_id=None if equipo else user.id))
        return self._ejecutar(kw, hacer)

    # ------------------------------------------------------------------ oportunidades
    @http.route(PREFIJO + '/lead/list', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def lead_list(self, **kw):
        """Filtros: etapa (clave), estado (abierta | ganada | perdida | todas), buscar
        (nombre, documento o celular), actividad (vencidas | hoy), pagina, por_pagina."""
        def hacer(env, user, datos):
            dominio = self._dominio_alcance(user)
            estado = datos.get('estado') or 'abierta'
            Lead = env['crm.lead']
            if estado == 'abierta':
                dominio.append(('stage_id.is_won', '=', False))
            elif estado == 'ganada':
                dominio.append(('stage_id.is_won', '=', True))
            elif estado == 'perdida':
                Lead = Lead.with_context(active_test=False)
                dominio += [('active', '=', False)]
            elif estado == 'todas':
                Lead = Lead.with_context(active_test=False)
            if datos.get('etapa'):
                dominio.append(('stage_id.adt_clave', '=', datos['etapa']))
            if datos.get('buscar'):
                texto = str(datos['buscar']).strip()
                dominio += ['|', '|', '|', ('name', 'ilike', texto), ('contact_name', 'ilike', texto),
                            ('adt_documento', 'ilike', texto), ('adt_celular', 'ilike', texto)]
            hoy = fields.Date.context_today(Lead)
            if datos.get('actividad') == 'vencidas':
                dominio.append(('activity_date_deadline', '<', hoy))
            elif datos.get('actividad') == 'hoy':
                dominio.append(('activity_date_deadline', '=', hoy))
            pagina = max(int(datos.get('pagina') or 1), 1)
            por_pagina = min(max(int(datos.get('por_pagina') or 20), 1), POR_PAGINA_MAX)
            total = Lead.search_count(dominio)
            leads = Lead.search(dominio, limit=por_pagina, offset=(pagina - 1) * por_pagina,
                                order='write_date desc, id desc')
            return _ok([l.adt_api_dict() for l in leads],
                       meta={'pagina': pagina, 'por_pagina': por_pagina, 'total': total})
        return self._ejecutar(kw, hacer)

    @http.route(PREFIJO + '/lead/get', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def lead_get(self, **kw):
        def hacer(env, user, datos):
            lead, err = self._lead(env, user, datos.get('id'))
            return err or _ok(lead.adt_api_dict(detalle=True))
        return self._ejecutar(kw, hacer)

    @http.route(PREFIJO + '/lead/create', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe('duplicado')
    def lead_create(self, **kw):
        """Crea la oportunidad para la asesora. Si ya hay una abierta con el mismo documento
        o celular no crea otra: responde `duplicado: true` con la existente (si es de otra
        asesora, solo su nombre)."""
        def hacer(env, user, datos):
            vals = self._vals(env, datos)
            if not (vals.get('mobile') or vals.get('adt_documento')):
                return _error('Ingresa el celular o el documento del prospecto.', 422)
            Lead = env['crm.lead']
            existente = Lead._adt_buscar_abierta(documento=vals.get('adt_documento'), celular=vals.get('mobile'))
            if existente:
                visible = Lead.search_count(self._dominio_alcance(user) + [('id', '=', existente.id)])
                if visible:
                    return _ok(existente.adt_api_dict(detalle=True), duplicado=True)
                return _error('Prospecto ya registrado', 409, duplicado=True,
                              message=_('Este prospecto ya lo atiende %s.') % (
                                  existente.user_id.name or _('otra persona')))
            vals.setdefault('adt_canal', 'app')
            vals['user_id'] = user.id
            lead = Lead.create(vals)
            return _ok(lead.adt_api_dict(detalle=True), duplicado=False)
        return self._ejecutar(kw, hacer)

    @http.route(PREFIJO + '/lead/update', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def lead_update(self, **kw):
        def hacer(env, user, datos):
            lead, err = self._lead(env, user, datos.get('id'), incluir_cerradas=False)
            if err:
                return err
            vals = self._vals(env, datos.get('vals') or datos)
            if vals:
                lead.write(vals)
            return _ok(lead.adt_api_dict(detalle=True))
        return self._ejecutar(kw, hacer)

    @http.route(PREFIJO + '/lead/stage', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def lead_stage(self, **kw):
        """Mueve la oportunidad a mano. Las etapas Expediente, Aprobado y Ganado las mueve
        el sistema (expediente y cuenta), no la app."""
        def hacer(env, user, datos):
            lead, err = self._lead(env, user, datos.get('id'), incluir_cerradas=False)
            if err:
                return err
            clave = datos.get('etapa')
            if clave not in ('nuevo', 'contactado', 'simulado', 'evaluacion'):
                return _error(_('Esa etapa se actualiza sola desde el expediente o la cuenta.'), 422)
            etapa = env['crm.lead']._adt_etapa(clave)
            lead.write({'stage_id': etapa.id})
            return _ok(lead.adt_api_dict(detalle=True))
        return self._ejecutar(kw, hacer)

    @http.route(PREFIJO + '/lead/lost', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def lead_lost(self, **kw):
        def hacer(env, user, datos):
            lead, err = self._lead(env, user, datos.get('id'), incluir_cerradas=False)
            if err:
                return err
            motivo = env['crm.lost.reason'].browse(int(datos.get('motivo_id') or 0)).exists()
            if not motivo:
                return _error(_('Elige el motivo de pérdida.'), 422)
            lead.action_set_lost(lost_reason=motivo.id)
            if datos.get('nota'):
                lead.message_post(body=_('Perdida: %s. %s') % (motivo.name, datos['nota']))
            return _ok(lead.adt_api_dict(detalle=True))
        return self._ejecutar(kw, hacer)

    @http.route(PREFIJO + '/lead/reopen', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def lead_reopen(self, **kw):
        def hacer(env, user, datos):
            lead, err = self._lead(env, user, datos.get('id'))
            if err:
                return err
            if lead.active:
                return _error(_('La oportunidad no está perdida.'), 422)
            lead.toggle_active()
            return _ok(lead.adt_api_dict(detalle=True))
        return self._ejecutar(kw, hacer)

    @http.route(PREFIJO + '/lead/note', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def lead_note(self, **kw):
        def hacer(env, user, datos):
            lead, err = self._lead(env, user, datos.get('id'))
            if err:
                return err
            texto = (datos.get('texto') or '').strip()
            if not texto:
                return _error(_('Escribe la nota.'), 422)
            lead.message_post(body=texto, message_type='comment', subtype_xmlid='mail.mt_note')
            return _ok(lead.adt_api_dict(detalle=True))
        return self._ejecutar(kw, hacer)

    # ------------------------------------------------------------------ actividades
    @http.route(PREFIJO + '/lead/activity', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def lead_activity(self, **kw):
        """Programa la próxima acción: tipo_id, fecha (YYYY-MM-DD), resumen, nota."""
        def hacer(env, user, datos):
            lead, err = self._lead(env, user, datos.get('id'), incluir_cerradas=False)
            if err:
                return err
            tipo = env['mail.activity.type'].browse(int(datos.get('tipo_id') or 0)).exists()
            if not tipo:
                return _error(_('Elige el tipo de actividad.'), 422)
            fecha = fields.Date.to_date(datos.get('fecha')) or fields.Date.context_today(lead)
            env['mail.activity'].create({
                'res_model_id': env['ir.model']._get_id('crm.lead'),
                'res_id': lead.id,
                'activity_type_id': tipo.id,
                'date_deadline': fecha,
                'summary': datos.get('resumen') or False,
                'note': datos.get('nota') or False,
                'user_id': user.id,
            })
            return _ok(lead.adt_api_dict(detalle=True))
        return self._ejecutar(kw, hacer)

    @http.route(PREFIJO + '/activity/done', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def activity_done(self, **kw):
        def hacer(env, user, datos):
            actividad = env['mail.activity'].browse(int(datos.get('activity_id') or 0)).exists()
            if not actividad or actividad.res_model != 'crm.lead':
                return _error('Actividad no encontrada', 404)
            lead, err = self._lead(env, user, actividad.res_id)
            if err:
                return err
            actividad.action_feedback(feedback=datos.get('comentario') or False)
            return _ok(lead.adt_api_dict(detalle=True))
        return self._ejecutar(kw, hacer)

    # ------------------------------------------------------------------ financiamiento
    @http.route(PREFIJO + '/lead/simular', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def lead_simular(self, **kw):
        """Simula cuotas para la oportunidad: vehiculo_id, plazo_meses*, cuota_inicial,
        frecuencia (mensual | semanal | diaria). La oportunidad pasa a «Simulado»."""
        def hacer(env, user, datos):
            lead, err = self._lead(env, user, datos.get('id'), incluir_cerradas=False)
            if err:
                return err
            vehiculo = env['financing.vehicle'].browse(
                int(datos.get('vehiculo_id') or lead.adt_vehiculo_id.id or 0)).exists()
            if not vehiculo:
                return _error(_('Elige la moto.'), 422)
            try:
                plazo = int(datos.get('plazo_meses') or 0)
            except (TypeError, ValueError):
                plazo = 0
            if plazo <= 0:
                return _error(_('Indica el plazo en meses.'), 422)
            vals = {
                'vehicle_id': vehiculo.id,
                'plazo_meses': plazo,
                'frecuencia': datos.get('frecuencia') or 'mensual',
                'partner_id': lead.partner_id.id,
                'lead_id': lead.id,
                'origen': 'app',
            }
            if datos.get('cuota_inicial') not in (None, ''):
                vals['cuota_inicial'] = float(datos['cuota_inicial'])
            sim = env['financing.simulation'].create(vals)
            return _ok({
                'simulacion': {
                    'id': sim.id, 'nombre': sim.name, 'vehiculo': vehiculo.name,
                    'importe_financiar': sim.importe_financiar, 'cuota_inicial': sim.cuota_inicial,
                    'plazo_meses': sim.plazo_meses, 'frecuencia': sim.frecuencia,
                    'cuota_mensual': sim.cuota_mensual, 'cuota_semanal': sim.cuota_semanal,
                    'cuota_diaria': sim.cuota_diaria, 'total_credito': sim.total_credito,
                    'pdf_url': '/api/simulador/simulaciones/%d/pdf' % sim.id,
                },
                'oportunidad': lead.adt_api_dict(detalle=True),
            })
        return self._ejecutar(kw, hacer)

    @http.route(PREFIJO + '/lead/crear_cliente', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def lead_crear_cliente(self, **kw):
        """Registra al prospecto como cliente (mismas reglas que /partner/create de la app).

        Datos opcionales que completan lo que ya tiene la oportunidad: nationality,
        l10n_pe_district / ubigeo, street, occupation, marital_status, children_count.
        Después la app crea el expediente con el `cliente_id` devuelto, como siempre:
        el expediente se enlaza solo a esta oportunidad.
        """
        def hacer(env, user, datos):
            lead, err = self._lead(env, user, datos.get('id'), incluir_cerradas=False)
            if err:
                return err
            if lead.partner_id:
                return _ok({'cliente_id': lead.partner_id.id, 'oportunidad': lead.adt_api_dict(detalle=True)})
            cliente = {
                'document_number': lead.adt_documento,
                'nombre_completo': lead.adt_nombres,
                'apellido_paterno': lead.adt_apellido_paterno,
                'apellido_materno': lead.adt_apellido_materno,
                'mobile': lead.mobile or lead.phone,
                'email': lead.email_from,
            }
            for campo in ('nationality', 'l10n_pe_district', 'ubigeo', 'street', 'occupation',
                          'marital_status', 'children_count'):
                if datos.get(campo):
                    cliente[campo] = datos[campo]
            try:
                partner = env['res.partner'].adt_guardar_cliente(cliente, usuario=user)
            except ClienteInvalido as e:
                duplicado = [x for x in e.errores if x.get('code') == 'DOCUMENTO_DUPLICADO']
                if not duplicado:
                    raise
                partner = env['res.partner'].browse(duplicado[0]['partner_id'])
            lead.partner_id = partner
            return _ok({'cliente_id': partner.id, 'oportunidad': lead.adt_api_dict(detalle=True)})
        return self._ejecutar(kw, hacer)
