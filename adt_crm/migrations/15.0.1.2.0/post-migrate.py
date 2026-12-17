# -*- coding: utf-8 -*-
"""La protección del prospecto se cuenta desde el último contacto o la asignación. Las
oportunidades abiertas que ya tenían vendedor no tienen esa fecha: se toma la de hoy para que
no vuelvan todas a la bandeja la primera noche. Además, cada oportunidad abierta con vendedor
y sin próxima acción recibe la sugerida para su etapa."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE crm_lead l
           SET adt_fecha_asignacion = NOW() AT TIME ZONE 'UTC'
          FROM crm_stage s
         WHERE s.id = l.stage_id
           AND l.user_id IS NOT NULL
           AND l.active
           AND NOT COALESCE(s.is_won, FALSE)
           AND l.adt_fecha_asignacion IS NULL
    """)
    cr.execute("""
        INSERT INTO adt_crm_lead_asignados_rel (lead_id, user_id)
        SELECT id, user_id FROM crm_lead WHERE user_id IS NOT NULL
        ON CONFLICT DO NOTHING
    """)
    env = api.Environment(cr, SUPERUSER_ID, {})
    env['crm.lead'].search([
        ('type', '=', 'opportunity'), ('user_id', '!=', False), ('stage_id.is_won', '=', False),
    ])._adt_asegurar_proxima_accion()
