# Propuesta: módulo `adt_crm`

Gestión de prospectos y oportunidades de venta **antes** de que exista el crédito: desde que la persona muestra interés en una moto hasta que su cuenta comercial queda en curso. También cubre la **recompra** de clientes que ya pagaron.

> Documento de diseño previo a codificar. Odoo 15. Se construye sobre el módulo nativo `crm` (Community), no desde cero.

---

## 1. Contexto actual (lo que ya existe)

| Pieza | Dónde | Relevancia para el CRM |
|---|---|---|
| Cliente | `res.partner` + `adt_clientes_extension` + `bo_migo_consulta_ruc_dni` | El lead se convierte en partner. La consulta DNI/RUC ya autocompleta datos. |
| Simulación de cuotas | `adt_simulador_prospecto_financiamiento` → `financing.simulation` | Tiene `partner_id`, `vehicle_id` (`financing.vehicle`), `user_id`, `origen` (odoo/app). **No sabe a qué venta pertenece.** |
| Sentinel | `adt_sentinel` → `adt.sentinel.report` | Consulta por `document_number` (DNI), estado vigente/vencido. |
| Expediente | `adt_expedientes` → `adt.expediente` | `cliente_id`, `asesora_id`, `state` calculado (por revisar → incompleto → completo → aprobado sin desembolso / rechazado). Se crea desde la app (`/adt_expedientes/mobile/expediente/create`). |
| Cuenta comercial | `adt_comercial` → `adt.comercial.cuentas` | `partner_id`, `vehiculo_id`, `state` (borrador → aprobado → en curso → pagado / cancelado). **No tiene enlace al expediente.** |
| Seguimiento para nuevo préstamo | `adt_comercial` → `adt.cliente.seguimiento` | Uno por cliente: clasificación apto/evaluar/no prestar, estado por contactar → interesado → nuevo préstamo. Es un mini-CRM de recompra. |
| Candidatos | `adt_gerencia_api` → `/candidatos` | La app de gerencia ya lista clientes aptos para otro préstamo. |
| Dashboard CEO | `adt_dashboard_ceo` | Muestra ventas cerradas; no muestra lo que viene en camino. |

**Hueco:** nada registra a la persona *antes* del expediente ni une simulación → expediente → cuenta en una sola historia. Hoy no se sabe cuántos interesados se pierden ni en qué paso.

---

## 2. Flujo de negocio

```
 Canal de entrada                              PIPELINE (crm.lead / oportunidad)
 ─────────────────                ┌──────────────────────────────────────────────────────────────────────────┐
 WhatsApp / llamada  ─┐           │ 1. Nuevo ─► 2. Contactado ─► 3. Simulado ─► 4. Evaluación ─► 5. Expediente │
 Tienda (walk-in)    ─┼─► Lead ──►│                                   │              (Sentinel)    en curso    │
 Referido            ─┤           │                                   │                               │        │
 Facebook / web      ─┤           │                                   ▼                               ▼        │
 App asesora         ─┘           │                         financing.simulation           adt.expediente     │
                                  │                                                                 │          │
                                  │ 6. Aprobado ◄── expediente "aprobado sin desembolso" ◄──────────┘          │
                                  │      │                                                                     │
                                  │      ▼                                                                     │
                                  │ 7. GANADO ◄── adt.comercial.cuentas pasa a "en curso"                      │
                                  └──────────────────────────────────────────────────────────────────────────┘
                                         PERDIDO (en cualquier etapa) + motivo

 Recompra:  adt.cliente.seguimiento.estado = "interesado"  ──►  oportunidad tipo "recompra" en etapa 2
```

- Las etapas 1–3 las mueve la asesora a mano (Kanban).
- Las etapas 5–7 y "perdido por rechazo" se mueven **solas**, siguiendo al expediente y a la cuenta. La asesora no tiene que actualizar dos sistemas.
- Una oportunidad = una moto. Un cliente que compra una segunda moto tiene una segunda oportunidad.

---

## 3. Dependencias

```python
'depends': [
    'crm',                                    # nativo Odoo 15 Community
    'adt_clientes_extension',
    'adt_simulador_prospecto_financiamiento',
    'adt_sentinel',
    'adt_expedientes',
    'adt_comercial',
]
```

Ninguno de esos módulos depende de `adt_crm`. Los enlaces (`lead_id`) se agregan **desde `adt_crm` por herencia**, así que desinstalar el CRM no rompe nada existente.

---

## 4. Modelo de datos

### 4.1 `crm.lead` (herencia)

