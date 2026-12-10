# -*- coding: utf-8 -*-
{
    'name': 'ADT CRM en el Dashboard Ejecutivo',
    'version': '15.0.1.1.0',
    'category': 'Productivity',
    'summary': 'Agrega el embudo comercial (adt_crm) al Dashboard Ejecutivo',
    'description': """
Puente entre adt_crm y adt_dashboard_ceo: se instala solo cuando ambos están instalados.
Agrega un indicador de pipeline, la tarjeta "Embudo comercial" y alertas de prospectos sin
contactar y oportunidades estancadas.
    """,
    'author': 'CM Innovación',
    'depends': ['adt_crm', 'adt_dashboard_ceo'],
    'assets': {
        'web.assets_backend': [
            'adt_crm_dashboard_ceo/static/src/js/ceo_dashboard_crm.js',
        ],
    },
    'auto_install': True,
    'installable': True,
    'license': 'LGPL-3',
}
