# -*- coding: utf-8 -*-
"""Planilla siempre abierta: los préstamos pasan a «adelantos y préstamos» con número de partes y
periodo desde el que se descuentan, y el estado y el nombre de la planilla se calculan."""
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    cr.execute("""
        UPDATE adt_planilla_prestamo
           SET cuotas = GREATEST(1, CEIL(monto_total / NULLIF(cuota, 0))),
               fecha_descuento = fecha
    """)
    env = api.Environment(cr, SUPERUSER_ID, {})
    Planilla, Prestamo = env['adt.planilla'], env['adt.planilla.prestamo']
    planillas, prestamos = Planilla.search([]), Prestamo.search([])
    for campo in ('name', 'estado'):
        env.add_to_compute(Planilla._fields[campo], planillas)
    env.add_to_compute(Prestamo._fields['cuota'], prestamos)
    planillas.flush()
    prestamos.flush()
