# -*- coding: utf-8 -*-
"""Historial de la carga masiva de cuotas (extractos bancarios en Excel).

Cada Excel subido es una carga (adt.comercial.carga.cuotas) y cada fila una línea con lo que
pasó: a qué cliente y cuenta se aplicó, cuánto fue a capital, a mora y a adelanto, cuánto le
sigue debiendo, o por qué no se pudo aplicar. Es el informe que revisa cobranzas al día
siguiente: los problemas y los clientes que aún deben quedan marcados para atenderse.

El reparto del dinero lo hace el wizard de cuotas masivas (_aplicar_deposito):
cuotas vencidas → moras → cuotas futuras.
"""
import base64
import json
import logging
import math
import re
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..wizard.cuotas_masivas_wizard import extract_info, parse_fecha

_logger = logging.getLogger(__name__)

WIZARD = 'adt.comercial.cuotas.masivas.wizard'

ESTADOS = [
    ('pendiente_proceso', 'Por procesar'),
    ('pagado', 'Pagado y al día'),
    ('debe', 'Pagó, aún debe'),
    ('problema', 'Con problema'),
    ('egreso', 'Egreso de caja'),
    ('omitido', 'Omitido'),
]
MOTIVOS = [
    ('sin_identificar', 'Sin DNI ni placa en la descripción'),
    ('placa', 'Placa sin cliente'),
    ('cliente_no_encontrado', 'Cliente no encontrado'),
    ('sin_cuenta', 'Sin cuenta activa'),
    ('sin_deuda', 'Sin deuda pendiente'),
    ('operacion_duplicada', 'Operación duplicada'),
    ('monto_invalido', 'Monto inválido'),
    ('fecha_invalida', 'Fecha inválida'),
    ('error', 'Error al registrar'),
]
# Problemas que se pueden volver a intentar desde el informe (p. ej. con el DNI/placa o la
# fecha corregidos).
REINTENTABLES = ('sin_identificar', 'placa', 'cliente_no_encontrado', 'sin_cuenta', 'sin_deuda',
                 'fecha_invalida', 'error')
TANDA_MAX = 50
# Fechas de pago aceptadas: hasta este número de días atrás y hasta mañana.
DIAS_ATRAS_MAX = 366
MONTO_MAX_DEFAULT = 20000.0     # ir.config_parameter adt_comercial.carga_cuotas_monto_max
# Valores con los que Excel marca una celda con error.
ERRORES_EXCEL = {'#N/A', '#N/D', '#VALUE!', '#VALOR!', '#REF!', '#DIV/0!', '#NUM!', '#NAME?', '#NOMBRE?',
                 '#NULL!', '#NULO!', '#SPILL!', '#CALC!', '#GETTING_DATA', 'NAN', 'NULL', 'NONE', 'N/A'}


def _celda(valor):
    """La celda limpia: None si está vacía o trae un error de Excel."""
    if valor is None or valor is False:
        return None
    if isinstance(valor, float) and not math.isfinite(valor):
        return None
    if isinstance(valor, str):
        valor = valor.replace('\xa0', ' ').strip()
        if not valor or valor.upper() in ERRORES_EXCEL:
            return None
    return valor


def _num(valor):
    """Monto de la celda; None si no es un número válido. Acepta «S/ 1,234.50», «1.234,50»
    y negativos entre paréntesis «(5.00)»."""
    valor = _celda(valor)
    if valor is None:
        return None
    if isinstance(valor, bool):
        return None
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor)
    try:
        n = float(texto)             # número tal cual lo guarda el .xlsx («364.5», «3.645E2»)
        return n if math.isfinite(n) else None
    except ValueError:
        pass
    negativo = texto.startswith('(') and texto.endswith(')')
    s = re.sub(r'[^\d,.\-]', '', texto)
    if ',' in s and '.' in s:
        s = s.replace(',', '') if s.rfind('.') > s.rfind(',') else s.replace('.', '').replace(',', '.')
    else:
        s = s.replace(',', '.')
    try:
        n = float(s)
    except ValueError:
        return None
    if not math.isfinite(n):
        return None
    return -abs(n) if negativo else n


def _texto(valor):
    valor = _celda(valor)
    if valor is None:
        return ''
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


