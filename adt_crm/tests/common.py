# -*- coding: utf-8 -*-


def aislar_datos(env):
    """Las pruebas corren sobre bases con datos reales (o de desarrollo): oportunidades
    abiertas o clientes con los mismos documentos y celulares de las pruebas las harían
    fallar por duplicado. Dentro de la transacción de la prueba (que se revierte) se
    archivan las oportunidades existentes, se liberan los documentos de prueba y se quita la
    configuración de reparto."""
    env.cr.execute("UPDATE crm_lead SET active = FALSE WHERE active")
    env.cr.execute("""
        UPDATE res_partner SET document_number = 'T' || id, vat = NULL
         WHERE document_number IN ('45678912', '70123456', '11223344', '55667788', '40404040', '12312312')
            OR vat IN ('45678912', '70123456', '11223344', '55667788', '40404040', '12312312')
    """)
    env.cr.execute("""
        UPDATE res_partner SET mobile = NULL, phone = NULL
         WHERE regexp_replace(COALESCE(mobile, '') || COALESCE(phone, ''), '\\D', '', 'g')
               ~ '(987654321|976543210|955667788|912345678|912312312|999888777|911222333|922333444|9334445)'
    """)
    env.cr.execute("""
        DELETE FROM ir_config_parameter
         WHERE key IN ('adt_crm.equipo_entrante_id', 'adt_crm.reparto_manual')
            -- Reglas comerciales: las pruebas parten de los valores por defecto.
            OR key IN ('adt_crm.max_intentos', 'adt_crm.dias_extra_pausa', 'adt_crm.dias_aviso_proteccion',
                       'adt_crm.proteccion_pausada', 'adt_crm.comision_solo_prospecto_previo',
                       'adt_crm.dias_proteccion', 'adt_crm.plazos_simulacion', 'adt_crm.pausa_max_dias')
    """)
    env['base'].invalidate_cache()
