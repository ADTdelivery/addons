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
Nuevo prospecto ─► lead/create (ya_contactado)   ← se agenda sola la primera acción
      │
      ├─ agenda                          ← pestaña Prospectos: vencidas, hoy, sin acción, próximas
      ├─ lead/resultado                  ← después de cada contacto: avanzó / pidió tiempo /
      │                                     no contestó / no le interesa (deja lo que sigue)
      ├─ lead/simular                    ← pasa solo a «Simulado»
      ├─ (Sentinel, como hoy)            ← pasa solo a «Evaluación»
      ├─ lead/crear_cliente              → cliente_id
      └─ /adt_expedientes/mobile/expediente/create {vals: {cliente_id, …}, prospecto_id}  (prospecto_id: oportunidad desde la que se abre; sin él se busca por documento o celular)
             ← la oportunidad se enlaza sola y pasa a «Expediente en curso» (por cliente o documento;
               si se registró sin documento, por el celular y la misma asesora, y toma sus nombres)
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
  "proxima_actividad": {"id": 88, "tipo_id": 12, "tipo": "Llamar al prospecto", "fecha": "2026-12-10",
                        "resumen": "Seguimiento", "vencida": null},
  "actividad_id": 88,
  "pausa_hasta": null,                     // YYYY-MM-DD si pidió tiempo
  "intentos_sin_respuesta": 0,
  "ultimo_contacto": "2026-12-09 15:20:00",
  "ultimo_resultado": "avanzo",            // avanzo | pidio_tiempo | no_contesto | no_interesa
  "actualizado": "2026-12-09 15:20:00"
}
```

Los booleanos en `false` llegan como `null` (igual que el resto de la API de la app).

Con detalle (`lead/get`, y la respuesta de todas las acciones) se agregan: `nombres`,
`apellido_paterno`, `apellido_materno`, `email`, `perfil`, `inicial_disponible`,
`ingreso_estimado`, `referido_por`, `notas`, `alerta` (por ejemplo, si ya tiene un crédito activo o
está marcado «No prestar»), `motivo_perdida`, `sentinel` `{estado: vigente|vencido|sin_reporte, fecha}`,
`cuenta`, `simulaciones[]`, `actividades[]` `{id, tipo, resumen, fecha, nota (HTML), estado, responsable, del_vendedor,
encargada_por}` (todas las pendientes; `encargada_por` es el nombre de quien se la encargó, o `null` si la agendó el
vendedor o el sistema) y `historial[]` `{fecha, autor, tipo: nota|sistema|vendedor, texto, cambios}` (las últimas 30 entradas y todos los
cambios de vendedor, aunque sean más antiguos), además de
`sugerencia` `{tipo_id, tipo, fecha, resumen}` (la próxima acción sugerida para la etapa: con ella se
prellena el formulario de resultado), `proteccion_hasta` (UTC; si hasta entonces no hay un contacto
registrado, el prospecto vuelve a la bandeja) y `comision` `{comisionable, estado, nota}` cuando está ganada.

## Reglas de seguimiento

Todo lo de esta sección se configura sin código: **Ajustes › CRM › Reglas comerciales ADT** (también
en CRM › Configuración y en Flota 360 › CRM › «Reglas comerciales», solo administradores) y la
próxima acción de cada etapa en **Ritmo de seguimiento por etapa**. Los valores de abajo son los de
fábrica.

- Toda oportunidad abierta con vendedor tiene una **próxima acción** (o está en pausa). Al crearla,
  asignarla o cambiar de etapa sin pendiente, se agenda la sugerida para la etapa: Nuevo → llamar hoy;
  Contactado → seguimiento en 2 días; Simulado → «¿qué le pareció?» al día siguiente; Evaluación →
  avisar el resultado hoy; Expediente → pedir documentos en 2 días; Aprobado → avisar al día siguiente.
- **Comisión:** cuenta toda venta ganada del vendedor dueño, incluida la venta directa (el cliente
  llegó listo para financiar, el vendedor hizo el expediente y nadie tenía al cliente). Todas quedan
  «por validar» para el supervisor. Con «Solo comisión con prospecto previo» la venta directa no cuenta.
- **3 intentos** sin respuesta (`no_contesto`) cierran la oportunidad como «No contesta».
- **Pausa** («pidió tiempo»): hasta 90 días. En pausa no cuenta como pendiente ni estancada.
- **Dueño del prospecto:** si pasan 15 días sin un contacto registrado (avanzó o pidió tiempo), vuelve a
  la bandeja del supervisor y el vendedor recibe un aviso. Los días y plazos se cambian en Ajustes › CRM.
- **Cambio de vendedor:** si un vendedor se va (se archiva su usuario) sus oportunidades abiertas quedan
  libres: otro las toma desde la app (`/lead/disponibles`, `/lead/tomar`) o el supervisor las asigna.
  Todo cambio queda en el historial (`tipo: vendedor`): quién la tenía, quién la tiene, el motivo, lo que
  quedó pendiente y quién lo hizo. El expediente en curso pasa con el prospecto y los intentos sin
  respuesta vuelven a cero.
- **Reparto:** lo que entra por Facebook, la web o el WhatsApp de la empresa se reparte por turnos
  entre el equipo entrante. Si el vendedor no registra un intento en 2 horas hábiles, pasa al siguiente.

## Notificaciones push

Mismo servicio que los expedientes (`notification.service.url`). `data`: `type`, `lead_id`, `title`,
`message` y `deep_link`. En el celular las recibe el servicio de Firebase del host (`composeApp`), que
las pasa a `sell/presentation/crm/CrmAvisos.kt`: canal propio «Prospectos y ventas» y, al tocarlas, se
abre la app de ventas en el destino. Con la app cerrada las muestra el sistema; al tocarlas el host
reenvía el `deep_link` a la app de ventas.

`android_channel_id` (`adt_ventas_prospectos`) lo usa el relay `firebase_events` para que, con la app
cerrada, el aviso salga en el canal «Prospectos y ventas» (la app crea el canal al abrirse). Los avisos
de expedientes (`adt_expedientes`) siguen el mismo camino: `deep_link` `adt://ventas/expediente/<id>`,
canal «Expedientes de mis clientes» (`adt_ventas_expedientes`); al tocarlos se abre el expediente.