| Campo | Tipo | Notas |
|---|---|---|
| `x_tipo_doc` | Selection DNI / CE | |
| `x_num_doc` | Char, index | Clave para detectar duplicados y buscar Sentinel. Al llenarlo se consulta Migo (reutilizando `request_migo_dni`) para traer el nombre. |
| `x_canal` | Selection | whatsapp, llamada, tienda, referido, facebook, web, app, recompra. (Se mapea también a `source_id` de UTM para los reportes nativos.) |
| `x_referido_por_id` | Many2one `res.partner` | Solo si canal = referido. Sirve para premiar referidos después. |
| `x_tipo_oportunidad` | Selection nueva / recompra | |
| `x_perfil` | Selection mototaxista / otro | Mismo criterio que el expediente. |
| `x_vehiculo_interes_id` | Many2one `financing.vehicle` | La moto que le interesa. |
| `x_inicial_disponible` | Monetary | Cuánto puede dar de inicial. |
| `x_ingreso_estimado` | Monetary | Declarado en la primera llamada. |
| `simulation_ids` | One2many `financing.simulation` | Inverso de `lead_id` (ver 4.2). |
| `sentinel_report_id` | Many2one `adt.sentinel.report`, compute | Último reporte vigente con ese DNI. |
| `expediente_id` | Many2one `adt.expediente` | |
| `cuenta_id` | Many2one `adt.comercial.cuentas` | |
| `x_cliente_activo` | Boolean, compute | Aviso si el partner ya tiene una cuenta en curso o un seguimiento "no prestar". |

Se reutilizan los campos nativos: `user_id` (asesora), `team_id`, `stage_id`, `activity_ids`, `lost_reason_id`, `expected_revenue` (= importe a financiar), `date_deadline`, `tag_ids`, chatter.

### 4.2 Enlaces en modelos existentes (herencia desde `adt_crm`)

| Modelo | Campo nuevo | Cómo se llena |
|---|---|---|
| `financing.simulation` | `lead_id` | Botón "Simular" desde la oportunidad. Si la simulación se hace desde la app sin lead, se enlaza sola a la oportunidad abierta del mismo partner. |
| `adt.expediente` | `lead_id` | Al crear un expediente (`create`) se busca la oportunidad abierta del `cliente_id`. Si no existe, se crea una en etapa 5 con canal "app". Así **la app no necesita cambios en la fase 1**. |
| `adt.comercial.cuentas` | `lead_id`, `expediente_id` | Al pasar a `aprobado` / `en_curso` se busca la oportunidad del `partner_id`. Esto de paso cierra el hueco cuenta ↔ expediente. |

### 4.3 Datos iniciales (`data/`)

- **Etapas** (`crm.stage`): Nuevo, Contactado, Simulado, Evaluación, Expediente en curso, Aprobado, Ganado (`is_won`).
- **Motivos de pérdida** (`crm.lost.reason`): No calificó en Sentinel · Sin cuota inicial · Ingresos insuficientes · Expediente rechazado · Se fue a la competencia · No contesta · Ya no le interesa.
- **Equipos** (`crm.team`): uno por tienda o zona, si aplica.
- **Tipos de actividad**: Llamar, Enviar simulación por WhatsApp, Pedir documentos, Visita.

---

## 5. Automatizaciones

| Disparador | Acción |
|---|---|
| Se crea un lead con `x_num_doc` | Busca duplicados (mismo DNI o teléfono) y avisa. Si el partner existe, lo enlaza. |
| Se crea una simulación con `lead_id` | Pasa a **Simulado** si estaba antes. Copia `importe_financiar` a `expected_revenue`. |
| Hay reporte Sentinel vigente para el DNI | Pasa a **Evaluación**. |
| Se crea `adt.expediente` | Enlaza o crea la oportunidad → **Expediente en curso**. |
| `adt.expediente.state` = `aprobado_sin_desembolso` | → **Aprobado**. |
| `adt.expediente.state` = `rechazado` | Marca **perdido** con motivo "Expediente rechazado". |
| `adt.comercial.cuentas.state` = `en_curso` | Marca **ganado**. |
| `adt.cliente.seguimiento.estado` = `interesado` | Crea oportunidad **recompra** (si no hay una abierta) asignada al responsable del seguimiento. |
| Cron diario | Lead en "Nuevo" sin actividad por más de 24 h → actividad urgente a la asesora. Oportunidad sin movimiento por más de 7 días → aviso al supervisor. |

Los movimientos automáticos **solo avanzan** de etapa: nunca regresan una oportunidad que la asesora movió más adelante a mano. Cada movimiento queda en el chatter.

Para las automatizaciones se usa `write()`/`create()` heredados en los modelos de origen, no `base.automation`, porque `state` del expediente es un campo calculado almacenado y así queda versionado en código.

---

## 6. Vistas y menús

