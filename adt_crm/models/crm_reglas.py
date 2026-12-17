# -*- coding: utf-8 -*-
"""Reglas comerciales que el administrador define en Flota 360 › CRM › Ajustes.

Todas nacen sin definir: mientras no tengan valor no exigen nada.

* Inicial mínima (% del precio) y plazos permitidos: se comprueban al simular para un prospecto.
* Vigencia de la simulación y requisitos para evaluación: se comprueban al pasar a mano a Evaluación.
* Comisión (% de lo financiado): solo para el cálculo que ve el supervisor en Equipo.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

# Datos que se pueden exigir antes de Evaluación: clave → (etiqueta, campo del prospecto).
REQUISITOS_EVALUACION = [
    ('documento', 'DNI / CE', 'adt_documento'),
    ('celular', 'Celular', 'adt_celular'),
    ('moto', 'Moto de interés', 'adt_vehiculo_id'),
    ('inicial', 'Inicial disponible', 'adt_inicial_disponible'),
    ('ingreso', 'Ingreso mensual', 'adt_ingreso_estimado'),
    ('simulacion', 'Simulación', 'adt_simulacion_ids'),
]


class CrmLeadReglas(models.Model):
    _inherit = 'crm.lead'

    @api.model
    def _adt_parametros(self):
        params = super()._adt_parametros()
        ICP = self.env['ir.config_parameter'].sudo()

        def numero(clave):
            try:
                return max(float(ICP.get_param(clave) or 0), 0.0)
            except (TypeError, ValueError):
                return 0.0

        claves = [c for c, _e, _f in REQUISITOS_EVALUACION]
        guardados = (ICP.get_param('adt_crm.requisitos_evaluacion') or '').split(',')
        params.update({
            'inicial_minima_pct': numero('adt_crm.inicial_minima_pct'),
            'vigencia_simulacion': int(numero('adt_crm.vigencia_simulacion')),
            'comision_pct': numero('adt_crm.comision_pct'),
            'requisitos_evaluacion': [c for c in claves if c in guardados],
            # Los plazos por defecto son solo los que ofrece la app; se exigen cuando se definen.
            'plazos_definidos': bool(ICP.get_param('adt_crm.plazos_simulacion')),
        })
        return params

    def _adt_simulacion_vencida(self):
        """True si la última simulación ya pasó los días de vigencia."""
        self.ensure_one()
        dias = self._adt_parametros()['vigencia_simulacion']
        ultima = self.sudo().adt_simulacion_ids.sorted('fecha', reverse=True)[:1]
        return bool(dias and ultima and ultima.fecha < fields.Datetime.now() - timedelta(days=dias))

    def _adt_validar_evaluacion(self, destino):
        """Al pasar a mano a Evaluación (o más adelante) deben estar los datos exigidos."""
        evaluacion = self._adt_etapa('evaluacion')
        if not destino or not evaluacion or destino.sequence < evaluacion.sequence:
            return
        requeridos = self._adt_parametros()['requisitos_evaluacion']
        for lead in self.filtered(lambda l: l.stage_id.sequence < evaluacion.sequence):
            faltan = [etiqueta for clave, etiqueta, campo in REQUISITOS_EVALUACION
                      if clave in requeridos and not lead.sudo()[campo]]
            if faltan:
                raise UserError(_('Antes de pasar a Evaluación falta: %s.') % ', '.join(faltan))
            if lead._adt_simulacion_vencida():
                raise UserError(_('La simulación ya venció: haz una nueva antes de pasar a Evaluación.'))


class FinancingSimulationReglas(models.Model):
    _inherit = 'financing.simulation'

    @api.constrains('lead_id', 'cuota_inicial', 'importe_financiar', 'plazo_meses')
    def _check_reglas_comerciales(self):
        params = self.env['crm.lead']._adt_parametros()
        for sim in self.filtered('lead_id'):
            minima = round(sim.importe_financiar * params['inicial_minima_pct'] / 100.0, 2)
            if minima and sim.cuota_inicial < minima - 0.005:
                raise ValidationError(_('La inicial mínima es %g%% del precio: S/ %s.') % (
                    params['inicial_minima_pct'], '{:,.2f}'.format(minima)))
            if params['plazos_definidos'] and sim.plazo_meses not in params['plazos_simulacion']:
                raise ValidationError(_('Ese plazo no está permitido. Plazos: %s meses.') % ', '.join(
                    str(p) for p in params['plazos_simulacion']))
