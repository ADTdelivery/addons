# -*- coding: utf-8 -*-
"""Recepción de expedientes (acción JS: adt_flota_360_expedientes).

Bandeja de los expedientes que suben las asesoras desde la app, con solo dos estados:

* Recepción: todo expediente que aún no está aprobado (ni rechazado).
* Aprobados: estado «completo» de adt_expedientes.

Cada expediente muestra sus documentos con vista previa (imágenes y PDF) y se aprueba con
``action_mark_completo`` del expediente, que además envía la notificación push a la asesora.
Reutiliza el catálogo de documentos de la ficha de Flota 360 (flota_360_ops).
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.osv import expression

ESTADO_APROBADO = 'completo'
# Aprobados de cualquiera de las dos formas que tiene adt_expedientes.
ESTADOS_APROBADOS = ('completo', 'aprobado_sin_desembolso')
POR_PAGINA = 60


class AdtFlota360Expedientes(models.AbstractModel):
    _inherit = 'adt.flota360'

    def _ex_modelo(self):
        Expediente = self._modelo('adt.expediente', 'cliente_id', 'state')
        if Expediente is None:
            raise UserError(_('El módulo de expedientes (adt_expedientes) no está instalado o no tienes acceso.'))
        return Expediente

    def _ex_dominio(self, vista, busqueda=''):
        if vista == 'aprobados':
            dominio = [('state', 'in', ESTADOS_APROBADOS)]
        else:
            dominio = ['|', ('state', '=', False), ('state', 'not in', ESTADOS_APROBADOS + ('rechazado',))]
        for palabra in (busqueda or '').split():
            dominio = expression.AND([dominio, [
                '|', '|', '|', '|',
                ('cliente_id.name', 'ilike', palabra),
                ('cliente_id.vat', 'ilike', palabra),
                ('cliente_id.mobile', 'ilike', palabra),
                ('asesora_id.name', 'ilike', palabra),
                ('placa', 'ilike', palabra),
            ]])
        return dominio

    def _ex_resumen(self, e):
        """Tarjeta de la bandeja: cliente, asesora, fechas y avance de documentos."""
        grupos, avance = self._documentos_expediente_grupos(e)
        miniaturas = [a['miniatura'] for g in grupos for d in g['documentos'] for a in d['archivos']
                      if a.get('cargado') and a.get('miniatura')]
        cargados = sum(1 for g in grupos for d in g['documentos'] if d['estado'] not in ('falta', 'cubierto'))
        p = e.cliente_id
        return {
            'id': e.id,
            'cliente': p.name or '',
            'documento': p.vat or '',
            'telefono': p.mobile or p.phone or '',
            'asesora': e.asesora_id.name or '',
            'fecha': fields.Date.to_string(e.fecha) if e.fecha else '',
            'subido': fields.Datetime.to_string(e.create_date) if e.create_date else '',
            'actualizado': fields.Datetime.to_string(e.write_date) if e.write_date else '',
            'vehiculo': self._etiqueta(e, 'vehiculo', e.vehiculo) if 'vehiculo' in e._fields else '',
            'aprobado': e.state in ESTADOS_APROBADOS,
            'avance': avance,
            'cargados': cargados,
            'miniaturas': miniaturas[:4],
            'consolidado': bool(avance.get('cubierto')),
        }

    @api.model
    def expedientes_listar(self, vista='recepcion', busqueda='', offset=0):
        Expediente = self._ex_modelo()
        vista = 'aprobados' if vista == 'aprobados' else 'recepcion'
        dominio = self._ex_dominio(vista, busqueda)
        orden = 'write_date desc, id desc' if vista == 'aprobados' else 'create_date desc, id desc'
        registros = Expediente.search(dominio, order=orden, offset=int(offset or 0), limit=POR_PAGINA)
        total = Expediente.search_count(dominio)
        hoy = fields.Date.context_today(self)
        inicio_hoy = fields.Datetime.to_string(fields.Datetime.to_datetime(hoy))
        return {
            'vista': vista,
            'items': [self._ex_resumen(e) for e in registros],
            'total': total,
            'hay_mas': int(offset or 0) + len(registros) < total,
            'conteos': {
                'recepcion': Expediente.search_count(self._ex_dominio('recepcion')),
                'aprobados': Expediente.search_count(self._ex_dominio('aprobados')),
                'hoy': Expediente.search_count(self._ex_dominio('recepcion') + [('create_date', '>=', inicio_hoy)]),
            },
            'puede_aprobar': Expediente.check_access_rights('write', raise_exception=False),
        }

    @api.model
    def expedientes_detalle(self, expediente_id):
        e = self._ex_modelo().browse(int(expediente_id)).exists()
        if not e:
            raise UserError(_('El expediente ya no existe.'))
        grupos, _avance = self._documentos_expediente_grupos(e)
        consolidado = self._documento_consolidado(e)
        if consolidado and consolidado['estado'] == 'falta':
            consolidado = None
        resumen = self._ex_resumen(e)
        resumen.update({
            'grupos': grupos,
            'consolidado': consolidado,
            'datos': self._datos_expediente(e),
            'pdf': bool(not resumen['consolidado'] and self._metodo('adt.expediente', 'action_print_expediente_pdf')),
        })
        return resumen

    @api.model
    def expedientes_aprobar(self, expediente_id):
        e = self._ex_modelo().browse(int(expediente_id)).exists()
        if not e:
            raise UserError(_('El expediente ya no existe.'))
        if e.state in ESTADOS_APROBADOS:
            raise UserError(_('El expediente ya está aprobado.'))
        if e.state == 'rechazado':
            raise UserError(_('El expediente está rechazado: no se puede aprobar desde la recepción.'))
        # Mismo botón del formulario: cambia el estado y envía la notificación push a la asesora.
        e.action_mark_completo()
        return True
