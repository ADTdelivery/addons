{
    "name": "ADT Clientes Extension",
    "version": "15.0.2.0.0",
    "summary": "Cliente ADT: reglas únicas de documento, nombres, teléfono y ubigeo",
    "description": """
Punto de entrada único para registrar clientes (res.partner.adt_guardar_cliente) y reglas
aplicadas en create/write: documento -> vat y tipo DNI/CE, nombre desde nombres y apellidos,
teléfonos normalizados, ubicación derivada del distrito (ubigeo INEI). Consulta de DNI/CE con
json.pe, saneamiento de datos existentes.
""",
    "category": "Custom",
    "author": "Generated",
    "depends": ["base", "contacts", "contacto_addons", "l10n_pe"],
    "external_dependencies": {"python": ["requests"]},
    "data": [
        'security/ir.model.access.csv',
        'data/ir_config_parameter.xml',
        'views/res_partner_view.xml',
        'views/saneamiento_views.xml',
    ],
    "installable": True,
    "application": False,
}
