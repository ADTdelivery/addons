# -*- coding: utf-8 -*-
{
    'name': 'ADT Flota 360',
    'version': '15.0.1.25.0',
    'category': 'Human Resources/Fleet',
    'summary': 'Vista unificada del vehículo: buscador por placa, cliente o documento y estado de todos los módulos',
    'description': """
Flota 360
=========
Una sola pantalla para encontrar un vehículo (placa, chasis, motor, nombre,
DNI/RUC o teléfono del cliente) y ver de un vistazo su estado en cada módulo:

* Cuentas y cuotas (adt_comercial)
* Papeletas del SAT Lima: estado de pago y días (adt_papeletas)
* Vista SAT con un reporte diario de papeletas: placas con papeletas nuevas, placas que ya
  tenían y las que dejaron de figurar, por razón social, con buscador, días anteriores y PDF
* GPS / Traccar (adt_traccar_device, adt_mantenimiento_preventivo)
* Trámite de placa y tracking de entrega (adt_tramite_placa, adt_tracking_moto)
* Capturas (adt_captura), con una vista paso a paso: posibles capturas (cuotas
  vencidas o papeletas SAT pendientes), captura, cobro de la intervención,
  liberación o disolución y recolocación
* Tracking de motos (adt_tracking_moto) en una sola vista: indicadores por etapa
  (Gambeta, Base, Fibra por taller, Base con fibra), tablero donde cada tarjeta
  avanza la logística e inicia el trámite de placa, detalle con los dos flujos
  y configuración (etapas, talleres de fibra, parámetros de placa) en un drawer
* Taller (maintenance_workshop)
* Monitoreo GPS: todos los dispositivos de Traccar (con o sin vehículo en Odoo,
  relacionados por placa aunque el nombre traiga texto extra), cuáles reportan y
  cuáles no y por qué, con alertas en tiempo real (webhook de Traccar + bus de
  Odoo) cuando un vehículo deja de reportar, se desconecta, lanza una alarma o
  entra/sale de una geocerca; ubicación en vivo, recorrido por fechas y geocercas
  programables publicadas en Traccar
* Carga masiva de cuotas desde el extracto bancario (Excel): reparte cada depósito
  (cuotas vencidas → moras → cuotas futuras) y deja un informe por carga para cobranzas
  (qué se cobró en cuotas y mora, quién aún debe, problemas, notas y reintentos)
* Expediente del cliente y sus documentos (adt_expedientes)
* Recepción de expedientes: bandeja con los expedientes que suben las asesoras, solo dos
  estados (Recepción y Aprobados), vista previa de imágenes y PDF y aprobación con
  notificación push a la asesora
* Planilla de pagos semanal, quincenal o mensual en dos bloques (sueldo fijo; básico y
  comisiones): el periodo se crea solo, se ajustan días, comisiones y descuentos y se paga a
  todos o uno por uno; adelantos y préstamos programados (en qué periodo y en cuántas
  partes), faltas, PDF del periodo y reportes por periodo, trabajador y concepto
* Transferencia vehicular: clientes que terminaron (o están por terminar) de pagar hasta que la
  moto queda a su nombre. Ciclo Por iniciar → Documentos → Levantamiento de garantía → Notaría →
  SUNARP → Entrega → Completado, con responsable y fecha límite, checklist de documentos con
  archivo (configurable y exigido por etapa), datos de notaría, SUNARP, GPS, gastos y entrega,
  bitácora (notas, llamadas, WhatsApp, visitas), acciones masivas y PDF: ficha por cliente
  (una o muchas) y hoja de tareas por responsable
* CRM comercial (adt_crm): tablero de oportunidades por etapa (Nuevo → Contactado → Simulado →
  Evaluación → Expediente → Aprobado) con arrastrar y soltar o en lista, indicadores del embudo,
  filtros (sin contactar, estancadas, actividades vencidas), y ficha con datos del prospecto,
  simulaciones, Sentinel, expediente y cuenta, actividades y bitácora; Equipo (ventas, comisiones y
  cartera por asesora, reasignar) y Ajustes (ritmo por etapa, motivos de pérdida y reglas)
* Contactos: la lista de personas y empresas con buscador, cuántos tienen datos incompletos o el
  documento sin verificar, y el alta y la edición en un formulario que consulta primero el DNI / CE

Cada módulo es opcional: si no está instalado, su sección no se muestra.
La ficha del vehículo se abre a pantalla completa con un menú por áreas
(cliente, crédito y cobranza, vehículo) y el recorrido del vehículo desde el
expediente hasta la cobranza. Las operaciones frecuentes son nativas de la
vista: registrar papeletas, capturas y órdenes de taller, editar vehículo y
cliente, crear expedientes, subir y revisar documentos, y crear la cuenta con
su cronograma. Los pagos de cuota, mora y varias cuotas usan popups JavaScript nativos,
con las validaciones y el registro contable de ADT Comercial.
    """,
    'author': 'CM Innovación',
    'depends': ['base', 'web', 'bus', 'mail', 'fleet', 'adt_comercial', 'adt_clientes_extension'],
    'data': [
        'security/cartera_security.xml',
        'security/planilla_security.xml',
        'security/ir.model.access.csv',
        'views/flota_360_views.xml',
        'views/flota_360_gps_views.xml',
        'data/flota_360_gps_cron.xml',
        'views/flota_360_planilla_views.xml',
        'report/planilla_report.xml',
        'data/flota_360_transferencias_data.xml',
        'views/flota_360_transferencias_views.xml',
        'report/transferencia_report.xml',
        'report/papeletas_report.xml',
        'views/flota_360_crm_views.xml',
        'views/flota_360_contactos_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'adt_flota_360/static/src/scss/flota_360.scss',
            'adt_flota_360/static/src/js/adt_exito.js',
            'adt_flota_360/static/src/scss/adt_exito.scss',
            'adt_flota_360/static/src/js/flota_360.js',
            'adt_flota_360/static/src/js/pagos.js',
            'adt_flota_360/static/src/scss/pagos.scss',
            'adt_flota_360/static/src/js/carteras.js',
            'adt_flota_360/static/src/scss/carteras.scss',
            'adt_flota_360/static/src/js/cobranza_rentabilidad.js',
            'adt_flota_360/static/src/scss/cobranza_rentabilidad.scss',
            'adt_flota_360/static/src/js/flota_360_reporte_sat.js',
            'adt_flota_360/static/src/js/flota_360_consultas_sat.js',
            'adt_flota_360/static/src/js/flota_360_capturas_sat.js',
            'adt_flota_360/static/src/js/flota_360_indicadores.js',
            'adt_flota_360/static/src/scss/flota_360_indicadores.scss',
            'adt_flota_360/static/src/scss/flota_360_reporte_sat.scss',
            'adt_flota_360/static/src/js/flota_360_capturas.js',
            'adt_flota_360/static/src/scss/flota_360_capturas.scss',
            'adt_flota_360/static/src/js/flota_360_tracking.js',
            'adt_flota_360/static/src/scss/flota_360_tracking.scss',
            'adt_flota_360/static/src/js/flota_360_carga_pdf.js',
            'adt_flota_360/static/src/scss/flota_360_carga_pdf.scss',
            'adt_flota_360/static/src/js/flota_360_carga_cuotas.js',
            'adt_flota_360/static/src/scss/flota_360_carga_cuotas.scss',
            'adt_flota_360/static/src/js/flota_360_gps_mapa.js',
            'adt_flota_360/static/src/js/flota_360_gps.js',
            'adt_flota_360/static/src/js/flota_360_gps_alertas.js',
            'adt_flota_360/static/src/scss/flota_360_gps.scss',
            'adt_flota_360/static/src/js/flota_360_planilla.js',
            'adt_flota_360/static/src/scss/flota_360_planilla.scss',
            'adt_flota_360/static/src/js/flota_360_expedientes.js',
            'adt_flota_360/static/src/scss/flota_360_expedientes.scss',
            'adt_flota_360/static/src/js/flota_360_transferencias.js',
            'adt_flota_360/static/src/scss/flota_360_transferencias.scss',
            'adt_flota_360/static/src/js/flota_360_crm.js',
            'adt_flota_360/static/src/scss/flota_360_crm.scss',
            'adt_flota_360/static/src/js/flota_360_contactos.js',
            'adt_flota_360/static/src/scss/flota_360_contactos.scss',
        ],
        'web.assets_qweb': [
            'adt_flota_360/static/src/xml/flota_360.xml',
            'adt_flota_360/static/src/xml/cobranza_rentabilidad.xml',
            'adt_flota_360/static/src/xml/flota_360_indicadores.xml',
            'adt_flota_360/static/src/xml/flota_360_capturas.xml',
            'adt_flota_360/static/src/xml/flota_360_carga_pdf.xml',
            'adt_flota_360/static/src/xml/flota_360_carga_cuotas.xml',
            'adt_flota_360/static/src/xml/flota_360_gps.xml',
            'adt_flota_360/static/src/xml/flota_360_planilla.xml',
            'adt_flota_360/static/src/xml/flota_360_expedientes.xml',
            'adt_flota_360/static/src/xml/flota_360_transferencias.xml',
            'adt_flota_360/static/src/xml/flota_360_crm.xml',
            'adt_flota_360/static/src/xml/flota_360_contactos.xml',
        ],
    },
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}
