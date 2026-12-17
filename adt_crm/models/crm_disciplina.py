# -*- coding: utf-8 -*-
from odoo import fields, models, tools


class AdtCrmDisciplina(models.Model):
    """Disciplina de seguimiento por vendedor (vista SQL, solo lectura).

    La regla es que toda oportunidad abierta tenga una próxima acción o esté en pausa. El
    supervisor revisa aquí, cada semana, quién se está quedando sin seguimiento.
    """
    _name = 'adt.crm.disciplina'
    _description = 'Disciplina de seguimiento por vendedor'
    _auto = False
    _order = 'vencidas desc, sin_accion desc, abiertas desc'
    _rec_name = 'user_id'

    user_id = fields.Many2one('res.users', string='Vendedor', readonly=True)
    abiertas = fields.Integer(string='Abiertas', readonly=True)
    con_accion = fields.Integer(string='Con próxima acción o en pausa', readonly=True)
    sin_accion = fields.Integer(string='Sin próxima acción', readonly=True)
    vencidas = fields.Integer(string='Con acción vencida', readonly=True)
    para_hoy = fields.Integer(string='Para hoy', readonly=True)
    en_pausa = fields.Integer(string='En pausa', readonly=True)
    sin_contactar = fields.Integer(string='Nuevas sin ningún intento', readonly=True)
    ganadas_30 = fields.Integer(string='Ganadas (30 días)', readonly=True)
    perdidas_30 = fields.Integer(string='Perdidas (30 días)', readonly=True)
    pct_con_accion = fields.Float(string='% con próxima acción', readonly=True, group_operator='avg')

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        abierta = "active AND NOT COALESCE(is_won, FALSE)"
        con_accion = "(proxima IS NOT NULL OR COALESCE(adt_pausa_hasta >= CURRENT_DATE, FALSE))"
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW {tabla} AS (
                WITH act AS (
                    SELECT res_id, MIN(date_deadline) AS proxima
                      FROM mail_activity
                     WHERE res_model = 'crm.lead'
                  GROUP BY res_id
                ), base AS (
                    SELECT l.user_id, l.active, s.is_won, s.adt_clave, l.adt_pausa_hasta,
                           l.adt_ultimo_intento, l.date_closed, l.probability, a.proxima
                      FROM crm_lead l
                 LEFT JOIN crm_stage s ON s.id = l.stage_id
                 LEFT JOIN act a ON a.res_id = l.id
                     WHERE l.type = 'opportunity' AND l.user_id IS NOT NULL
                )
                SELECT user_id AS id,
                       user_id,
                       COUNT(*) FILTER (WHERE {abierta}) AS abiertas,
                       COUNT(*) FILTER (WHERE {abierta} AND {con_accion}) AS con_accion,
                       COUNT(*) FILTER (WHERE {abierta} AND NOT {con_accion}) AS sin_accion,
                       COUNT(*) FILTER (WHERE {abierta} AND proxima < CURRENT_DATE) AS vencidas,
                       COUNT(*) FILTER (WHERE {abierta} AND proxima = CURRENT_DATE) AS para_hoy,
                       COUNT(*) FILTER (WHERE {abierta} AND {con_accion} AND proxima IS NULL) AS en_pausa,
                       COUNT(*) FILTER (WHERE {abierta} AND adt_clave = 'nuevo' AND adt_ultimo_intento IS NULL)
                           AS sin_contactar,
                       COUNT(*) FILTER (WHERE active AND COALESCE(is_won, FALSE)
                                          AND date_closed >= NOW() - INTERVAL '30 days') AS ganadas_30,
                       COUNT(*) FILTER (WHERE NOT active AND probability = 0
                                          AND date_closed >= NOW() - INTERVAL '30 days') AS perdidas_30,
                       ROUND(100.0 * COUNT(*) FILTER (WHERE {abierta} AND {con_accion})
                             / NULLIF(COUNT(*) FILTER (WHERE {abierta}), 0), 1) AS pct_con_accion
                  FROM base
              GROUP BY user_id
            )
        """.format(tabla=self._table, abierta=abierta, con_accion=con_accion))