class AdtComercialCargaCuotas(models.Model):
    _name = 'adt.comercial.carga.cuotas'
    _description = 'Carga masiva de cuotas'
    _order = 'id desc'

    name = fields.Char(string='Carga', readonly=True, copy=False)
    user_id = fields.Many2one('res.users', string='Cargado por', default=lambda s: s.env.user, readonly=True)
    company_id = fields.Many2one('res.company', default=lambda s: s.env.company, readonly=True)
    nombre_archivo = fields.Char(string='Archivo')
    archivo = fields.Binary(string='Excel', attachment=True)
    linea_ids = fields.One2many('adt.comercial.carga.cuotas.linea', 'carga_id', string='Filas')
    fecha_desde = fields.Date(string='Pagos desde', compute='_compute_totales', store=True)
    fecha_hasta = fields.Date(string='Pagos hasta', compute='_compute_totales', store=True)

    nota = fields.Text(string='Nota para cobranzas')
    revisado = fields.Boolean(string='Revisado por cobranzas')
    revisado_por = fields.Many2one('res.users', string='Revisado por', readonly=True)
    revisado_fecha = fields.Datetime(string='Revisado el', readonly=True)

    total_filas = fields.Integer(compute='_compute_totales', store=True)
    total_pagado = fields.Integer(string='Al día', compute='_compute_totales', store=True)
    total_debe = fields.Integer(string='Aún deben', compute='_compute_totales', store=True)
    total_problema = fields.Integer(string='Con problema', compute='_compute_totales', store=True)
    total_egreso = fields.Integer(string='Egresos', compute='_compute_totales', store=True)
    total_omitido = fields.Integer(string='Omitidas', compute='_compute_totales', store=True)
    total_por_procesar = fields.Integer(string='Por procesar', compute='_compute_totales', store=True)
    total_pendiente_atencion = fields.Integer(string='Por atender', compute='_compute_totales', store=True)
    monto_depositos = fields.Float(string='Depósitos', compute='_compute_totales', store=True)
    monto_capital = fields.Float(string='Capital de cuotas', compute='_compute_totales', store=True)
    monto_mora = fields.Float(string='Mora cobrada', compute='_compute_totales', store=True)
    monto_adelanto = fields.Float(string='Adelantos', compute='_compute_totales', store=True)
    monto_excedente = fields.Float(string='Excedente', compute='_compute_totales', store=True)
    monto_sin_aplicar = fields.Float(string='Sin aplicar', compute='_compute_totales', store=True)
    monto_egresos = fields.Float(string='Egresos', compute='_compute_totales', store=True)

    @api.depends('linea_ids.estado', 'linea_ids.monto', 'linea_ids.capital_pagado', 'linea_ids.mora_pagada',
                 'linea_ids.adelanto', 'linea_ids.excedente', 'linea_ids.resuelto', 'linea_ids.fecha_pago')
    def _compute_totales(self):
        for c in self:
            ls = c.linea_ids
            por = lambda e: ls.filtered(lambda l: l.estado == e)  # noqa: E731
            c.total_filas = len(ls.filtered(lambda l: l.estado != 'omitido'))
            c.total_pagado = len(por('pagado'))
            c.total_debe = len(por('debe'))
            c.total_problema = len(por('problema'))
            c.total_egreso = len(por('egreso'))
            c.total_omitido = len(por('omitido'))
            c.total_por_procesar = len(por('pendiente_proceso'))
            c.total_pendiente_atencion = len(ls.filtered(lambda l: l.requiere_atencion and not l.resuelto))
            ingresos = ls.filtered(lambda l: l.monto > 0 and l.estado not in ('omitido', 'egreso'))
            c.monto_depositos = round(sum(ingresos.mapped('monto')), 2)
            c.monto_capital = round(sum(ls.mapped('capital_pagado')), 2)
            c.monto_mora = round(sum(ls.mapped('mora_pagada')), 2)
            c.monto_adelanto = round(sum(ls.mapped('adelanto')), 2)
            c.monto_excedente = round(sum(ls.mapped('excedente')), 2)
            c.monto_sin_aplicar = round(sum(por('problema').mapped('monto')), 2)
            c.monto_egresos = round(sum(por('egreso').mapped('monto')), 2)
            fechas = [f for f in ls.mapped('fecha_pago') if f]
            c.fecha_desde = min(fechas) if fechas else False
            c.fecha_hasta = max(fechas) if fechas else False

    @api.model_create_multi
    def create(self, vals_list):
        cargas = super().create(vals_list)
        for c in cargas:
            c.name = 'CM-%s-%04d' % (fields.Date.context_today(c).strftime('%Y%m%d'), c.id)
        return cargas

    # ------------------------------------------------------------------ importación

    @staticmethod
    def _fila_vals(numero, row):
        """Valores de la línea a partir de la fila del Excel; None si la fila está vacía."""
        row = [_celda(c) for c in (list(row or []) + [None] * 5)[:5]]
        if not any(c is not None for c in row):
            return None
        try:
            fecha = parse_fecha(row[0])
        except Exception:  # noqa: BLE001 — una celda rara no debe frenar la carga
            fecha = None
        monto = _num(row[3])
        return {
            'fila': numero, 'fecha_pago': fecha,
            'fecha_texto': '' if fecha else _texto(row[0])[:100],
            'descripcion': _texto(row[1])[:500], 'moneda': _texto(row[2])[:20],
            'monto_texto': _texto(row[3])[:100], 'monto': round(monto, 2) if monto is not None else 0.0,
            'numero_operacion': _texto(row[4])[:100],
        }

    @api.model
    def importar(self, archivo_b64, nombre_archivo):
        """Lee el Excel y crea la carga con una línea por fila, en cola para aplicarse
        (procesar_tanda / procesar_todo). Las filas vacías se ignoran.

        Columnas por posición (la fila 1 es la cabecera):
        Fecha | Descripcion | Moneda | Monto | Numero de Operacion
        """
        if not archivo_b64:
            raise UserError(_('Sube un archivo Excel (.xlsx, .xls o .csv).'))
        try:
            datos = base64.b64decode(archivo_b64)
        except Exception:  # noqa: BLE001
            raise UserError(_('El archivo llegó dañado. Vuelve a subirlo.'))
        try:
            filas = self.env[WIZARD]._read_rows_numeradas(datos, nombre_archivo)
        except UserError:
            raise
        except Exception as e:  # noqa: BLE001 — el mensaje va al usuario
            _logger.exception('[CargaCuotas] No se pudo leer %s', nombre_archivo)
            raise UserError(_('No se pudo leer el archivo: %s') % e)
        vals = []
        for numero, row in filas:
            v = self._fila_vals(numero, row)
            if v:
                vals.append(v)
        if not vals:
            raise UserError(_('El archivo no tiene filas con datos debajo de la cabecera.'))
        carga = self.create({
            'archivo': archivo_b64 if isinstance(archivo_b64, bytes) else archivo_b64.encode(),
            'nombre_archivo': nombre_archivo,
            'linea_ids': [(0, 0, v) for v in vals],
        })
        _logger.info('[CargaCuotas] %s: %d filas en cola', carga.name, len(vals))
        return carga

    def procesar_tanda(self, limite=20):
        """Aplica las siguientes filas en cola. Devuelve las líneas procesadas. Cada llamada
        RPC es su propia transacción: lo procesado queda guardado aunque la vista se cierre."""
        self.ensure_one()
        limite = max(1, min(int(limite or 20), TANDA_MAX))
        lineas = self.linea_ids.filtered(lambda l: l.estado == 'pendiente_proceso')[:limite]
        for linea in lineas:
            linea._aplicar()
        return lineas

    def procesar_todo(self):
        self.ensure_one()
        while self.procesar_tanda(TANDA_MAX):
            pass
        _logger.info('[CargaCuotas] %s: %d filas | al día %d | deben %d | problemas %d',
                     self.name, self.total_filas, self.total_pagado, self.total_debe, self.total_problema)
        return True

    def action_marcar_revisado(self, revisado=True, nota=None):
        vals = {'revisado': revisado,
                'revisado_por': self.env.user.id if revisado else False,
                'revisado_fecha': fields.Datetime.now() if revisado else False}
        if nota is not None:
            vals['nota'] = nota
        self.write(vals)
        return True

    def clientes_sin_pago(self, limite=300):
        """Cuentas en curso con cuotas atrasadas que no pagaron en esta carga."""
        self.ensure_one()
        hoy = fields.Date.context_today(self)
        pagaron = self.linea_ids.mapped('cuenta_id')
        cuotas = self.env['adt.comercial.cuotas'].search([
            ('cuenta_id.state', '=', 'en_curso'), ('cuenta_id', 'not in', pagaron.ids),
            ('state', 'in', ('retrasado', 'a_cuenta', 'pendiente')), ('saldo', '>', 0),
            ('fecha_cronograma', '<', hoy),
        ], order='fecha_cronograma asc')
        por_cuenta = {}
        for q in cuotas:
            d = por_cuenta.setdefault(q.cuenta_id, {'cuotas': 0, 'deuda': 0.0, 'desde': q.fecha_cronograma})
            d['cuotas'] += 1
            d['deuda'] += q.saldo
        filas = []
        for cuenta, d in sorted(por_cuenta.items(), key=lambda x: x[1]['desde'])[:limite]:
            p, v = cuenta.partner_id, cuenta.vehiculo_id
            filas.append({
                'cuenta_id': cuenta.id, 'cuenta': cuenta.reference_no or cuenta.display_name,
                'cliente': p.display_name or '', 'documento': getattr(p, 'document_number', '') or p.vat or '',
                'telefono': p.mobile or p.phone or '',
                'vehiculo_id': v.id or False, 'placa': v.license_plate or '',
                'cuotas': d['cuotas'], 'deuda': round(d['deuda'], 2),
                'desde': fields.Date.to_string(d['desde']), 'dias': (hoy - d['desde']).days,
            })
        return {'filas': filas, 'total': len(por_cuenta)}


