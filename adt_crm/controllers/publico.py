# -*- coding: utf-8 -*-
"""Entradas públicas: formulario web y webhook de Meta (Facebook Lead Ads / WhatsApp)."""
import json
import logging
import re
from datetime import timedelta

from odoo import fields, http
from odoo.http import Response, request

from odoo.addons.adt_clientes_extension.models.res_partner import _telefono, _texto
from ..services import meta

_logger = logging.getLogger(__name__)

MAX_TEXTO = 1000


def _json(datos, status=200, cabeceras=None):
    return Response(json.dumps(datos, ensure_ascii=False), status=status,
                    content_type='application/json; charset=utf-8', headers=cabeceras or [])


class AdtCrmPublico(http.Controller):

    # ------------------------------------------------------------------ formulario web
    def _cors(self):
        """Cabeceras CORS si el Origin está en la lista permitida. None si no está permitido."""
        origen = request.httprequest.headers.get('Origin')
        if not origen:
            return []
        permitidos = request.env['ir.config_parameter'].sudo().get_param('adt_crm.web_origenes') or ''
        permitidos = [o.strip().rstrip('/') for o in permitidos.split(',') if o.strip()]
        if origen.rstrip('/') not in permitidos:
            return None
        return [('Access-Control-Allow-Origin', origen), ('Vary', 'Origin'),
                ('Access-Control-Allow-Methods', 'POST, OPTIONS'),
                ('Access-Control-Allow-Headers', 'Content-Type')]

    @http.route('/adt_crm/public/lead', type='http', auth='public', methods=['POST', 'OPTIONS'],
                csrf=False, save_session=False)
    def lead_web(self, **kw):
        """Formulario "Quiero mi moto" de la página web.

        Campos: nombre*, celular*, dni, email, vehiculo_id, mensaje, utm_campaign,
        utm_medium. El campo `website` es una trampa para bots: debe llegar vacío.

        Se envía como form-data / urlencoded, o como JSON con `Content-Type: text/plain`.
        No usar `application/json`: Odoo lo trata como JSON-RPC. Con esos tipos el
        navegador no hace preflight de CORS.
        """
        cabeceras = self._cors()
        if cabeceras is None:
            return _json({'ok': False, 'error': 'Origen no permitido.'}, 403)
        if request.httprequest.method == 'OPTIONS':
            return Response(status=204, headers=cabeceras)

        datos = dict(kw)
        if request.httprequest.mimetype == 'text/plain':
            try:
                datos.update(json.loads(request.httprequest.get_data(as_text=True) or '{}'))
            except ValueError:
                return _json({'ok': False, 'error': 'JSON inválido.'}, 400, cabeceras)

        if _texto(datos.get('website')):
            # Bot: se responde como si todo estuviera bien, sin guardar nada.
            return _json({'ok': True}, 200, cabeceras)

        nombre = _texto(datos.get('nombre'))
        celular = _telefono(datos.get('celular'))
        errores = {}
        if not nombre:
            errores['nombre'] = 'Ingresa tu nombre.'
        if not celular or not re.fullmatch(r'9\d{8}', celular):
            errores['celular'] = 'El celular debe tener 9 dígitos y empezar con 9.'
        if errores:
            return _json({'ok': False, 'errores': errores}, 400, cabeceras)

        env = request.env(su=True)
        ip = request.httprequest.remote_addr
        limite = int(env['ir.config_parameter'].get_param('adt_crm.web_limite_ip') or 5)
        recientes = env['crm.lead'].with_context(active_test=False).search_count([
            ('adt_ip_origen', '=', ip),
            ('create_date', '>=', fields.Datetime.now() - timedelta(hours=1)),
        ])
        if recientes >= limite:
            return _json({'ok': False, 'error': 'Demasiados envíos. Intenta más tarde.'}, 429, cabeceras)

        vehiculo_id = False
        if datos.get('vehiculo_id'):
            try:
                vehiculo_id = env['financing.vehicle'].browse(int(datos['vehiculo_id'])).exists().id
            except (TypeError, ValueError):
                vehiculo_id = False
        lead, creada = env['crm.lead'].adt_registrar_entrante({
            'nombre': nombre[:120],
            'celular': celular,
            'documento': _texto(datos.get('dni')),
            'email': _texto(datos.get('email')),
            'vehiculo_id': vehiculo_id,
            'mensaje': (_texto(datos.get('mensaje')) or '')[:MAX_TEXTO],
            'utm_campaign': _texto(datos.get('utm_campaign')),
            'utm_medium': _texto(datos.get('utm_medium')),
        }, 'web', ip=ip)
        return _json({'ok': True, 'nuevo': creada}, 200, cabeceras)

    # ------------------------------------------------------------------ webhook de Meta
    @http.route('/adt_crm/webhook/meta', type='http', auth='public', methods=['GET', 'POST'],
                csrf=False, save_session=False)
    def webhook_meta(self, **kw):
        ICP = request.env['ir.config_parameter'].sudo()
        if request.httprequest.method == 'GET':
            # Verificación de la suscripción (al configurar el webhook en Meta).
            token = ICP.get_param('adt_crm.meta_verify_token')
            if token and kw.get('hub.mode') == 'subscribe' and kw.get('hub.verify_token') == token:
                return Response(kw.get('hub.challenge') or '', status=200, content_type='text/plain')
            return Response('Forbidden', status=403)

        cuerpo = request.httprequest.get_data()
        if not meta.firma_valida(ICP.get_param('adt_crm.meta_app_secret'), cuerpo,
                                 request.httprequest.headers.get('X-Hub-Signature-256')):
            _logger.warning('ADT CRM: webhook de Meta con firma inválida desde %s',
                            request.httprequest.remote_addr)
            return Response('Forbidden', status=403)
        try:
            payload = json.loads(cuerpo or b'{}')
        except ValueError:
            return Response('Bad Request', status=400)
        meta.procesar(request.env(su=True), payload)
        # Siempre 200: los errores quedan en el log y Meta no reintenta sin fin.
        return Response('EVENT_RECEIVED', status=200, content_type='text/plain')
