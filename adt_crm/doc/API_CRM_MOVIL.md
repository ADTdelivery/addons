# API del CRM para la app de asesoras (`adt_crm`)

Base: `/adt_crm/mobile`. Todas las rutas son **POST JSON-RPC**:

```http
POST /adt_crm/mobile/lead/list
Authorization: Bearer <token de /adt_expedientes/mobile/token/create>
Content-Type: application/json

{"jsonrpc": "2.0", "params": {"estado": "abierta", "pagina": 1}}
```

Respuesta (dentro de `result`):

```json
{"success": true, "data": ..., "meta": {...}}
{"success": false, "error": "...", "code": 401|403|404|409|422|400, "message": "texto para mostrar"}
```

- Mismo token que el resto de la app (`adt.mobile.token`).
- La asesora necesita el grupo **Ventas › Usuario: solo sus documentos**. Si no lo tiene, la respuesta es `403`.
- Con **Todos los documentos** ve las oportunidades de todo el equipo; si no, solo las suyas.
- Los campos vacíos llegan como `null`.

## Flujo recomendado en la app

```
Nuevo prospecto ─► lead/create
      │
      ├─ lead/stage  (contactado)        ← a mano
      ├─ lead/simular                    ← pasa solo a «Simulado»
      ├─ (Sentinel, como hoy)            ← pasa solo a «Evaluación»
      ├─ lead/crear_cliente              → cliente_id
      └─ /adt_expedientes/mobile/expediente/create {cliente_id}
             ← la oportunidad se enlaza sola y pasa a «Expediente en curso»
             ← aprobado / rechazado / cuenta en curso: se mueve sola
```

Las etapas `expediente`, `aprobado` y `ganado` **no** se mueven desde la app: las mueve el sistema.

## Objeto `oportunidad`

```json
{
  "id": 104, "nombre": "Rosa Mamani — TVS DELUXE 200CC", "contacto": "Rosa Mamani Flores",
  "documento": "70123456", "celular": "976543210", "canal": "app", "tipo": "nueva",
  "etapa": {"id": 3, "clave": "simulado", "nombre": "Simulado"},
  "estado": "abierta",                     // abierta | ganada | perdida
  "vehiculo": {"id": 1, "nombre": "TVS DELUXE 200CC"},
  "monto": 25000.0,
  "asesora": {"id": 7, "nombre": "María"},
  "cliente_id": null, "expediente_id": null, "expediente_estado": null,
  "proxima_actividad": {"fecha": "2026-12-10", "resumen": "Llamar"},
  "actualizado": "2026-12-09 15:20:00"
}
```

Con detalle (`lead/get`, y la respuesta de todas las acciones) se agregan: `nombres`,
`apellido_paterno`, `apellido_materno`, `email`, `perfil`, `inicial_disponible`,
`ingreso_estimado`, `referido_por`, `notas`, `alerta` (por ejemplo, si ya tiene un crédito activo o
está marcado «No prestar»), `motivo_perdida`, `sentinel` `{estado: vigente|vencido|sin_reporte, fecha}`,
`cuenta`, `simulaciones[]`, `actividades[]` y `historial[]` (las últimas 30 entradas).

## Rutas

| Ruta | Parámetros | Devuelve |
|---|---|---|
| `/catalogos` | — | `etapas`, `canales`, `perfiles`, `motivos_perdida`, `tipos_actividad`, `vehiculos` |
| `/resumen` | `equipo` (bool, solo supervisoras) | conteos por etapa, `sin_contactar`, `estancadas`, `actividades_hoy`, `actividades_vencidas`, conversión |
| `/lead/list` | `estado` (abierta\|ganada\|perdida\|todas), `etapa` (clave), `buscar`, `actividad` (vencidas\|hoy), `pagina`, `por_pagina` (máx. 100) | lista + `meta {pagina, por_pagina, total}` |
| `/lead/get` | `id` | oportunidad con detalle |
| `/lead/create` | `celular` o `documento` (*uno de los dos), `nombres`, `apellido_paterno`, `apellido_materno`, `nombre`, `email`, `canal` (por defecto `app`), `perfil`, `vehiculo_id`, `inicial_disponible`, `ingreso_estimado`, `referido_por_id`, `notas` | oportunidad + `duplicado` (bool). **409** si el prospecto ya lo atiende otra asesora |
| `/lead/update` | `id`, mismos campos que create (directos o en `vals`) | oportunidad |
| `/lead/stage` | `id`, `etapa`: `nuevo`\|`contactado`\|`simulado`\|`evaluacion` | oportunidad (422 para otras etapas) |
| `/lead/simular` | `id`, `plazo_meses`*, `vehiculo_id` (por defecto la moto de interés), `cuota_inicial`, `frecuencia` | `simulacion` (cuotas, `pdf_url`) + `oportunidad` |
| `/lead/crear_cliente` | `id`; opcionales: `nationality`, `ubigeo`, `street`, `occupation`, `marital_status`, `children_count` | `cliente_id` + `oportunidad`. Errores de validación: **422** con `errores[]` por campo (igual que `/partner/create`) |
| `/lead/lost` | `id`, `motivo_id`*, `nota` | oportunidad (`estado: perdida`) |
| `/lead/reopen` | `id` | oportunidad reabierta |
| `/lead/note` | `id`, `texto` | oportunidad |
| `/lead/activity` | `id`, `tipo_id`*, `fecha` (YYYY-MM-DD, por defecto hoy), `resumen`, `nota` | oportunidad |
| `/activity/done` | `activity_id`, `comentario` | oportunidad |

## Canales externos (no son de la app)

| Ruta | Uso |
|---|---|
| `POST /adt_crm/public/lead` | Formulario de la web. Envía **form-data / urlencoded o JSON con `Content-Type: text/plain`** (no `application/json`). Campos: `nombre`*, `celular`*, `dni`, `email`, `vehiculo_id`, `mensaje`, `utm_campaign`, `utm_medium`; `website` vacío (anti-bots). Dominios permitidos y límite por IP en Ajustes › CRM. |
| `GET/POST /adt_crm/webhook/meta` | Webhook de Meta para Facebook Lead Ads (`leadgen`) y WhatsApp Cloud API (`messages`). Configurar token de verificación, app secret y token de página en Ajustes › CRM. Los eventos quedan en CRM › Configuración › Eventos recibidos. |

Ejemplo del formulario web:

```js
fetch('https://ODOO/adt_crm/public/lead', {
  method: 'POST',
  headers: {'Content-Type': 'text/plain'},
  body: JSON.stringify({nombre: 'Ana', celular: '987654321', mensaje: 'Quiero la DELUXE'}),
});
```
