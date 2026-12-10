# -*- coding: utf-8 -*-
"""Cliente de json.pe (RENIEC / Migraciones).

  DNI: POST {url}/dni  {"dni": "12345678"}
  CE:  POST {url}/ce   {"ce": "001077238"}
  Autenticación: Authorization: Bearer <token>

El token vive en el servidor (parámetro del sistema `adt.json_pe.token`), nunca en la app.
La respuesta se normaliza a: estado ('encontrado' | 'no_encontrado' | 'error'), nombres,
apellido_paterno, apellido_materno, direccion, ubigeo (INEI/SUNAT) y distrito.

Distinguir "no existe" (404, 400, 422) de "falló el servicio" es esencial: lo primero bloquea el registro,
lo segundo permite seguir con ingreso manual (queda como no verificado).
"""
import logging
import re
import unicodedata

import requests

_logger = logging.getLogger(__name__)

URL_DEFECTO = 'https://api.json.pe/api'
TIMEOUT = 5
NO_ENCONTRADO_RE = re.compile(r'no\s+(se\s+)?(encontr|existe)|not\s+found|sin\s+resultados|no\s+hay', re.I)


def normalizar(texto):
    """Mayúsculas sin tildes ni espacios extra, para comparar nombres."""
    texto = unicodedata.normalize('NFD', str(texto or ''))
    texto = ''.join(c for c in texto if unicodedata.category(c) != 'Mn')
    return re.sub(r'\s+', ' ', texto).strip().upper()


def _primero(data, *claves):
    for clave in claves:
        valor = data.get(clave)
        if isinstance(valor, str) and valor.strip():
            return re.sub(r'\s+', ' ', valor).strip()
    return ''


def _ubigeo(data):
    """Ubigeo INEI (el que usa Odoo). Nunca el de RENIEC, que tiene otra codificación."""
    for clave in ('ubigeo_sunat', 'ubigeo_inei'):
        valor = data.get(clave)
        if isinstance(valor, str) and re.fullmatch(r'\d{6}', valor.strip()):
            return valor.strip()
    valor = data.get('ubigeo')
    if isinstance(valor, list) and valor and isinstance(valor[-1], str) and re.fullmatch(r'\d{6}', valor[-1]):
        return valor[-1]
    return ''


def describir(cuerpo):
    """Forma de la respuesta para el log, SIN datos personales: nombre y tipo de cada campo.

    Solo se muestran los valores de los campos de ubigeo (códigos de lugar), que es lo que se
    necesita para saber en qué formato llega. Nombres, dirección y documento nunca se registran.
    """
    def tipo(valor):
        if isinstance(valor, str):
            return 'str(%d)' % len(valor)
        if isinstance(valor, list):
            return 'list(%d)' % len(valor)
        return type(valor).__name__

    if not isinstance(cuerpo, dict):
        return type(cuerpo).__name__
    data = cuerpo.get('data') if isinstance(cuerpo.get('data'), dict) else {}
    campos = ', '.join('%s:%s' % (k, tipo(v)) for k, v in sorted(cuerpo.items()) if k != 'data')
    campos_data = ', '.join('%s:%s' % (k, tipo(v)) for k, v in sorted(data.items()))
    ubigeos = {k: v for k, v in list(cuerpo.items()) + list(data.items()) if 'ubigeo' in k.lower()}
    return 'raiz[%s] data[%s] ubigeo=%r' % (campos, campos_data, ubigeos)


def interpretar(status, cuerpo):
    """Convierte la respuesta HTTP de json.pe al formato interno."""
    if status in (401, 402, 403, 429) or status >= 500:
        return {'estado': 'error', 'mensaje': 'HTTP %s' % status}
    if status in (400, 422):
        # El servicio rechazó el número (formato o dígitos no válidos): se trata como inexistente.
        mensaje = _primero(cuerpo, 'message', 'mensaje', 'error') if isinstance(cuerpo, dict) else ''
        return {'estado': 'no_encontrado', 'mensaje': mensaje or 'HTTP %s' % status}
    if not isinstance(cuerpo, dict):
        return {'estado': 'error', 'mensaje': 'Respuesta no válida'}
    mensaje = _primero(cuerpo, 'message', 'mensaje', 'error')
    if status == 404 or (cuerpo.get('success') is False and NO_ENCONTRADO_RE.search(mensaje or '')):
        return {'estado': 'no_encontrado', 'mensaje': mensaje}
    if cuerpo.get('success') is False:
        return {'estado': 'error', 'mensaje': mensaje or 'success=false'}
    data = cuerpo.get('data') if isinstance(cuerpo.get('data'), dict) else cuerpo
    nombres = _primero(data, 'nombres')
    paterno = _primero(data, 'apellido_paterno')
    materno = _primero(data, 'apellido_materno')
    if not (nombres and paterno):
        return {'estado': 'no_encontrado', 'mensaje': mensaje or 'Sin datos'}
    return {
        'estado': 'encontrado',
        'nombres': nombres,
        'apellido_paterno': paterno,
        'apellido_materno': materno,
        'direccion': _primero(data, 'direccion'),
        'ubigeo': _ubigeo(data),
        'distrito': _primero(data, 'distrito'),
        'mensaje': mensaje,
    }


def consultar(env, tipo, numero):
    """tipo: 'dni' | 'ce'. Nunca lanza excepción: los fallos vuelven como estado 'error'."""
    icp = env['ir.config_parameter'].sudo()
    token = (icp.get_param('adt.json_pe.token') or '').strip()
    url = (icp.get_param('adt.json_pe.url') or URL_DEFECTO).rstrip('/')
    if not token:
        _logger.warning('json.pe: falta el parámetro del sistema adt.json_pe.token')
        return {'estado': 'error', 'mensaje': 'Servicio de consulta no configurado'}
    try:
        resp = requests.post(
            '%s/%s' % (url, tipo), json={tipo: numero}, timeout=TIMEOUT,
            headers={'Authorization': 'Bearer %s' % token, 'Content-Type': 'application/json',
                     'Accept': 'application/json'})
        try:
            cuerpo = resp.json()
        except ValueError:
            cuerpo = None
        resultado = interpretar(resp.status_code, cuerpo)
        _logger.info('json.pe: %s HTTP %s -> %s; ubigeo aceptado=%r; respuesta: %s',
                     tipo, resp.status_code, resultado['estado'], resultado.get('ubigeo') or '',
                     describir(cuerpo))
    except requests.RequestException as e:
        resultado = {'estado': 'error', 'mensaje': type(e).__name__}
    if resultado['estado'] == 'error':
        _logger.warning('json.pe: error consultando %s: %s', tipo, resultado.get('mensaje'))
    return resultado