class AdtComercialCargaCuotasLinea(models.Model):
    _name = 'adt.comercial.carga.cuotas.linea'
    _description = 'Fila de la carga masiva de cuotas'
    _order = 'carga_id desc, fila asc'

    carga_id = fields.Many2one('adt.comercial.carga.cuotas', required=True, ondelete='cascade', index=True)
    fila = fields.Integer(string='Fila')
    fecha_pago = fields.Date(string='Fecha de pago')
    fecha_texto = fields.Char(string='Fecha (sin reconocer)')
    descripcion = fields.Char(string='Descripción')
    moneda = fields.Char(string='Moneda')
    monto = fields.Float(string='Monto', digits=(16, 2))
    monto_texto = fields.Char(string='Monto en el Excel')
    numero_operacion = fields.Char(string='N° operación', index=True)

    tipo_doc = fields.Selection([('dni', 'DNI'), ('placa', 'Placa')], string='Identificado por')
    documento = fields.Char(string='DNI', index=True)
    placa = fields.Char(string='Placa')
    partner_id = fields.Many2one('res.partner', string='Cliente', index=True)
    cuenta_id = fields.Many2one('adt.comercial.cuentas', string='Cuenta', index=True)
    vehiculo_id = fields.Many2one('fleet.vehicle', string='Vehículo')
    egreso_id = fields.Many2one('adt.comercial.egreso.caja', string='Movimiento de caja')

    estado = fields.Selection(ESTADOS, default='pendiente_proceso', index=True)
    motivo = fields.Selection(MOTIVOS)
    mensaje = fields.Text()
    detalle = fields.Text(help='JSON con el reparto del depósito por cuota.')
    capital_pagado = fields.Float(digits=(16, 2))
    mora_pagada = fields.Float(digits=(16, 2))
    mora_generada = fields.Float(digits=(16, 2))
    adelanto = fields.Float(digits=(16, 2))
    excedente = fields.Float(digits=(16, 2))
    deuda_vencida = fields.Float(string='Cuotas atrasadas después', digits=(16, 2))
    cuotas_vencidas = fields.Integer(string='N° cuotas atrasadas después')
    mora_pendiente = fields.Float(string='Mora pendiente después', digits=(16, 2))
    intentos = fields.Integer(default=0)

    requiere_atencion = fields.Boolean(compute='_compute_requiere_atencion', store=True)
    nota = fields.Text(string='Nota')
    resuelto = fields.Boolean(string='Atendido')
    resuelto_por = fields.Many2one('res.users', readonly=True)
    resuelto_fecha = fields.Datetime(readonly=True)

    @api.depends('estado', 'excedente')
    def _compute_requiere_atencion(self):
        for l in self:
            l.requiere_atencion = l.estado in ('problema', 'debe') or l.excedente > 0

    # ------------------------------------------------------------------ aplicación

    def _op_key(self):
        return self.numero_operacion or 'IMPORT-%s-%d' % (self.carga_id.id, self.fila)

    def _limpio(self):
        return {'motivo': False, 'mensaje': False, 'detalle': False,
                'capital_pagado': 0.0, 'mora_pagada': 0.0, 'mora_generada': 0.0, 'adelanto': 0.0,
                'excedente': 0.0, 'deuda_vencida': 0.0, 'cuotas_vencidas': 0, 'mora_pendiente': 0.0}

    def _aplicar(self, reintento=False, documento=None):
        """Aplica la fila. Todo lo que registra va en un savepoint: si falla, no queda nada a
        medias (ni el movimiento de caja) y la fila se puede reintentar."""
        self.ensure_one()
        intentos = self.intentos + 1
        try:
            with self.env.cr.savepoint():
                vals = self._calcular(reintento, documento)
                vals['intentos'] = intentos
                self.write(vals)
            return True
        except Exception as e:  # noqa: BLE001 — cualquier fallo queda en el informe y se sigue
            _logger.exception('[CargaCuotas] Error en la fila %s de %s', self.fila, self.carga_id.name)
            mensaje = e.args[0] if getattr(e, 'args', None) else ''
            mensaje = (mensaje if isinstance(mensaje, str) else str(mensaje)) or repr(e)
        with self.env.cr.savepoint():
            self.write(dict(self._limpio(), estado='problema', motivo='error', intentos=intentos,
                            mensaje=_('Error al registrar: %s') % mensaje[:1000]))
        return True

    def _problema(self, motivo, mensaje, **extra):
        return dict(self._limpio(), estado='problema', motivo=motivo, mensaje=mensaje, **extra)

    def _identificar(self, documento=None):
        """(tipo, dni, placa, mensaje_error). Usa el DNI o placa corregido si se da."""
        if documento:
            texto = re.sub(r'\s+', '', documento).upper()
            tipo, valor = ('dni', texto) if texto.isdigit() else ('placa', texto)
        else:
            tipo, valor = extract_info(self.descripcion)
        if tipo == 'unknown' or not valor:
            return None, None, None, _('No se encontró un DNI (8 dígitos) ni una placa en la descripción.')
        if tipo == 'dni':
            return 'dni', valor, None, None
        vehiculo = self.env['fleet.vehicle'].search([('license_plate', '=ilike', valor)], limit=1)
        if not vehiculo:
            return 'placa', None, valor, _('La placa %s no existe en Flota.') % valor
        conductor = vehiculo.driver_id
        if not conductor:
            return 'placa', None, valor, _('La placa %s no tiene conductor asignado.') % valor
        dni = (getattr(conductor, 'document_number', None) or conductor.vat or '').strip()
        if not dni:
            return 'placa', None, valor, _('El conductor de la placa %s (%s) no tiene DNI registrado.') % (
                valor, conductor.display_name)
        return 'placa', dni, valor, None

    def _elegir_cuenta(self, dni, fecha):
        """(partner, cuenta, otras cuentas con deuda, motivo, mensaje).

        Si el cliente tiene varias cuentas activas con deuda, se aplica a la que tiene la
        cuota pendiente más antigua."""
        Partner = self.env['res.partner']
        partners = Partner
        if 'document_number' in Partner._fields:  # adt_clientes_extension
            partners = Partner.search([('document_number', '=', dni)])
        partners = partners or Partner.search([('vat', '=', dni)])
        if not partners:
            return None, None, 0, 'cliente_no_encontrado', _('No hay cliente con DNI %s.') % dni
        cuentas = self.env['adt.comercial.cuentas'].search([
            ('partner_id', 'in', partners.ids), ('state', 'in', ('en_curso', 'aprobado'))])
        if not cuentas:
            return partners[0], None, 0, 'sin_cuenta', _('%s no tiene cuentas en curso.') % partners[0].display_name
        W = self.env[WIZARD]
        con_deuda = []
        for cuenta in cuentas:
            pendientes = W._cuotas_con_saldo(cuenta)
            moras = [q for q in cuenta.cuota_ids if W._get_mora_pendiente_amount(q) > 0]
            fechas = [(q.parent_id or q).fecha_cronograma or fecha for q in list(pendientes) + moras]
            if fechas:
                con_deuda.append((min(fechas), cuenta.id, cuenta))
        if not con_deuda:
            return cuentas[0].partner_id, cuentas[0], 0, 'sin_deuda', _(
                '%s no tiene cuotas ni moras pendientes.') % cuentas[0].partner_id.display_name
        con_deuda.sort(key=lambda x: (x[0], x[1]))
        cuenta = con_deuda[0][2]
        return cuenta.partner_id, cuenta, len(con_deuda) - 1, None, None

    def _estado_cuenta(self, cuenta):
        """Lo que la cuenta sigue debiendo hoy: cuotas atrasadas y mora pendiente."""
        cuenta.invalidate_cache()
        hoy = fields.Date.context_today(self)
        W = self.env[WIZARD]
        atrasadas = W._cuotas_con_saldo(cuenta).filtered(
            lambda q: (q.parent_id or q).fecha_cronograma and (q.parent_id or q).fecha_cronograma < hoy)
        mora = sum(q.mora_pendiente or 0.0 for q in cuenta.cuota_ids if q.state != 'anulada')
        return round(sum(atrasadas.mapped('saldo')), 2), len(atrasadas), round(mora, 2)

    def _calcular(self, reintento=False, documento=None):
        W = self.env[WIZARD]
        Caja = self.env['adt.comercial.egreso.caja']
        fecha = self.fecha_pago
        op = self._op_key()
        base = {'tipo_doc': False, 'documento': False, 'placa': False, 'partner_id': False,
                'cuenta_id': False, 'vehiculo_id': False}

        if (self.fecha_texto or '').strip().lower() == 'fecha':
            return dict(self._limpio(), **base, estado='omitido', mensaje=_('Cabecera repetida.'))
        if not self.descripcion and not self.monto:
            return dict(self._limpio(), **base, estado='omitido', mensaje=_('Fila sin descripción ni monto.'))
        if not self.descripcion:
            return dict(self._limpio(), **base, estado='omitido', mensaje=_('Fila sin descripción.'))
        if not self.monto:
            return dict(self._problema('monto_invalido', _('El monto «%s» no es válido.') % (
                self.monto_texto or _('vacío'))), **base)
        maximo = float(self.env['ir.config_parameter'].sudo().get_param(
            'adt_comercial.carga_cuotas_monto_max', MONTO_MAX_DEFAULT) or MONTO_MAX_DEFAULT)
        if abs(self.monto) > maximo:
            return dict(self._problema('monto_invalido', _(
                'El monto S/ %.2f supera el máximo permitido (S/ %.2f). Revisa que las columnas no estén '
                'corridas; si es correcto, regístralo a mano.') % (self.monto, maximo)), **base)
        hoy = fields.Date.context_today(self)
        if not self.fecha_pago:
            return dict(self._problema('fecha_invalida', _(
                'La fecha «%s» no es válida (usa dd/mm/aaaa). No se registró nada.') % (
                self.fecha_texto or _('vacía'))), **base)
        if self.fecha_pago > hoy + timedelta(days=1) or self.fecha_pago < hoy - timedelta(days=DIAS_ATRAS_MAX):
            return dict(self._problema('fecha_invalida', _(
                'La fecha %s está fuera de rango (futura o de hace más de un año). No se registró nada.') % (
                self.fecha_pago.strftime('%d/%m/%Y'))), **base)

        # ── Número de operación: no puede repetirse (ni en caja ni en pagos) ──
        caja = Caja.search([('numero_operacion', '=', op)], limit=1)
        propia = reintento and caja and caja == self.egreso_id
        if caja and not propia:
            return dict(self._problema('operacion_duplicada', _(
                'La operación %s ya se registró antes (caja: %s). Puede ser un Excel repetido.') % (
                op, caja.name or caja.id)), **base)
        if not propia and self.env['account.payment'].search_count([('ref', '=', op)]):
            return dict(self._problema('operacion_duplicada', _(
                'La operación %s ya está registrada como pago de cuota.') % op), **base)

        # ── Monto negativo: egreso de caja ──
        if self.monto < 0:
            egreso = caja if propia else Caja.create({
                'fecha': fecha, 'descripcion': self.descripcion, 'monto': self.monto, 'numero_operacion': op})
            return dict(self._limpio(), **base, estado='egreso', egreso_id=egreso.id,
                        mensaje=_('Registrado en Egresos de Caja.'))

        # ── Monto positivo: entra a caja siempre, se aplique o no a una cuenta ──
        egreso = caja if propia else Caja.create({
            'fecha': fecha, 'descripcion': self.descripcion, 'monto': self.monto, 'numero_operacion': op})
        base['egreso_id'] = egreso.id
        sin_aplicar = _(' El ingreso quedó en caja sin aplicar a cuotas.')

        tipo, dni, placa, error = self._identificar(documento)
        base.update({'tipo_doc': tipo or False, 'documento': dni or False, 'placa': placa or False})
        if error:
            return dict(self._problema('placa' if tipo == 'placa' else 'sin_identificar', error + sin_aplicar), **base)

        partner, cuenta, otras, motivo, error = self._elegir_cuenta(dni, fecha)
        base.update({'partner_id': partner.id if partner else False,
                     'cuenta_id': cuenta.id if cuenta else False,
                     'vehiculo_id': cuenta.vehiculo_id.id if cuenta else False})
        if motivo:
            return dict(self._problema(motivo, error + sin_aplicar), **base)

        res = W._aplicar_deposito(cuenta, self.monto, fecha, op)
        deuda, n_atrasadas, mora = self._estado_cuenta(cuenta)
        notas = []
        if res['subcuota']:
            notas.append(_('Abono parcial: el saldo quedó en la cuota %s.') % res['subcuota'])
        if res['excedente'] > 0:
            notas.append(_('Sobró S/ %.2f sin aplicar (saldo a favor).') % res['excedente'])
        if otras:
            notas.append(_('El cliente tiene %d cuenta(s) más con deuda; se aplicó a %s.') % (
                otras, cuenta.reference_no or cuenta.display_name))
        if deuda > 0:
            notas.append(_('Aún debe %d cuota(s) atrasada(s): S/ %.2f.') % (n_atrasadas, deuda))
        if mora > 0:
            notas.append(_('Mora pendiente: S/ %.2f.') % mora)
        return dict(
            dict(self._limpio(), **base),
            estado='debe' if (deuda > 0 or mora > 0) else 'pagado',
            mensaje=' '.join(notas) or False,
            detalle=json.dumps(res['detalle']),
            capital_pagado=res['capital'], mora_pagada=res['mora'], mora_generada=res['mora_generada'],
            adelanto=res['adelanto'], excedente=res['excedente'],
            deuda_vencida=deuda, cuotas_vencidas=n_atrasadas, mora_pendiente=mora,
        )

    def action_reintentar(self, documento=None, fecha=None):
        """Vuelve a aplicar una fila con problema (p. ej. con el DNI, la placa o la fecha corregidos)."""
        self.ensure_one()
        if self.estado != 'problema' or self.motivo not in REINTENTABLES:
            raise UserError(_('Esta fila no se puede reintentar.'))
        if fecha:
            try:
                self.fecha_pago = fields.Date.to_date(fecha)
            except (ValueError, TypeError):
                raise UserError(_('La fecha «%s» no es válida.') % fecha)
        self._aplicar(reintento=True, documento=documento or None)
        return True

    def action_nota(self, nota=None, resuelto=None):
        vals = {}
        if nota is not None:
            vals['nota'] = nota
        if resuelto is not None:
            vals.update({'resuelto': resuelto, 'resuelto_por': self.env.user.id if resuelto else False,
                         'resuelto_fecha': fields.Datetime.now() if resuelto else False})
        self.write(vals)
        return True
