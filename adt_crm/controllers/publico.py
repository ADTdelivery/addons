# -*- coding: utf-8 -*-
"""Entradas públicas: formulario web y webhook de Meta (Facebook Lead Ads / WhatsApp)."""
import json
import logging
import re
from datetime import timedelta
from urllib.parse import quote, urlparse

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
        if urlparse(origen).netloc == request.httprequest.host:
            # Misma página de Odoo (link del vendedor): no hace falta CORS.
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
        # Ley 29733: la página del link del vendedor pide aceptar el uso de los datos. El formulario de
        # la web de la empresa puede enviarlo también; si no lo envía, no se exige (compatibilidad).
        acepta = str(datos.get('acepta_datos') or '').lower() in ('1', 'true', 'on', 'si', 'sí')
        if _texto(datos.get('v')) and not acepta:
            errores['acepta_datos'] = 'Para continuar, acepta que te contactemos con tus datos.'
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
        # Link personal del vendedor (/quiero-mi-moto/CÓDIGO): el prospecto queda a su nombre.
        vendedor = env['res.users'].adt_crm_por_codigo(_texto(datos.get('v')))
        canal = 'link' if _texto(datos.get('v')) else 'web'
        lead, creada = env['crm.lead'].adt_registrar_entrante({
            'nombre': nombre[:120],
            'celular': celular,
            'documento': _texto(datos.get('dni')),
            'email': _texto(datos.get('email')),
            'vehiculo_id': vehiculo_id,
            'mensaje': (_texto(datos.get('mensaje')) or '')[:MAX_TEXTO],
            'utm_campaign': _texto(datos.get('utm_campaign')),
            'utm_medium': _texto(datos.get('utm_medium')),
            'user_id': vendedor.id or False,
        }, canal, ip=ip)
        if acepta:
            lead.sudo().write({'adt_acepta_datos': True, 'adt_acepta_datos_fecha': fields.Datetime.now()})
        return _json({'ok': True, 'nuevo': creada}, 200, cabeceras)

    # ------------------------------------------------------------------ link del vendedor
    @http.route('/quiero-mi-moto/<string:codigo>', type='http', auth='public', methods=['GET'],
                csrf=False, sitemap=False)
    def pagina_vendedor(self, codigo, **kw):
        """Página que el vendedor comparte en su Facebook o WhatsApp. Con un código que no
        existe se muestra igual (sin vendedor): el prospecto entra al reparto."""
        env = request.env(su=True)
        vendedor = env['res.users'].adt_crm_por_codigo(codigo)
        celular = _telefono(vendedor.partner_id.mobile or vendedor.partner_id.phone) if vendedor else False
        whatsapp = False
        if celular and re.fullmatch(r'9\d{8}', celular):
            texto = 'Hola %s, acabo de dejar mis datos para financiar una mototaxi.' % vendedor.name.split()[0]
            whatsapp = 'https://wa.me/51%s?text=%s' % (celular, quote(texto))
        valores = {
            'codigo': vendedor.adt_codigo_vendedor if vendedor else (codigo or '')[:20],
            'nombre_vendedor': vendedor.name if vendedor else False,
            'whatsapp_vendedor': whatsapp,
            'vehiculos': env['financing.vehicle'].search([], order='name'),
            'base_url': env['ir.config_parameter'].get_param('web.base.url', '').rstrip('/'),
            'url_privacidad': env['ir.config_parameter'].get_param('adt_crm.url_privacidad') or False,
        }
        return request.render('adt_crm.pagina_vendedor', valores, headers={'Cache-Control': 'no-store'})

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
