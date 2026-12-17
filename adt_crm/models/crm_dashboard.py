# -*- coding: utf-8 -*-
"""Resumen del pipeline: lo usan el Dashboard Ejecutivo y el inicio de la app de asesoras."""
from collections import Counter
from datetime import timedelta

from odoo import api, fields, models

from .crm_lead import CANALES
from .crm_stage import ETAPAS


def _pct(parte, total):
    return round(100.0 * parte / total, 1) if total else 0.0


class AdtCrmDashboard(models.AbstractModel):
    _name = 'adt.crm.dashboard'
    _description = 'Resumen del pipeline comercial'

    @api.model
    def get_dashboard_data(self, user_id=None):
        """Si se indica `user_id`, solo cuenta las oportunidades de esa asesora."""
        Lead = self.env['crm.lead'].with_context(active_test=False)
        hoy = fields.Date.context_today(self)
        ahora = fields.Datetime.now()
        alcance = [('type', '=', 'opportunity')]
        if user_id:
            alcance.append(('user_id', '=', user_id))

        abiertas = Lead.search(alcance + [('active', '=', True), ('stage_id.is_won', '=', False)])
        por_etapa = {}
        for lead in abiertas:
            clave = lead.stage_id.adt_clave or 'otra'
            dato = por_etapa.setdefault(clave, {'n': 0, 'monto': 0.0})
            dato['n'] += 1
            dato['monto'] += lead.expected_revenue
        Stage = self.env['crm.stage']
        etapas = []
        for clave, nombre in ETAPAS:
            if clave == 'ganado':
                continue
            stage = Stage.search([('adt_clave', '=', clave)], limit=1)
            dato = por_etapa.get(clave, {'n': 0, 'monto': 0.0})
            etapas.append({'clave': clave, 'nombre': stage.name or nombre, 'n': dato['n'], 'monto': dato['monto']})

        hace30 = ahora - timedelta(days=30)
        hace90 = ahora - timedelta(days=90)
        cerradas_90 = Lead.search(alcance + [('date_closed', '>=', hace90)])
        ganadas_90 = cerradas_90.filtered(lambda l: l.active and l.stage_id.is_won)
        perdidas_90 = cerradas_90.filtered(lambda l: not l.active)
        nuevas_30 = Lead.search(alcance + [('create_date', '>=', hace30)])

        etiquetas_canal = dict(CANALES)
        canales = Counter(nuevas_30.mapped(lambda l: l.adt_canal or 'sin_canal'))
        ganadas_canal = Counter(l.adt_canal or 'sin_canal' for l in nuevas_30
                                if l.active and l.stage_id.is_won)
        motivos = Counter(perdidas_90.mapped(lambda l: l.lost_reason.name or 'Sin motivo'))

        Activity = self.env['mail.activity']
        dominio_act = [('res_model', '=', 'crm.lead')]
        if user_id:
            dominio_act.append(('user_id', '=', user_id))

        en_pausa = abiertas.filtered(lambda l: l.adt_pausa_hasta and l.adt_pausa_hasta >= hoy)
        con_accion = abiertas.filtered(lambda l: l.activity_ids or l in en_pausa)
        bandeja = 0 if user_id else Lead.search_count([('type', '=', 'opportunity'), ('active', '=', True),
                                                      ('stage_id.is_won', '=', False), ('user_id', '=', False)])
        comisiones = 0 if user_id else Lead.search_count([('type', '=', 'opportunity'),
                                                         ('adt_comision_estado', '=', 'pendiente')])

        return {
            'en_pausa': len(en_pausa),
            'pct_con_accion': _pct(len(con_accion), len(abiertas)),
            'bandeja': bandeja,
            'comisiones_por_validar': comisiones,
            'etapas': etapas,
            'abiertas': len(abiertas),
            'monto_abierto': sum(abiertas.mapped('expected_revenue')),
            'nuevas_30': len(nuevas_30),
            'ganadas_30': len(ganadas_90.filtered(lambda l: l.date_closed >= hace30)),
            'perdidas_30': len(perdidas_90.filtered(lambda l: l.date_closed >= hace30)),
            'conversion_90': _pct(len(ganadas_90), len(ganadas_90) + len(perdidas_90)),
            'por_canal_30': sorted(({
                'canal': c, 'nombre': etiquetas_canal.get(c, 'Sin canal'),
                'n': n, 'ganadas': ganadas_canal.get(c, 0),
            } for c, n in canales.items()), key=lambda x: -x['n']),
            'motivos_perdida_90': [{'motivo': m, 'n': n} for m, n in motivos.most_common(5)],
            'sin_contactar': Lead.search_count(Lead._adt_dominio_sin_contactar() + alcance[1:]),
            'estancadas': Lead.search_count(Lead._adt_dominio_estancadas() + alcance[1:]),
            'actividades_vencidas': Activity.search_count(dominio_act + [('date_deadline', '<', hoy)]),
            'actividades_hoy': Activity.search_count(dominio_act + [('date_deadline', '=', hoy)]),
        }
