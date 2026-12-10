# -*- coding: utf-8 -*-
"""API de clientes para la app de ventas (único punto de entrada para crear y editar).

Todas las rutas son JSON-RPC (`type='json'`), como el resto de la app, y exigen el token del
asesor (`Authorization: Bearer <token>`). La lógica vive en el modelo
(`res.partner.adt_guardar_cliente`); aquí solo se traduce la petición y la respuesta.

Flujo de registro:
  1. POST /adt/v1/clientes/consultar-documento {"documento": "45879632"}
       estado: existente | encontrado | no_encontrado | invalido | error
       - existente: el documento ya es de un cliente en Odoo (de cualquier vendedor, incluso
         archivado). No se consulta json.pe; `cliente_existente` trae el registro para usarlo.
       - encontrado: prellenar nombres (bloqueados) y, si viene, el distrito.
       - no_encontrado / invalido: no se puede continuar; revisar el número.
       - error: el servicio falló; se continúa con ingreso manual (no verificado).
  2. POST /adt/v1/clientes/crear {"datos": {...}}
  3. POST /adt/v1/clientes/actualizar {"partner_id": 12, "datos": {...}}

Ubicación: la app elige departamento -> provincia -> distrito con los catálogos de
/adt/v1/ubigeo/* y envía solo `ubigeo` (código INEI del distrito, 6 dígitos).

Errores: {"success": false, "error": {"code", "message", "details": [{"field", "code", "message"}]}}
"""
import logging

from odoo import http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request

from odoo.addons.adt_clientes_extension.models.res_partner import ClienteInvalido

from .json_utils import json_safe
from .mobile_api import AdtExpedientesMobileAPI

_logger = logging.getLogger(__name__)

BOOL = ('doc_verificado',)


def _ok(data):
    return {'success': True, 'data': data}


def _error(code, message, details=None, extra=None):
    err = {'code': code, 'message': message}
    if details:
        err['details'] = details
    if extra:
        err.update(extra)
    return {'success': False, 'error': err}


class AdtClientesApi(http.Controller):

    def _auth(self):
        """(usuario, error) con la misma autenticación por token que la API móvil."""
        return AdtExpedientesMobileAPI()._ensure_auth()

    def _payload(self):
        try:
            data = request.jsonrequest
        except Exception:
            data = {}
        if isinstance(data, dict) and isinstance(data.get('params'), dict):
            data = data['params']
        return data if isinstance(data, dict) else {}

    def _guardar(self, usuario, datos, partner_id=None):
        if not isinstance(datos, dict):
            return _error('BAD_REQUEST', 'Se requiere el objeto "datos".')
        Partner = request.env['res.partner'].with_user(usuario).sudo()
        try:
            with request.env.cr.savepoint():
                partner = Partner.adt_guardar_cliente(datos, partner_id=partner_id, usuario=usuario)
        except ClienteInvalido as e:
            primero = e.errores[0]
            extra = {'partner_id': primero['partner_id']} if primero.get('partner_id') else None
            return _error('VALIDATION_ERROR', primero['message'],
                          [{k: v for k, v in x.items() if k in ('field', 'code', 'message')} for x in e.errores],
                          extra)
        except (UserError, ValidationError) as e:
            return _error('VALIDATION_ERROR', str(e.args[0] if e.args else e))
        return _ok(partner.adt_cliente_datos())

    # ------------------------------------------------------------------------------
    @http.route('/adt/v1/clientes/consultar-documento', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe(*BOOL)
    def consultar_documento(self, **kw):
        usuario, err = self._auth()
        if err:
            return err
        documento = self._payload().get('documento')
        if not documento:
            return _error('VALIDATION_ERROR', 'Ingresa el N° de documento.',
                          [{'field': 'documento', 'code': 'OBLIGATORIO', 'message': 'Ingresa el N° de documento.'}])
        res = request.env['res.partner'].with_user(usuario).sudo().adt_consultar_documento(documento, usuario=usuario)
        # Cliente ya registrado: avisar si tiene un expediente en curso con otra asesora
        # (la app bloquea "Nuevo expediente"; create() lo vuelve a validar).
        existente = res.get('cliente_existente') if isinstance(res, dict) else None
        if existente and existente.get('id'):
            otro = request.env['adt.expediente'].sudo().adt_en_curso_de_otra_asesora(existente['id'], usuario.id)
            res['expediente_en_curso'] = otro.adt_info_en_curso() if otro else None
        return _ok(res)

    @http.route('/adt/v1/clientes/crear', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe(*BOOL)
    def crear(self, **kw):
        usuario, err = self._auth()
        if err:
            return err
        return self._guardar(usuario, self._payload().get('datos'))

    @http.route('/adt/v1/clientes/actualizar', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe(*BOOL)
    def actualizar(self, **kw):
        usuario, err = self._auth()
        if err:
            return err
        payload = self._payload()
        try:
            partner_id = int(payload.get('partner_id') or 0)
        except (TypeError, ValueError):
            partner_id = 0
        if not partner_id:
            return _error('VALIDATION_ERROR', 'Se requiere partner_id.')
        return self._guardar(usuario, payload.get('datos'), partner_id=partner_id)

    @http.route('/adt/v1/clientes/obtener', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe(*BOOL)
    def obtener(self, **kw):
        usuario, err = self._auth()
        if err:
            return err
        payload = self._payload()
        Partner = request.env['res.partner'].sudo()
        partner = Partner.browse()
        if payload.get('partner_id'):
            try:
                partner = Partner.browse(int(payload['partner_id'])).exists()
            except (TypeError, ValueError):
                partner = Partner.browse()
        elif payload.get('documento'):
            partner = Partner._adt_buscar_duplicado(str(payload['documento']).strip())
        if not partner:
            return _error('NOT_FOUND', 'No se encontró el cliente.')
        return _ok(partner.adt_cliente_datos())

    @http.route('/adt/v1/clientes/opciones', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def opciones(self, **kw):
        """Listas cerradas del formulario (mismas claves que espera el backend)."""
        usuario, err = self._auth()
        if err:
            return err
        campos = request.env['res.partner']._fields

        def lista(nombre):
            sel = campos[nombre].selection
            return [{'codigo': k, 'nombre': v} for k, v in sel]

        return _ok({n: lista(n) for n in ('nationality', 'occupation', 'marital_status', 'children_count')})

    # --- Ubigeo -----------------------------------------------------------------------
    @http.route('/adt/v1/ubigeo/departamentos', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def departamentos(self, **kw):
        usuario, err = self._auth()
        if err:
            return err
        return _ok(request.env['adt.ubigeo'].sudo().departamentos())

    @http.route('/adt/v1/ubigeo/provincias', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def provincias(self, **kw):
        usuario, err = self._auth()
        if err:
            return err
        return _ok(request.env['adt.ubigeo'].sudo().provincias(self._payload().get('departamento')))

    @http.route('/adt/v1/ubigeo/distritos', type='json', auth='none', methods=['POST'], csrf=False)
    @json_safe()
    def distritos(self, **kw):
        usuario, err = self._auth()
        if err:
            return err
        return _ok(request.env['adt.ubigeo'].sudo().distritos(self._payload().get('provincia')))
