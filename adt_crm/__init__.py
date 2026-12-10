# -*- coding: utf-8 -*-
from . import controllers
from . import models
from . import wizard

from odoo import SUPERUSER_ID, api


def post_init_hook(cr, registry):
    """Deja solo las etapas de ADT.

    El módulo `crm` crea New / Qualified / Proposition / Won. Si alguna ya tiene
    oportunidades (CRM usado antes de instalar este módulo) se conserva, para no perder datos.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    Lead = env['crm.lead'].with_context(active_test=False)
    for xmlid in ('crm.stage_lead1', 'crm.stage_lead2', 'crm.stage_lead3', 'crm.stage_lead4'):
        stage = env.ref(xmlid, raise_if_not_found=False)
        if stage and not stage.adt_clave and not Lead.search_count([('stage_id', '=', stage.id)]):
            stage.unlink()
