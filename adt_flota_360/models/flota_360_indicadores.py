# -*- coding: utf-8 -*-
"""Sección «Indicadores» de la vista SAT (acción JS: adt_flota_360_indicadores).

Solo lo que se usa para decidir: cuánto se debe, cuánto está en riesgo de captura, qué entró y
qué se pagó, y qué papeletas pagar primero. La vista filtra por razón social en el navegador.
"""
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .flota_360 import PAPELETA_DIAS_ALERTA, nivel_sat

GRUPO_GERENCIA = 'adt_comercial.group_access_adt_comercial_gerencia'
DIAS_NUEVAS = 7
# Orden de prioridad de una papeleta pendiente (menor = más urgente).
PRIORIDAD = {'coactiva': 0, 'cautelar': 1, 'semana': 2, 'pendiente': 3}


class AdtFlota360Indicadores(models.AbstractModel):
    _inherit = 'adt.flota360'

    @api.model
    def indicadores(self):
        """Papeletas pendientes (de la más a la menos urgente) y las pagadas este mes."""
        if not self.env.user.has_group(GRUPO_GERENCIA):
            raise AccessError(_('Solo gerencia puede ver los indicadores del SAT.'))
        hoy = fields.Date.context_today(self)
        Sat = self._modelo('adt.papeleta.sat', 'vehicle_id', 'estado_pago', 'fecha_infraccion', 'deuda')
        if Sat is None:
            return {'disponible': False}
        filas = Sat.search_read([], [
            'name', 'placa', 'vehicle_id', 'fecha_infraccion', 'primera_vez_visto', 'ultima_vez_visto',
            'resuelta_en', 'importe', 'deuda', 'estado_sat', 'estado_pago'])
        razon = self._rep_razon_de({self._id(r['vehicle_id']) for r in filas})
        clientes = self._nombres_clientes({r['vehicle_id'][0] for r in filas if r['vehicle_id']})
        pendientes, pagadas = [], []
        # Las que aparecieron en el último reporte llevan la marca «Nueva».
        ultimo = datetime.combine(self._rep_ultimo_dia(), time.min) + timedelta(hours=1)
        for r in filas:
            vid = self._id(r['vehicle_id'])
            vista = self._sat_fecha(r['primera_vez_visto'])
            if r['estado_pago'] != 'pendiente':
                pagada_el = self._sat_fecha(r['resuelta_en'] or r['ultima_vez_visto'])
                if pagada_el and pagada_el >= hoy.replace(day=1):
                    pagadas.append({'id': r['id'], 'razon': razon.get(vid) or '', 'monto': r['importe'] or 0.0})
                continue
            desde = r['fecha_infraccion'] or vista
            dias = (hoy - desde).days if desde else 0
            pendientes.append({
                'id': r['id'], 'numero': r['name'], 'placa': r['placa'] or '', 'vehicle_id': vid,
                'cliente': clientes.get(vid, ''), 'razon': razon.get(vid) or '',
                'estado': r['estado_sat'] or _('Pendiente'), 'nivel': nivel_sat(r['estado_sat']),
                'tipo': self._sat_tipo(r, dias), 'dias': dias, 'monto': r['deuda'] or r['importe'] or 0.0,
                'marca': bool(r['primera_vez_visto'] and r['primera_vez_visto'] >= ultimo),
                'nueva': bool(vista and vista > hoy - timedelta(days=DIAS_NUEVAS)),
            })
        pendientes.sort(key=lambda r: (PRIORIDAD[r['tipo']], -r['dias'], -r['monto']))
        return {'disponible': True, 'fecha': fields.Date.to_string(hoy), 'razones': self._rep_razones(),
                'pendientes': pendientes, 'pagadas': pagadas}

    # ------------------------------------------------------------------

    def _sat_fecha(self, valor):
        return fields.Datetime.context_timestamp(self, valor).date() if valor else False

    def _sat_tipo(self, fila, dias):
        """coactiva, cautelar, semana o pendiente (ver PRIORIDAD)."""
        texto = (fila['estado_sat'] or '').lower()
        if 'coactiv' in texto:
            return 'coactiva'
        if nivel_sat(fila['estado_sat']) == 'critico':
            return 'cautelar'  # medida cautelar, embargo, orden de captura
        return 'semana' if dias > PAPELETA_DIAS_ALERTA else 'pendiente'

    def _nombres_clientes(self, vehicle_ids):
        Vehicle = self.env['fleet.vehicle']
        if 'driver_id' not in Vehicle._fields:
            return {}
        return {v['id']: self._m2o(v['driver_id']) for v in Vehicle.browse(list(vehicle_ids)).read(['driver_id'])}
