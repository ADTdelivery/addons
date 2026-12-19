# -*- coding: utf-8 -*-
"""Expedientes desde el navegador: la misma pantalla que la app de ventas.

La página (/adt/expedientes) es una aplicación JS propia, sin el cliente web de Odoo, que
consume la MISMA API que la app (`/adt_expedientes/mobile/...`, `/adt/v1/clientes/...`): las
reglas de negocio no se duplican. Para eso pide aquí, con la sesión de Odoo, un token móvil
de corta duración.

Los usuarios del grupo «Expedientes web (vendedoras)» entran directo a esta pantalla al
iniciar sesión y no llegan al menú de Odoo (/web los devuelve aquí).
"""
import logging
import os
import re

from odoo import http
from odoo.http import request
from odoo.modules import get_resource_path

from odoo.addons.web.controllers.main import Home

_logger = logging.getLogger(__name__)

RUTA = '/adt/expedientes'
GRUPO = 'adt_expedientes.group_expediente_web'
# Un token por pestaña del navegador; se renueva solo con la sesión de Odoo.
DIAS_TOKEN_WEB = 1


def _solo_expedientes(user):
    """El usuario trabaja solo en la pantalla de expedientes (los administradores, nunca)."""
    return bool(user) and user.has_group(GRUPO) and not user.has_group('base.group_system')


class AdtExpedientesHome(Home):

    def _login_redirect(self, uid, redirect=None):
        # Solo con sesión completa (sin 2FA pendiente) y sin un destino pedido.
        if not redirect and request.session.uid:
            user = request.env['res.users'].sudo().browse(uid)
            if _solo_expedientes(user):
                return RUTA
        return super()._login_redirect(uid, redirect=redirect)

    @http.route()
    def web_client(self, s_action=None, **kw):
        if request.session.uid and not kw.get('redirect'):
            user = request.env['res.users'].sudo().browse(request.session.uid)
            if _solo_expedientes(user):
                return request.redirect(RUTA, 303)
        return super().web_client(s_action=s_action, **kw)


class AdtExpedientesWeb(http.Controller):

    def _puede_entrar(self):
        user = request.env.user
        return user.has_group(GRUPO) or user.has_group('base.group_system')

    @http.route(RUTA, type='http', auth='user')
    def pagina(self, **kw):
        if not self._puede_entrar():
            return request.redirect('/web', 303)
        user = request.env.user
        # Versión de los estáticos = fecha del último cambio (el navegador los guarda una semana).
        version = 0
        for nombre in ('app.js', 'app.css'):
            ruta = get_resource_path('adt_expedientes', 'static', 'src', 'webapp', nombre)
            if ruta:
                version = max(version, int(os.path.getmtime(ruta)))
        response = request.render('adt_expedientes.web_app_page', {
            'usuario': {'id': user.id, 'nombre': user.name or ''},
            'version': str(version),
            'puede_ir_a_odoo': not _solo_expedientes(user),
        })
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Cache-Control'] = 'no-store'
        return response

    @http.route(RUTA + '/token', type='json', auth='user', methods=['POST'])
    def token(self, device_id=None, **kw):
        """Token móvil para esta pestaña (la página llama a la API de la app con él)."""
        if not self._puede_entrar():
            return {'success': False, 'error': 'forbidden',
                    'message': 'Tu usuario no tiene acceso a la pantalla de expedientes.'}
        user = request.env.user
        device_id = re.sub(r'[^A-Za-z0-9_-]', '', str(device_id or ''))[:64]
        if not device_id:
            return {'success': False, 'error': 'device_id required'}
        _rec, plain = request.env['adt.mobile.token'].sudo().generate_token(
            user_id=user.id,
            days_valid=DIAS_TOKEN_WEB,
            description='Web - Expedientes',
            device_info={
                'device_id': 'web-' + device_id,
                'device_name': 'Navegador web',
                'device_os': (request.httprequest.headers.get('User-Agent') or '')[:120],
                'app_version': 'web',
            },
        )
        return {'success': True, 'data': {'token': plain, 'user': {'id': user.id, 'name': user.name}}}