- **CRM › Pipeline**: Kanban nativo con tarjetas que muestran moto de interés, inicial, canal y un semáforo Sentinel.
- **Formulario de oportunidad**: pestaña "Financiamiento" (simulaciones, Sentinel, expediente, cuenta) con *smart buttons* a cada uno; botones **Simular**, **Consultar Sentinel** y **Abrir expediente**.
- **Reportes**: embudo por etapa, conversión por canal, motivos de pérdida, ranking por asesora y tiempo promedio entre etapas.
- En el partner: *smart button* "Oportunidades".

---

## 7. Seguridad

Se reutilizan los grupos nativos de `sales_team`:

| Rol | Grupo | Ve |
|---|---|---|
| Asesora | `Usuario: solo sus documentos` | Sus oportunidades |
| Supervisor de tienda | `Usuario: todos los documentos` | Las de su equipo |
| Gerencia | `Administrador` | Todo + configuración |

`ir.model.access.csv` solo hace falta para los modelos nuevos, si se agrega alguno. Los campos agregados heredan las reglas de `crm.lead`.

---

## 8. Fases

| Fase | Alcance | Esfuerzo aprox. |
|---|---|---|
| **1. MVP en Odoo** | Herencia de `crm.lead`, etapas, motivos, enlaces 4.2, automatizaciones de expediente y cuenta, vistas, reportes básicos | 2–3 semanas |
| **2. Recompra + dashboard** | Integración con `adt.cliente.seguimiento` y candidatos, cron de alertas, KPIs de pipeline en `adt_dashboard_ceo` | 1–2 semanas |
| **3. App de asesoras** | Endpoints `/adt_crm/mobile/lead/*` (crear, listar, mover etapa, registrar actividad) con el mismo token de `adt_expedientes`; pantalla de leads en la app y flujo "Lead → Simular → Crear expediente" | 2–3 semanas |
| **4. Canales** | Captura automática desde formulario web, Facebook Lead Ads y WhatsApp Business API | 2–4 semanas |

La fase 1 ya da valor sin tocar la app: los expedientes que se crean hoy desde la app alimentan el pipeline automáticamente.

---

## 9. Decisiones tomadas al implementar (revisar)

Las preguntas abiertas se resolvieron con estos supuestos. Cambiarlos es simple:

1. **`crm` en producción:** `adt_crm` lo instala como dependencia. Si ya había oportunidades, las etapas por defecto de Odoo que tengan datos se conservan.
2. **"Ganado"** = la cuenta comercial pasa a **en curso**. Si debe ser la entrega de la moto, se cambia en `models/comercial_cuentas.py`.
3. **Tiendas o zonas:** se usa el equipo de ventas por defecto. Si hay varias tiendas, se crean equipos en CRM › Configuración y se elige el que recibe los prospectos entrantes en Ajustes.
4. **Referidos:** solo se guarda quién refirió (`adt_referido_por_id`). Todavía no hay beneficio.
5. **`adt.cliente.seguimiento`** se mantiene como ficha de clasificación. El CRM solo toma a los "Interesados".
6. **Cuentas sin oportunidad** (migraciones, cargas): no crean oportunidades; solo se enlazan si ya existe una abierta.

## 10. Implementación

- `adt_crm`: fases 1 a 4 (modelo, automatizaciones, recompra, cron, reportes, API de la app, formulario web y webhook de Meta). Pruebas en `adt_crm/tests`.
- `adt_crm_dashboard_ceo`: puente con el Dashboard Ejecutivo (se instala solo).
- API de la app: `adt_crm/doc/API_CRM_MOVIL.md`.
- Seguimiento del vendedor (`models/crm_lead_seguimiento.py`): próxima acción siempre agendada, resultado de cada
  contacto, pausas, 3 intentos, protección de 15 días, reparto por turnos con plazo de 2 horas hábiles, bandeja del
  supervisor, reasignación de cartera, link personal del vendedor (`/quiero-mi-moto/CÓDIGO`), comisión validada por
  el supervisor y reporte de disciplina. Flujo completo en `adt_crm/doc/flujo-crm.excalidraw`.
- Supervisor (fijo en tienda): Odoo web, Flota 360 › 10. CRM comercial (filtros «Sin asignar» y «En pausa»,
  Disciplina, Comisiones, Reasignar cartera).
- App de ventas (`adt_client/sell`, `presentation/crm`): pestaña Prospectos (agenda), ficha con WhatsApp/llamar,
  «Registrar qué pasó», simular y enviar el PDF por WhatsApp, crear expediente; en Más, «Mi link de ventas» y
  «Mis ventas». Avisos push `crm_lead` y `crm_agenda`.