| `type` | Cuándo | `deep_link` |
|---|---|---|
| `crm_lead` | Le asignaron un prospecto (reparto, supervisor o su link) | `adt://ventas/prospecto/<id>` |
| `crm_actividad` | Otra persona le programó una actividad en un prospecto suyo | `adt://ventas/prospecto/<id>` |
| `crm_por_vencer` | Faltan 2 días para que vuelva a la bandeja | `adt://ventas/prospecto/<id>` |
| `crm_agenda` | Agenda de las 8:00, recordatorio de las 15:30 si quedan pendientes, prospecto liberado o reasignado, varios por vencer | `adt://ventas/prospectos` |
| `crm_comision` | El supervisor validó u observó una venta | `adt://ventas/mis-ventas` |

## Rutas

| Ruta | Parámetros | Devuelve |
|---|---|---|
| `/catalogos` | — | `etapas`, `canales`, `perfiles`, `motivos_perdida`, `tipos_actividad`, `acciones_vendedor` (los tipos que agenda el vendedor), `vehiculos`, `resultados`, `pausa_max_dias`, `config {dias_aviso_proteccion, max_intentos, plazos[]}` |
| `/agenda` | — | `vencidas[]`, `hoy[]`, `sin_accion[]`, `proximas[]` (7 días) y `conteos {vencidas, hoy, sin_accion, proximas, nuevos, en_pausa, abiertas, disponibles}`. Solo las del vendedor |
| `/lead/resultado` | `id`, `resultado`* (`avanzo`\|`pidio_tiempo`\|`no_contesto`\|`no_interesa`), `comentario`, `actividad_id` (la que se cierra; por defecto la más próxima). `avanzo`: `siguiente {tipo_id, fecha, resumen}` (si falta, la sugerida) y `etapa` opcional (solo hacia adelante, hasta `evaluacion`). `pidio_tiempo`: `pausa_hasta`*. `no_interesa`: `motivo_id` | oportunidad con detalle |
| `/mi_link` | — | `codigo`, `url` (…/quiero-mi-moto/CÓDIGO), `mensaje` listo para compartir |
| `/mis_ventas` | `mes` (YYYY-MM, por defecto el actual) | `ventas[] {id, contacto, vehiculo, fecha, comisionable, estado, estado_nombre, nota}` + `conteos` por estado de comisión |
| `/resumen` | `equipo` (bool, solo supervisoras) | conteos por etapa, `sin_contactar`, `estancadas`, `actividades_hoy`, `actividades_vencidas`, conversión |
| `/lead/list` | `estado` (abierta\|ganada\|perdida\|todas), `etapa` (clave), `buscar`, `actividad` (vencidas\|hoy), `pausa` (bool), `pagina`, `por_pagina` (máx. 100) | lista + `meta {pagina, por_pagina, total}` |
| `/lead/get` | `id` | oportunidad con detalle |
| `/lead/create` | `celular` o `documento` (*uno de los dos), `nombres`, `apellido_paterno`, `apellido_materno`, `nombre`, `email`, `canal` (por defecto `app`), `perfil`, `vehiculo_id`, `inicial_disponible`, `ingreso_estimado`, `referido_por_id`, `notas`, `ya_contactado` (bool: entra en «Contactado»), `siguiente {tipo_id, fecha, resumen}` | oportunidad + `duplicado` (bool). Si estaba en la bandeja (sin vendedor) pasa a quien la registra: `reclamado: true`. **409** si el prospecto ya lo atiende otra asesora |
| `/lead/parecidos` | `nombre` (nombre y apellido) y/o `celular`; `id` para excluir uno | hasta 5 prospectos de **cualquier** vendedor que podrían ser la misma persona: `{id, nombre, celular, coincide (celular\|nombre\|ambos), asesora {id, nombre}, etapa, estado, fecha (último contacto o registro, UTC), visible}`. Tolera tildes, orden y errores de escritura. Solo informa. Si `visible` es false (es de otro vendedor) el celular va oculto y no se puede abrir |
| `/lead/disponibles` | `buscar` (nombre), `pagina`, `por_pagina` | prospectos **libres** (sin vendedor, o de uno que ya no trabaja): `{id, nombre, celular (oculto salvo 3 cifras), vehiculo, canal, etapa, vendedor_anterior, ultimo_contacto, registrado}` + `meta` |
| `/lead/tomar` | `id` | oportunidad con detalle, ya a nombre del vendedor. **409** si otro la tomó antes |
| `/lead/update` | `id`, mismos campos que create (directos o en `vals`) | oportunidad |
| `/lead/stage` | `id`, `etapa`: `nuevo`\|`contactado`\|`simulado`\|`evaluacion` | oportunidad (422 para otras etapas) |
| `/lead/simular` | `id`, `plazo_meses`*, `vehiculo_id` (por defecto la moto de interés), `cuota_inicial`, `frecuencia` | `simulacion` (cuotas, `pdf_url`) + `oportunidad` |
| `/lead/crear_cliente` | `id`; opcionales: `nationality`, `ubigeo`, `street`, `occupation`, `marital_status`, `children_count` | `cliente_id` + `oportunidad`. Errores de validación: **422** con `errores[]` por campo (igual que `/partner/create`) |
| `/lead/lost` | `id`, `motivo_id`*, `nota` | oportunidad (`estado: perdida`) |
| `/lead/reopen` | `id` | oportunidad reabierta |
| `/lead/note` | `id`, `texto` (admite varias líneas) | oportunidad |
| `/lead/activity` | `id`, `tipo_id`*, `fecha` (YYYY-MM-DD, por defecto hoy), `resumen`, `nota` | oportunidad |
| `/activity/reschedule` | `activity_id`*, `fecha`* (YYYY-MM-DD, hoy o después) | oportunidad |
| `/activity/done` | `activity_id`, `comentario` | oportunidad (si no le queda otra pendiente se agenda la de su etapa) |

