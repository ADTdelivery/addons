# -*- coding: utf-8 -*-
from odoo import api, models

from odoo.addons.adt_dashboard_ceo.models.ceo_dashboard import _n

# La pantalla del CRM es la de Flota 360; el pipeline nativo queda de respaldo si no está instalada.
ACCION_FLOTA_360 = 'adt_flota_360.action_flota_360_crm'
ACCION_PIPELINE = 'adt_crm.action_adt_crm_pipeline'
ORDEN_ALERTAS = {'bad': 0, 'warn': 1, 'info': 2, 'ok': 3}


class AdtCeoDashboard(models.AbstractModel):
    _inherit = 'adt.ceo.dashboard'

    @api.model
    def get_dashboard_data(self):
        data = super().get_dashboard_data()
        crm = self._fuente('adt.crm.dashboard', sudo=True)
        data['crm'] = crm
        accion = ACCION_FLOTA_360 if self.env.ref(ACCION_FLOTA_360, raise_if_not_found=False) else ACCION_PIPELINE
        data['acciones'] = dict(data['acciones'], crm=accion, ventas=accion)
        if crm:
            data['alertas'] = sorted(data['alertas'] + self._alertas_crm(crm),
                                     key=lambda a: ORDEN_ALERTAS[a['nivel']])
        return data

    def _alertas_crm(self, crm):
        alertas = []
        if crm['sin_contactar']:
            alertas.append({'nivel': 'warn', 'area': 'ventas',
                            'titulo': _n(crm['sin_contactar'], 'prospecto sin contactar', 'prospectos sin contactar'),
                            'texto': 'Llegaron y nadie los llamó todavía. Cada día que pasa es más difícil cerrar.'})
        if crm['estancadas']:
            alertas.append({'nivel': 'warn', 'area': 'ventas',
                            'titulo': _n(crm['estancadas'], 'oportunidad estancada', 'oportunidades estancadas'),
                            'texto': 'Sin cambio de etapa ni próxima acción programada.'})
        cerradas = crm['ganadas_30'] + crm['perdidas_30']
        if cerradas >= 10 and crm['conversion_90'] < 25:
            alertas.append({'nivel': 'info', 'area': 'ventas',
                            'titulo': 'Se cierra %.0f%% de las oportunidades' % crm['conversion_90'],
                            'texto': 'Revisa los motivos de pérdida para ver dónde se caen.'})
        return alertas
