# -*- coding: utf-8 -*-
"""Webhook de Meta: Facebook Lead Ads y WhatsApp Business Cloud API.

Meta envía un POST firmado con el app secret (cabecera X-Hub-Signature-256). Para Lead Ads
el evento solo trae el id del lead: los datos se leen con la Graph API y el token de página.
Para WhatsApp el mensaje viene completo en el evento.
"""
import hashlib
import hmac
import json
import logging
import unicodedata

import requests

_logger = logging.getLogger(__name__)

GRAPH_URL = 'https://graph.facebook.com/%s/%s'
TIMEOUT = 10


def firma_valida(secreto, cuerpo, cabecera):
    if not secreto or not cabecera or not cabecera.startswith('sha256='):
        return False
    esperado = hmac.new(secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, cabecera[len('sha256='):])


def _normalizar(texto):
    texto = unicodedata.normalize('NFKD', texto or '').encode('ascii', 'ignore').decode()
    return texto.lower().strip()


def leer_lead_facebook(env, leadgen_id):
    """Datos del formulario de Lead Ads. Lanza requests.HTTPError si Meta responde con error."""
    ICP = env['ir.config_parameter'].sudo()
    token = ICP.get_param('adt_crm.meta_page_token')
    version = ICP.get_param('adt_crm.meta_graph_version') or 'v21.0'
    if not token:
        raise ValueError('Falta el token de página de Meta (Ajustes > CRM).')
    resp = requests.get(GRAPH_URL % (version, leadgen_id), timeout=TIMEOUT, params={
        'access_token': token,
        'fields': 'field_data,created_time,ad_name,campaign_name,form_id',
    })
    resp.raise_for_status()
    return resp.json()


def datos_desde_lead_facebook(lead):
    """Convierte field_data de Lead Ads al formato de crm.lead.adt_registrar_entrante.

    Las preguntas estándar (full_name, phone_number, email) se reconocen por nombre. Las
    personalizadas se reconocen si su nombre contiene dni/documento, moto/vehiculo o
    mensaje/comentario.
    """
    datos, extras = {}, []
    for campo in lead.get('field_data') or []:
        nombre = _normalizar(campo.get('name'))
        valor = ', '.join(v for v in (campo.get('values') or []) if v)
        if not valor:
            continue
        if nombre in ('full_name', 'nombre', 'nombre_completo'):
            datos['nombre'] = valor
        elif nombre in ('first_name',):
            datos['nombres'] = valor
        elif nombre in ('last_name',):
            datos['apellido_paterno'] = valor
        elif nombre in ('phone_number', 'telefono', 'celular'):
            datos['celular'] = valor
        elif nombre == 'email':
            datos['email'] = valor
        elif 'dni' in nombre or 'documento' in nombre:
            datos['documento'] = valor
        elif 'moto' in nombre or 'vehiculo' in nombre:
            datos['vehiculo_texto'] = valor
            extras.append('%s: %s' % (campo.get('name'), valor))
        else:
            extras.append('%s: %s' % (campo.get('name'), valor))
    if lead.get('campaign_name'):
        datos['utm_campaign'] = lead['campaign_name']
    if lead.get('ad_name'):
        extras.append('Anuncio: %s' % lead['ad_name'])
    if extras:
        datos['mensaje'] = '\n'.join(extras)
    return datos


def eventos(payload):
    """Recorre el evento de Meta y devuelve tuplas (canal, ref, datos_o_leadgen_id).

    - ('facebook', leadgen_id, None): hay que leer el lead con la Graph API.
    - ('whatsapp', message_id, datos): mensaje entrante ya listo para registrar.
    Los avisos de estado de WhatsApp (entregado, leído) se ignoran.
    """
    objeto = payload.get('object')
    for entrada in payload.get('entry') or []:
        for cambio in entrada.get('changes') or []:
            valor = cambio.get('value') or {}
            if objeto == 'page' and cambio.get('field') == 'leadgen' and valor.get('leadgen_id'):
                yield 'facebook', str(valor['leadgen_id']), None
            elif objeto == 'whatsapp_business_account' and cambio.get('field') == 'messages':
                nombres = {c.get('wa_id'): (c.get('profile') or {}).get('name')
                           for c in valor.get('contacts') or []}
                for mensaje in valor.get('messages') or []:
                    tipo = mensaje.get('type')
                    if tipo == 'text':
                        texto = (mensaje.get('text') or {}).get('body')
                    elif tipo == 'button':
                        texto = (mensaje.get('button') or {}).get('text')
                    elif tipo == 'interactive':
                        inter = mensaje.get('interactive') or {}
                        texto = (inter.get('button_reply') or inter.get('list_reply') or {}).get('title')
                    else:
                        texto = '[%s]' % tipo
                    yield 'whatsapp', str(mensaje.get('id')), {
                        'celular': mensaje.get('from'),
                        'nombre': nombres.get(mensaje.get('from')),
                        'mensaje': texto,
                    }


def procesar(env, payload):
    """Registra cada evento una sola vez (Meta reintenta) y deja constancia en el log."""
    Log = env['adt.crm.webhook.log'].sudo()
    Lead = env['crm.lead'].sudo()
    resultados = []
    for canal, ref, datos in eventos(payload):
        if Log.search_count([('canal', '=', canal), ('ref', '=', ref)]):
            resultados.append((canal, ref, 'duplicado'))
            continue
        try:
            with env.cr.savepoint():
                if canal == 'facebook':
                    datos = datos_desde_lead_facebook(leer_lead_facebook(env, ref))
                vehiculo = datos.pop('vehiculo_texto', None)
                if vehiculo:
                    moto = env['financing.vehicle'].sudo().search([('name', 'ilike', vehiculo)], limit=1)
                    datos['vehiculo_id'] = moto.id or False
                lead, creada = Lead.adt_registrar_entrante(datos, canal, ref=ref)
                Log.create({'canal': canal, 'ref': ref, 'estado': 'ok', 'lead_id': lead.id,
                            'mensaje': 'Oportunidad creada' if creada else 'Agregado a oportunidad existente',
                            'payload': json.dumps(datos, ensure_ascii=False, indent=2)})
            resultados.append((canal, ref, 'ok'))
        except Exception as e:  # el evento queda registrado para revisarlo; Meta no debe reintentar sin fin
            _logger.exception('ADT CRM: error al procesar el evento %s %s', canal, ref)
            with env.cr.savepoint():
                Log.create({'canal': canal, 'ref': ref, 'estado': 'error', 'mensaje': str(e)[:250],
                            'payload': json.dumps(payload, ensure_ascii=False)[:20000]})
            resultados.append((canal, ref, 'error'))
    return resultados