## Canales externos (no son de la app)

| Ruta | Uso |
|---|---|
| `POST /adt_crm/public/lead` | Formulario de la web. Envía **form-data / urlencoded o JSON con `Content-Type: text/plain`** (no `application/json`). Campos: `nombre`*, `celular`*, `dni`, `email`, `vehiculo_id`, `mensaje`, `utm_campaign`, `utm_medium`; `website` vacío (anti-bots). Dominios permitidos y límite por IP en Ajustes › CRM. |
| `GET /quiero-mi-moto/<código>` | Página del link personal del vendedor. El formulario llama a `/adt_crm/public/lead` con `v=<código>`: el prospecto queda a nombre del vendedor (canal «Link del vendedor»). El proxy debe dejar pasar esta ruta. |
| `GET/POST /adt_crm/webhook/meta` | Webhook de Meta para Facebook Lead Ads (`leadgen`) y WhatsApp Cloud API (`messages`). Configurar token de verificación, app secret y token de página en Ajustes › CRM. Los eventos quedan en CRM › Configuración › Eventos recibidos. |

Ejemplo del formulario web:

```js
fetch('https://ODOO/adt_crm/public/lead', {
  method: 'POST',
  headers: {'Content-Type': 'text/plain'},
  body: JSON.stringify({nombre: 'Ana', celular: '987654321', mensaje: 'Quiero la DELUXE'}),
});
```
