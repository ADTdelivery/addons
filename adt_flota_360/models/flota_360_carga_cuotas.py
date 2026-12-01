# -*- coding: utf-8 -*-
"""Carga masiva de cuotas (acción JS: adt_flota_360_carga_cuotas).

Vista de Flota 360 sobre la carga de extractos bancarios de adt_comercial
(adt.comercial.carga.cuotas): subir el Excel, ver el informe de cada carga (qué se pagó en
cuotas y en mora, quién aún debe y qué filas tuvieron problema), buscar y filtrar, dejar
notas, reintentar filas corregidas y ver los clientes con cuotas atrasadas que no pagaron.
"""
import json

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.adt_comercial.models.carga_cuotas import REINTENTABLES

GRUPOS = ('adt_comercial.group_access_adt_comercial', 'adt_comercial.group_access_adt_cobranzas',
          'adt_comercial.group_access_adt_comercial_gerencia')
MAX_CARGAS = 60


class AdtFlota360CargaCuotas(models.AbstractModel):
    _inherit = 'adt.flota360'

    def _cc_check(self):
        if not any(self.env.user.has_group(g) for g in GRUPOS):
            raise AccessError(_('No tienes acceso a la carga masiva de cuotas.'))
        return self.env['adt.comercial.carga.cuotas']

    def _cc_carga(self, carga_id):
        carga = self._cc_check().browse(int(carga_id)).exists()
        if not carga:
            raise UserError(_('La carga ya no existe.'))
        return carga

    def _cc_linea(self, linea_id):
        linea = self.env['adt.comercial.carga.cuotas.linea'].browse(int(linea_id)).exists()
        if not linea:
            raise UserError(_('La fila ya no existe.'))
        self._cc_carga(linea.carga_id.id)
        return linea

    @staticmethod
    def _cc_fecha(f):
        return fields.Date.to_string(f) if f else ''

    def _cc_linea_dict(self, l):
        p, c, v = l.partner_id, l.cuenta_id, l.vehiculo_id
        return {
            'id': l.id, 'fila': l.fila, 'fecha': self._cc_fecha(l.fecha_pago), 'fecha_texto': l.fecha_texto or '',
            'descripcion': l.descripcion or '', 'moneda': l.moneda or '', 'monto': l.monto,
            'operacion': l.numero_operacion or '',
            'tipo_doc': l.tipo_doc or '', 'documento': l.documento or '', 'placa': l.placa or '',
            'cliente': p.display_name or '', 'partner_id': p.id or False,
            'cuenta': c.reference_no or c.display_name or '', 'cuenta_id': c.id or False,
            'vehiculo_id': v.id or False, 'vehiculo': v.license_plate or v.display_name or '',
            'estado': l.estado, 'motivo': l.motivo or '',
            'motivo_txt': dict(l._fields['motivo'].selection).get(l.motivo, '') if l.motivo else '',
            'mensaje': l.mensaje or '', 'detalle': json.loads(l.detalle or '[]'),
            'capital': l.capital_pagado, 'mora': l.mora_pagada,
            'mora_generada': l.mora_generada, 'adelanto': l.adelanto, 'excedente': l.excedente,
            'deuda_vencida': l.deuda_vencida, 'cuotas_vencidas': l.cuotas_vencidas,
            'mora_pendiente': l.mora_pendiente, 'atencion': l.requiere_atencion,
            'nota': l.nota or '', 'resuelto': l.resuelto, 'resuelto_por': l.resuelto_por.name or '',
            'intentos': l.intentos, 'monto_texto': l.monto_texto or '',
            'reintentable': l.estado == 'problema' and l.motivo in REINTENTABLES,
        }

    def _cc_carga_dict(self, c, lineas=True):
        d = {
            'id': c.id, 'name': c.name, 'archivo': c.nombre_archivo or '',
            'autor': c.user_id.name or '', 'fecha': fields.Datetime.to_string(c.create_date),
            'desde': self._cc_fecha(c.fecha_desde), 'hasta': self._cc_fecha(c.fecha_hasta),
            'nota': c.nota or '', 'revisado': c.revisado, 'revisado_por': c.revisado_por.name or '',
            'revisado_fecha': fields.Datetime.to_string(c.revisado_fecha) if c.revisado_fecha else '',
            'totales': {
                'filas': c.total_filas, 'pagado': c.total_pagado, 'debe': c.total_debe,
                'problema': c.total_problema, 'egreso': c.total_egreso, 'omitido': c.total_omitido,
                'por_procesar': c.total_por_procesar,
                'atencion': c.total_pendiente_atencion,
                'depositos': c.monto_depositos, 'capital': c.monto_capital, 'mora': c.monto_mora,
                'adelanto': c.monto_adelanto, 'excedente': c.monto_excedente,
                'sin_aplicar': c.monto_sin_aplicar, 'egresos': c.monto_egresos,
            },
        }
        if lineas:
            d['lineas'] = [self._cc_linea_dict(l) for l in c.linea_ids]
        return d

    # ------------------------------------------------------------------ API de la vista

    @api.model
    def cc_historial(self):
        return [self._cc_carga_dict(c, lineas=False) for c in self._cc_check().search([], limit=MAX_CARGAS)]

    @api.model
    def cc_carga(self, carga_id):
        return self._cc_carga_dict(self._cc_carga(carga_id))

    @api.model
    def cc_importar(self, nombre, datos):
        """Crea la carga con sus filas en cola; la vista las procesa con cc_procesar."""
        carga = self._cc_check().importar(datos, nombre)
        return self._cc_carga_dict(carga)

    @api.model
    def cc_procesar(self, carga_id, limite=20):
        """Aplica la siguiente tanda de filas en cola (cada llamada se guarda por separado)."""
        carga = self._cc_carga(carga_id)
        lineas = carga.procesar_tanda(limite)
        return {'lineas': [self._cc_linea_dict(l) for l in lineas],
                'carga': self._cc_carga_dict(carga, lineas=False)}

    @api.model
    def cc_reintentar(self, linea_id, documento=None, fecha=None):
        linea = self._cc_linea(linea_id)
        linea.action_reintentar(documento=(documento or '').strip() or None, fecha=fecha or None)
        return {'linea': self._cc_linea_dict(linea), 'carga': self._cc_carga_dict(linea.carga_id, lineas=False)}

    @api.model
    def cc_nota(self, linea_id, nota=None, resuelto=None):
        linea = self._cc_linea(linea_id)
        linea.action_nota(nota=nota, resuelto=resuelto)
        return {'linea': self._cc_linea_dict(linea), 'carga': self._cc_carga_dict(linea.carga_id, lineas=False)}

    @api.model
    def cc_revisar(self, carga_id, revisado=True, nota=None):
        carga = self._cc_carga(carga_id)
        carga.action_marcar_revisado(revisado=bool(revisado), nota=nota)
        return self._cc_carga_dict(carga, lineas=False)

    @api.model
    def cc_sin_pago(self, carga_id):
        return self._cc_carga(carga_id).clientes_sin_pago()

    @api.model
    def cc_excel(self, carga_id):
        """URL de descarga del Excel original de la carga."""
        carga = self._cc_carga(carga_id)
        if not carga.archivo:
            return False
        return '/web/content/adt.comercial.carga.cuotas/%s/archivo/%s?download=true' % (
            carga.id, carga.nombre_archivo or 'carga.xlsx')
