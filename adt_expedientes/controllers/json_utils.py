# -*- coding: utf-8 -*-
"""Utilidades para respuestas JSON consumidas por la app móvil.

Odoo devuelve ``False`` para cualquier campo vacío (Char, Selection, Many2one,
Integer...). Los clientes tipados (Gson/Moshi/Retrofit) fallan con
"Expected a string but was BOOLEAN" cuando el campo se declaró como String.

``json_safe`` recorre la respuesta y convierte esos ``False`` en ``None``
(``null`` en JSON), que el cliente acepta para cualquier tipo nullable.
Los booleanos reales se conservan si su clave está en ``BOOL_KEYS`` o empieza
por un prefijo típico de booleano (``is_``, ``has_``...).
"""
import functools
import logging

_logger = logging.getLogger(__name__)

BOOL_KEYS = frozenset({
    'success', 'ok', 'present', 'revoked', 'device_bound',
    'requisitos_cubiertos', 'active',
})
BOOL_PREFIXES = ('is_', 'has_', 'can_', 'en_', 'tiene_')
BOOL_SUFFIXES = ('_present',)


def _is_bool_key(key, extra):
    if key in BOOL_KEYS or key in extra:
        return True
    return isinstance(key, str) and (
        key.startswith(BOOL_PREFIXES) or key.endswith(BOOL_SUFFIXES))


def _model_bool_fields(models):
    """Nombres de los campos Boolean de los modelos indicados (se resuelve en runtime)."""
    if not models:
        return frozenset()
    from odoo.http import request
    names = set()
    for model in models:
        try:
            names.update(n for n, f in request.env[model]._fields.items() if f.type == 'boolean')
        except Exception:
            _logger.warning('json_safe: no se pudo leer los campos de %s', model)
    return frozenset(names)


def clean_false(data, keep_bool=(), _key=None):
    """Devuelve una copia de ``data`` con ``False`` -> ``None`` salvo en claves booleanas."""
    if isinstance(data, dict):
        return {k: clean_false(v, keep_bool, k) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        # Los elementos de una lista heredan la clave del contenedor.
        return [clean_false(v, keep_bool, _key) for v in data]
    if data is False and not _is_bool_key(_key, keep_bool):
        return None
    return data


def json_safe(*keep_bool, models=()):
    """Decorador para rutas ``type='json'``: limpia los ``False`` de la respuesta.

    ``keep_bool``: claves extra que son booleanos reales.
    ``models``: modelos cuyos campos Boolean se conservan (p. ej. cuando el
    endpoint serializa todos los campos de un registro).

    Debe ir DEBAJO de ``@http.route``::

        @http.route('/x', type='json', auth='none')
        @json_safe()
        def x(self, **kw): ...
    """
    extra = frozenset(keep_bool)

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            result = func(*args, **kwargs)
            if not isinstance(result, (dict, list)):
                return result  # p. ej. Response 401/403 de autenticación
            try:
                return clean_false(result, extra | _model_bool_fields(models))
            except Exception:
                # Nunca romper el endpoint por la limpieza: devolver la respuesta original.
                _logger.exception('json_safe: error limpiando respuesta de %s', func.__name__)
                return result
        return wrapper
    return decorator
