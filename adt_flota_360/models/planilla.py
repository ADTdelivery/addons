# -*- coding: utf-8 -*-
"""Planilla de pagos (acción JS: adt_flota_360_planilla).

Regla de cálculo, sin conceptos de ley (AFP, ONP, gratificaciones...):

* Sueldo fijo:          total = sueldo − descuentos
* Básico y comisiones:  total = básico + comisión − descuentos

Funcionamiento:

* Cada trabajador se paga semanal, quincenal o mensual. La planilla de un periodo se crea sola
  la primera vez que se abre y trae a los trabajadores activos de esa frecuencia con su sueldo.
* Mientras una fila no está pagada se puede ajustar (días, sueldo, comisión, descuentos); al
  abrir la planilla se agregan los trabajadores nuevos y las cuotas que toquen.
* Se paga a todos de una vez o fila por fila. Una fila pagada queda fija (se puede deshacer).
  El estado de la planilla sale de sus filas: por pagar, pago parcial o pagada.
* Adelantos y préstamos (adt.planilla.prestamo, «entregas de dinero»): se registra el monto,
  desde qué periodo se descuenta y en cuántas partes (1 = adelanto). Cada periodo descuenta una
  parte hasta cancelar el saldo; en una planilla se puede cambiar el monto o pasarla al
  siguiente periodo.
* Faltas: sueldo ÷ días del periodo × días no trabajados, automático y se puede quitar.
"""
import calendar
import math
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_round

BLOQUES = [('fijo', 'Sueldo fijo'), ('comision', 'Básico y comisiones')]
FRECUENCIAS = [('semanal', 'Semanal'), ('quincenal', 'Quincenal'), ('mensual', 'Mensual')]
# Semanal de lunes a sábado (como la planilla de referencia: 16/11 al 21/11).
DIAS_DEFECTO = {'semanal': 6, 'quincenal': 15, 'mensual': 30}
CONCEPTOS = [('adelanto', 'Adelanto'), ('prestamo', 'Préstamo'), ('falta', 'Faltas'), ('otro', 'Otro')]
# Las claves se conservan por compatibilidad; el estado se calcula con los pagos de las filas.
ESTADOS = [('borrador', 'Por pagar'), ('cerrada', 'Pago parcial'), ('pagada', 'Pagada')]
GRUPOS = ('adt_flota_360.group_planilla', 'adt_comercial.group_access_adt_comercial_gerencia')
MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre',
         'octubre', 'noviembre', 'diciembre']
RELATIVOS = {
    'semanal': ('Esta semana', 'Próxima semana', 'En 2 semanas'),
    'quincenal': ('Esta quincena', 'Próxima quincena', 'En 2 quincenas'),
    'mensual': ('Este mes', 'Próximo mes', 'En 2 meses'),
}
CENTIMO = 0.004


def r2(valor):
    # round() además de float_round para no arrastrar 166.67000000000002 a la vista.
    return round(float_round(valor or 0.0, precision_digits=2), 2)


def periodo_inicio(frecuencia, fecha):
    if frecuencia == 'semanal':
        return fecha - timedelta(days=fecha.weekday())
    if frecuencia == 'quincenal':
        return fecha.replace(day=1 if fecha.day <= 15 else 16)
    return fecha.replace(day=1)


def periodo_fin(frecuencia, inicio):
    if frecuencia == 'semanal':
        return inicio + timedelta(days=5)
    ultimo = calendar.monthrange(inicio.year, inicio.month)[1]
    if frecuencia == 'quincenal' and inicio.day <= 15:
        return inicio.replace(day=15)
    return inicio.replace(day=ultimo)


def periodo_siguiente(frecuencia, inicio):
    if frecuencia == 'semanal':
        return inicio + timedelta(days=7)
    return periodo_fin(frecuencia, inicio) + timedelta(days=1)


def periodo_anterior(frecuencia, inicio):
    return periodo_inicio(frecuencia, inicio - timedelta(days=1))


def periodo_etiqueta(frecuencia, inicio):
    fin = periodo_fin(frecuencia, inicio)
    mes = MESES[inicio.month - 1]
    if frecuencia == 'semanal':
        if inicio.month == fin.month:
            return 'Semana del %s al %s de %s' % (inicio.day, fin.day, MESES[fin.month - 1])
        return 'Semana del %s de %s al %s de %s' % (inicio.day, mes, fin.day, MESES[fin.month - 1])
    if frecuencia == 'quincenal':
        return '%s quincena de %s %s' % ('1.ª' if inicio.day == 1 else '2.ª', mes, inicio.year)
    return '%s %s' % (mes.capitalize(), inicio.year)


def soles(monto):
    return 'S/ {:,.2f}'.format(monto or 0.0)


def lista_nombres(nombres):
    nombres = list(nombres)
    if len(nombres) < 2:
        return ''.join(nombres)
    return '%s y %s' % (', '.join(nombres[:-1]), nombres[-1])


class AdtPlanillaTrabajador(models.Model):
    _name = 'adt.planilla.trabajador'
    _description = 'Trabajador de planilla'
    _order = 'sequence, id'

    name = fields.Char('Nombre', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    bloque = fields.Selection(BLOQUES, required=True, default='fijo')
    frecuencia = fields.Selection(FRECUENCIAS, required=True, default='semanal')
    monto = fields.Float('Sueldo / básico', digits=(16, 2))
    nota = fields.Char()
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    prestamo_ids = fields.One2many('adt.planilla.prestamo', 'trabajador_id', string='Adelantos y préstamos')

    _sql_constraints = [('monto_positivo', 'CHECK(monto >= 0)', 'El sueldo no puede ser negativo.')]


class AdtPlanillaPrestamo(models.Model):
    """Dinero entregado antes del sueldo: adelanto (1 parte) o préstamo (varias partes)."""
    _name = 'adt.planilla.prestamo'
    _description = 'Adelanto o préstamo descontado por planilla'
    _order = 'fecha desc, id desc'

    name = fields.Char('Nota', default='')
    trabajador_id = fields.Many2one('adt.planilla.trabajador', required=True, ondelete='restrict', index=True)
    company_id = fields.Many2one(related='trabajador_id.company_id', store=True)
    fecha = fields.Date('Entregado el', required=True, default=fields.Date.context_today)
    fecha_descuento = fields.Date('Descontar desde', required=True, default=fields.Date.context_today,
                                  help='Se descuenta a partir del periodo que contiene esta fecha.')
    monto_total = fields.Float('Monto entregado', digits=(16, 2), required=True)
    cuotas = fields.Integer('Partes', required=True, default=1)
    cuota = fields.Float('Descuento por periodo', digits=(16, 2), compute='_compute_cuota', store=True)
    pausado = fields.Boolean(help='Mientras está pausado no se descuenta.')
    descuento_ids = fields.One2many('adt.planilla.descuento', 'prestamo_id', string='Descuentos')
    descontado = fields.Float(compute='_compute_saldo', store=True, digits=(16, 2))
    saldo = fields.Float(compute='_compute_saldo', store=True, digits=(16, 2))
    estado = fields.Selection([('activo', 'Por descontar'), ('pausado', 'Pausado'), ('terminado', 'Descontado')],
                              compute='_compute_saldo', store=True)

    _sql_constraints = [
        ('monto_positivo', 'CHECK(monto_total > 0)', 'El monto debe ser mayor a cero.'),
        ('cuotas_positivas', 'CHECK(cuotas > 0)', 'Debe descontarse en al menos una parte.'),
    ]

    @api.depends('monto_total', 'cuotas')
    def _compute_cuota(self):
        for p in self:
            # Al céntimo hacia arriba: 100 en 3 partes = 33.34 + 33.34 + 33.32.
            p.cuota = r2(math.ceil(round(p.monto_total * 100 / max(p.cuotas, 1), 6)) / 100.0)

    @api.depends('monto_total', 'pausado', 'descuento_ids.monto')
    def _compute_saldo(self):
        for p in self:
            p.descontado = r2(sum(p.descuento_ids.mapped('monto')))
            p.saldo = r2(max(p.monto_total - p.descontado, 0.0))
            p.estado = 'terminado' if p.saldo <= CENTIMO else ('pausado' if p.pausado else 'activo')

    def unlink(self):
        if self.mapped('descuento_ids').filtered(lambda d: d.linea_id.pagado):
            raise UserError(_('Ya se descontó en sueldos pagados: no se puede eliminar. Puedes pausarlo.'))
        self.mapped('descuento_ids').unlink()
        return super().unlink()

    def _limite(self, frecuencia):
        """Último periodo que puede recibir una parte: el actual (o el elegido, si es posterior);
        si ese sueldo ya se le pagó al trabajador, su siguiente pago."""
        self.ensure_one()
        hoy = fields.Date.context_today(self)
        limite = max(periodo_inicio(frecuencia, hoy), periodo_inicio(frecuencia, self.fecha_descuento))
        Linea = self.env['adt.planilla.linea']
        for _i in range(120):
            if not Linea.search_count([('trabajador_id', '=', self.trabajador_id.id), ('pagado', '=', True),
                                       ('planilla_id.frecuencia', '=', frecuencia),
                                       ('planilla_id.fecha_inicio', '=', limite)]):
                break
            limite = periodo_siguiente(frecuencia, limite)
        return limite

    def _resincronizar(self):
        """Rehace sus descuentos en las filas que aún no se pagan y deja lista la planilla donde
        toca la próxima parte (se crea si aún no existe)."""
        self.mapped('descuento_ids').filtered(lambda d: not d.linea_id.pagado).unlink()
        lineas = self.env['adt.planilla.linea'].search([
            ('trabajador_id', 'in', self.mapped('trabajador_id').ids), ('pagado', '=', False)])
        lineas._sync_prestamos()
        for p in self.filtered(lambda x: x.estado == 'activo' and x.trabajador_id.active):
            frecuencia = p.trabajador_id.frecuencia
            self.env['adt.planilla'].with_company(p.company_id).obtener(frecuencia, p._limite(frecuencia))

    def _proximo(self):
        """Planilla (sin pagar) donde está o estará la próxima parte."""
        self.ensure_one()
        pendiente = self.descuento_ids.filtered(lambda d: not d.linea_id.pagado).sorted(
            lambda d: d.planilla_id.fecha_inicio)[:1]
        if pendiente:
            return pendiente.planilla_id.name
        if self.estado != 'activo':
            return ''
        frecuencia = self.trabajador_id.frecuencia
        return periodo_etiqueta(frecuencia, self._limite(frecuencia))


class AdtPlanilla(models.Model):
    _name = 'adt.planilla'
    _description = 'Planilla de pagos'
    _order = 'fecha_inicio desc, id desc'

    name = fields.Char(compute='_compute_name', store=True)
    frecuencia = fields.Selection(FRECUENCIAS, required=True, default='semanal')
    fecha_inicio = fields.Date(required=True)
    fecha_fin = fields.Date(required=True)
    dias_periodo = fields.Integer('Días del periodo', required=True, default=6)
    estado = fields.Selection(ESTADOS, compute='_compute_estado', store=True)
    nota = fields.Text()
    company_id = fields.Many2one('res.company', required=True, default=lambda s: s.env.company)
    linea_ids = fields.One2many('adt.planilla.linea', 'planilla_id', string='Trabajadores')
    total_fijo = fields.Float(compute='_compute_totales', store=True, digits=(16, 2))
    total_basico = fields.Float(compute='_compute_totales', store=True, digits=(16, 2))
    total_comision = fields.Float(compute='_compute_totales', store=True, digits=(16, 2))
    total_descuento = fields.Float(compute='_compute_totales', store=True, digits=(16, 2))
    total_neto = fields.Float(compute='_compute_totales', store=True, digits=(16, 2))

    _sql_constraints = [
        ('periodo_unico', 'UNIQUE(company_id, frecuencia, fecha_inicio)', 'Ya existe una planilla para ese periodo.'),
        ('dias_positivos', 'CHECK(dias_periodo > 0)', 'Los días del periodo deben ser mayores a cero.'),
    ]

    @api.depends('frecuencia', 'fecha_inicio')
    def _compute_name(self):
        for p in self:
            p.name = periodo_etiqueta(p.frecuencia, p.fecha_inicio) if p.fecha_inicio and p.frecuencia else ''

    @api.depends('linea_ids.pagado')
    def _compute_estado(self):
        for p in self:
            pagadas = len(p.linea_ids.filtered('pagado'))
            p.estado = 'borrador' if not pagadas else ('pagada' if pagadas == len(p.linea_ids) else 'cerrada')

    @api.depends('linea_ids.bloque', 'linea_ids.monto_base', 'linea_ids.comision', 'linea_ids.descuento_total')
    def _compute_totales(self):
        for p in self:
            fijo = p.linea_ids.filtered(lambda l: l.bloque == 'fijo')
            comision = p.linea_ids - fijo
            p.total_fijo = r2(sum(fijo.mapped('monto_base')))
            p.total_basico = r2(sum(comision.mapped('monto_base')))
            p.total_comision = r2(sum(p.linea_ids.mapped('comision')))
            p.total_descuento = r2(sum(p.linea_ids.mapped('descuento_total')))
            p.total_neto = r2(p.total_fijo + p.total_basico + p.total_comision - p.total_descuento)

    # ------------------------------------------------------------------ periodo

    @api.model
    def obtener(self, frecuencia, fecha):
        """Planilla del periodo que contiene «fecha»; se crea si no existe y se pone al día."""
        if frecuencia not in DIAS_DEFECTO:
            raise UserError(_('Frecuencia no válida.'))
        inicio = periodo_inicio(frecuencia, fields.Date.to_date(fecha))
        planilla = self.search([('company_id', '=', self.env.company.id), ('frecuencia', '=', frecuencia),
                                ('fecha_inicio', '=', inicio)], limit=1)
        if not planilla:
            planilla = self.create({'frecuencia': frecuencia, 'fecha_inicio': inicio,
                                    'fecha_fin': periodo_fin(frecuencia, inicio),
                                    'dias_periodo': DIAS_DEFECTO[frecuencia]})
        planilla.preparar()
        return planilla

    def preparar(self):
        """Agrega los trabajadores nuevos y las cuotas que tocan en las filas sin pagar."""
        Linea = self.env['adt.planilla.linea']
        Trabajador = self.env['adt.planilla.trabajador']
        hoy = fields.Date.context_today(self)
        for p in self:
            # Una planilla pagada de un periodo ya terminado queda como está.
            if p.estado == 'pagada' and p.fecha_fin < hoy:
                continue
            nuevos = Trabajador.search([
                ('company_id', '=', p.company_id.id), ('frecuencia', '=', p.frecuencia),
                ('id', 'not in', p.linea_ids.mapped('trabajador_id').ids)])
            Linea.create([{
                'planilla_id': p.id, 'trabajador_id': t.id, 'bloque': t.bloque, 'sequence': t.sequence,
                'monto_base': t.monto, 'dias_trabajados': p.dias_periodo,
            } for t in nuevos])
            pendientes = p.linea_ids.filtered(lambda l: not l.pagado)
            pendientes._sync_prestamos()
            pendientes._sync_faltas()

    def cambiar_dias(self, dias):
        dias = int(dias or 0)
        if dias <= 0:
            raise UserError(_('Los días del periodo deben ser mayores a cero.'))
        for p in self:
            if p.linea_ids.filtered('pagado'):
                raise UserError(_('Ya hay pagos en esta planilla: deshazlos para cambiar los días del periodo.'))
            anterior = p.dias_periodo
            p.dias_periodo = dias
            for l in p.linea_ids:
                l.dias_trabajados = dias if l.dias_trabajados == anterior else min(l.dias_trabajados, dias)
            p.linea_ids._sync_faltas()

    def pagar(self, lineas=None):
        """Marca como pagadas las filas indicadas (o todas las pendientes)."""
        self.ensure_one()
        lineas = (lineas or self.linea_ids).filtered(lambda l: not l.pagado)
        negativos = lineas.filtered(lambda l: l.total < -CENTIMO)
        if negativos:
            raise UserError(_('Los descuentos superan el pago de %s. Baja o pasa al siguiente periodo alguno de '
                              'sus descuentos antes de pagar.') % lista_nombres(negativos.mapped('name')))
        lineas.write({'pagado': True, 'fecha_pago': fields.Date.context_today(self)})
        return lineas

    def unlink(self):
        if self.mapped('linea_ids').filtered('pagado'):
            raise UserError(_('La planilla tiene pagos registrados.'))
        # Por el ORM (no en cascada SQL) para que el saldo de los adelantos se recalcule.
        self.mapped('linea_ids.descuento_ids').unlink()
        return super().unlink()

    # ------------------------------------------------------------------ texto

    def observaciones(self):
        self.ensure_one()
        obs = []
        for l in self.linea_ids.filtered('descuento_ids'):
            partes = []
            for d in l.descuento_ids:
                txt = '%s %s' % (d.etiqueta(), soles(d.monto))
                if d.prestamo_id and d.prestamo_id.saldo > CENTIMO:
                    txt += ', le queda %s' % soles(d.prestamo_id.saldo)
                partes.append(txt)
            obs.append(_('%s tiene un descuento de %s (%s).') % (l.name, soles(l.descuento_total), '; '.join(partes)))
        for l in self.linea_ids.filtered(lambda l: l.faltas > 0):
            obs.append(_('%s trabajó %s de %s días.') % (l.name, l.dias_trabajados, self.dias_periodo))
        sin_pago = self.linea_ids.filtered(lambda l: l.total <= CENTIMO)
        if sin_pago:
            obs.append(_('%s no registra%s pagos.') % (lista_nombres(sin_pago.mapped('name')),
                                                       'n' if len(sin_pago) > 1 else ''))
        con_comision = self.linea_ids.filtered(lambda l: l.comision > CENTIMO)
        if con_comision:
            montos = set(con_comision.mapped('comision'))
            if len(montos) == 1 and len(con_comision) > 1:
                obs.append(_('%s reciben %s de comisión cada uno.') % (
                    lista_nombres(con_comision.mapped('name')), soles(montos.pop())))
            else:
                obs.append(_('Comisiones: %s.') % ', '.join(
                    '%s %s' % (l.name, soles(l.comision)) for l in con_comision))
        return obs


class AdtPlanillaLinea(models.Model):
    _name = 'adt.planilla.linea'
    _description = 'Trabajador en una planilla'
    _order = 'bloque desc, sequence, id'

    planilla_id = fields.Many2one('adt.planilla', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='planilla_id.company_id', store=True)
    trabajador_id = fields.Many2one('adt.planilla.trabajador', required=True, ondelete='restrict', index=True)
    name = fields.Char(related='trabajador_id.name')
    sequence = fields.Integer(default=10)
    bloque = fields.Selection(BLOQUES, required=True)
    monto_base = fields.Float('Sueldo / básico', digits=(16, 2))
    comision = fields.Float(digits=(16, 2))
    dias_trabajados = fields.Integer()
    faltas = fields.Integer(compute='_compute_faltas', store=True)
    descontar_faltas = fields.Boolean(default=True)
    descuento_ids = fields.One2many('adt.planilla.descuento', 'linea_id', string='Descuentos')
    prestamo_omitido_ids = fields.Many2many('adt.planilla.prestamo', 'adt_planilla_linea_prestamo_omitido_rel',
                                            'linea_id', 'prestamo_id', string='Pasados al siguiente periodo')
    descuento_total = fields.Float(compute='_compute_total', store=True, digits=(16, 2))
    ingreso = fields.Float(compute='_compute_total', store=True, digits=(16, 2))
    total = fields.Float('Total a pagar', compute='_compute_total', store=True, digits=(16, 2))
    pagado = fields.Boolean(index=True)
    fecha_pago = fields.Date()

    _sql_constraints = [
        ('trabajador_unico', 'UNIQUE(planilla_id, trabajador_id)', 'El trabajador ya está en la planilla.'),
        ('montos_positivos', 'CHECK(monto_base >= 0 AND comision >= 0 AND dias_trabajados >= 0)',
         'Los montos y los días no pueden ser negativos.'),
    ]

    @api.depends('planilla_id.dias_periodo', 'dias_trabajados')
    def _compute_faltas(self):
        for l in self:
            l.faltas = max((l.planilla_id.dias_periodo or 0) - (l.dias_trabajados or 0), 0)

    @api.depends('monto_base', 'comision', 'descuento_ids.monto')
    def _compute_total(self):
        for l in self:
            l.ingreso = r2(l.monto_base + l.comision)
            l.descuento_total = r2(sum(l.descuento_ids.mapped('monto')))
            l.total = r2(l.ingreso - l.descuento_total)

    def _check_editable(self):
        for l in self:
            if l.pagado:
                raise UserError(_('El sueldo de %s ya se pagó: deshaz el pago para cambiarlo.') % l.name)

    def _sync_faltas(self):
        """Descuento por faltas = sueldo (o básico) ÷ días del periodo × días no trabajados."""
        Descuento = self.env['adt.planilla.descuento']
        for l in self.filtered(lambda x: not x.pagado):
            auto = l.descuento_ids.filtered(lambda d: d.concepto == 'falta' and d.automatico)
            dias = l.planilla_id.dias_periodo
            monto = r2(l.monto_base / dias * l.faltas) if l.descontar_faltas and dias and l.faltas else 0.0
            if monto <= CENTIMO:
                auto.unlink()
                continue
            nota = _('%s día(s) sin trabajar') % l.faltas
            if auto:
                auto[0].write({'monto': monto, 'nota': nota})
                auto[1:].unlink()
            else:
                Descuento.create({'linea_id': l.id, 'concepto': 'falta', 'monto': monto, 'nota': nota,
                                  'automatico': True})

    def _sync_prestamos(self):
        """Agrega una parte de cada adelanto o préstamo pendiente. No se adelantan partes: un periodo
        la recibe si no pasa del límite (el periodo actual o el elegido; si ese sueldo ya se pagó,
        el siguiente pago del trabajador)."""
        Prestamo = self.env['adt.planilla.prestamo']
        Descuento = self.env['adt.planilla.descuento']
        for l in self.filtered(lambda x: not x.pagado):
            p = l.planilla_id
            prestamos = Prestamo.search([
                ('trabajador_id', '=', l.trabajador_id.id), ('estado', '=', 'activo'),
                ('fecha_descuento', '<=', p.fecha_fin)], order='fecha_descuento, id')
            for pr in prestamos - l.descuento_ids.mapped('prestamo_id') - l.prestamo_omitido_ids:
                if p.fecha_inicio > pr._limite(p.frecuencia):
                    continue
                monto = r2(min(pr.cuota, pr.saldo))
                if monto > CENTIMO:
                    Descuento.create({'linea_id': l.id, 'concepto': 'adelanto' if pr.cuotas == 1 else 'prestamo',
                                      'monto': monto, 'prestamo_id': pr.id, 'nota': pr.name or False})


class AdtPlanillaDescuento(models.Model):
    _name = 'adt.planilla.descuento'
    _description = 'Descuento de planilla'
    _order = 'id'

    linea_id = fields.Many2one('adt.planilla.linea', required=True, ondelete='cascade', index=True)
    planilla_id = fields.Many2one(related='linea_id.planilla_id', store=True, index=True)
    trabajador_id = fields.Many2one(related='linea_id.trabajador_id', store=True, index=True)
    company_id = fields.Many2one(related='linea_id.company_id', store=True)
    concepto = fields.Selection(CONCEPTOS, required=True, default='otro')
    monto = fields.Float(digits=(16, 2), required=True)
    nota = fields.Char()
    automatico = fields.Boolean(help='Descuento por faltas calculado a partir de los días trabajados.')
    prestamo_id = fields.Many2one('adt.planilla.prestamo', ondelete='restrict', index=True)

    _sql_constraints = [('monto_positivo', 'CHECK(monto > 0)', 'El descuento debe ser mayor a cero.')]

    def etiqueta(self):
        self.ensure_one()
        texto = dict(CONCEPTOS)[self.concepto]
        if self.prestamo_id and self.prestamo_id.cuotas > 1:
            texto = _('Préstamo, parte %s de %s') % (
                self.prestamo_id.descuento_ids.ids.index(self.id) + 1, self.prestamo_id.cuotas)
        return texto


class AdtFlota360Planilla(models.AbstractModel):
    """API de la vista JS de la planilla."""
    _inherit = 'adt.flota360'

    # ------------------------------------------------------------------ acceso y lectura

    def _pl_check(self):
        if not any(self.env.user.has_group(g) for g in GRUPOS):
            raise AccessError(_('No tienes acceso a la planilla.'))

    def _pl_get(self, model, rec_id, mensaje):
        self._pl_check()
        rec = self.env[model].browse(int(rec_id or 0)).exists()
        if not rec:
            raise UserError(mensaje)
        return rec

    def _pl_planilla(self, planilla_id):
        return self._pl_get('adt.planilla', planilla_id, _('La planilla ya no existe.'))

    def _pl_linea(self, linea_id, editable=True):
        linea = self._pl_get('adt.planilla.linea', linea_id, _('La fila ya no existe.'))
        if editable:
            linea._check_editable()
        return linea

    @staticmethod
    def _pl_fecha(f):
        return fields.Date.to_string(f) if f else ''

    @staticmethod
    def _pl_monto(valor, campo):
        try:
            monto = r2(float(valor or 0))
        except (TypeError, ValueError):
            raise UserError(_('%s no es un número válido.') % campo)
        if monto < 0:
            raise UserError(_('%s no puede ser negativo.') % campo)
        return monto

    def _pl_periodos(self, frecuencia, desde=None):
        """El periodo de «desde» (hoy por defecto) y los dos siguientes, para elegir cuándo descontar."""
        inicio = periodo_inicio(frecuencia, desde or fields.Date.context_today(self))
        res = []
        for rel in RELATIVOS[frecuencia]:
            res.append({'inicio': self._pl_fecha(inicio), 'fin': self._pl_fecha(periodo_fin(frecuencia, inicio)),
                        'relativo': rel, 'etiqueta': periodo_etiqueta(frecuencia, inicio)})
            inicio = periodo_siguiente(frecuencia, inicio)
        return res

    def _pl_prestamo_dict(self, p):
        frec = p.trabajador_id.frecuencia
        return {
            'id': p.id, 'nota': p.name or '', 'trabajador': p.trabajador_id.name, 'trabajador_id': p.trabajador_id.id,
            'frecuencia': frec, 'fecha': self._pl_fecha(p.fecha), 'desde': self._pl_fecha(p.fecha_descuento),
            'desde_txt': periodo_etiqueta(frec, periodo_inicio(frec, p.fecha_descuento)),
            'total': p.monto_total, 'cuotas': p.cuotas, 'cuota': p.cuota, 'descontado': p.descontado,
            'saldo': p.saldo, 'estado': p.estado, 'partes_hechas': len(p.descuento_ids),
            'proximo': p._proximo(),
            'borrable': not p.descuento_ids.filtered(lambda d: d.linea_id.pagado),
            'historial': [{'planilla': d.planilla_id.name, 'pagado': d.linea_id.pagado, 'monto': d.monto}
                          for d in p.descuento_ids.sorted(lambda d: d.planilla_id.fecha_inicio)],
        }

    def _pl_linea_dict(self, l):
        return {
            'id': l.id, 'nombre': l.name, 'trabajador_id': l.trabajador_id.id, 'bloque': l.bloque,
            'monto_base': l.monto_base, 'comision': l.comision, 'dias': l.dias_trabajados, 'faltas': l.faltas,
            'descontar_faltas': l.descontar_faltas, 'ingreso': l.ingreso, 'descuento_total': l.descuento_total,
            'total': l.total, 'pagado': l.pagado, 'fecha_pago': self._pl_fecha(l.fecha_pago),
            'descuentos': [{
                'id': d.id, 'concepto': d.concepto, 'etiqueta': d.etiqueta(), 'monto': d.monto,
                'nota': d.nota or '', 'automatico': d.automatico, 'prestamo_id': d.prestamo_id.id or False,
                'saldo': d.prestamo_id.saldo if d.prestamo_id else 0.0,
                'entregado': self._pl_fecha(d.prestamo_id.fecha) if d.prestamo_id else '',
            } for d in l.descuento_ids],
            'omitidos': [{'id': p.id, 'nota': p.name or '', 'saldo': p.saldo, 'cuotas': p.cuotas}
                         for p in l.prestamo_omitido_ids.filtered(lambda p: p.estado == 'activo')],
        }

    def _pl_planilla_dict(self, p):
        lineas = p.linea_ids
        fijo = lineas.filtered(lambda l: l.bloque == 'fijo')
        pendientes = lineas.filtered(lambda l: not l.pagado)
        hoy = fields.Date.context_today(self)
        anteriores = self.env['adt.planilla'].search([
            ('company_id', '=', p.company_id.id), ('frecuencia', '=', p.frecuencia),
            ('fecha_inicio', '<', p.fecha_inicio), ('estado', '!=', 'pagada'), ('total_neto', '>', 0)],
            order='fecha_inicio desc', limit=6)
        return {
            'id': p.id, 'nombre': p.name, 'frecuencia': p.frecuencia,
            'frecuencia_txt': dict(FRECUENCIAS)[p.frecuencia], 'inicio': self._pl_fecha(p.fecha_inicio),
            'fin': self._pl_fecha(p.fecha_fin), 'dias_periodo': p.dias_periodo, 'estado': p.estado,
            'nota': p.nota or '',
            'anterior': self._pl_fecha(periodo_anterior(p.frecuencia, p.fecha_inicio)),
            'siguiente': self._pl_fecha(periodo_siguiente(p.frecuencia, p.fecha_inicio)),
            'momento': 'actual' if p.fecha_inicio <= hoy <= periodo_siguiente(p.frecuencia, p.fecha_inicio) - timedelta(days=1)
                       else ('futuro' if p.fecha_inicio > hoy else 'pasado'),
            'totales': {'fijo': p.total_fijo, 'basico': p.total_basico, 'comision': p.total_comision,
                        'descuento': p.total_descuento, 'neto': p.total_neto,
                        'neto_fijo': r2(sum(fijo.mapped('total'))),
                        'neto_comision': r2(sum((lineas - fijo).mapped('total'))),
                        'pendiente': r2(sum(pendientes.mapped('total'))),
                        'pagado': r2(sum((lineas - pendientes).mapped('total')))},
            'indicadores': {
                'trabajadores': len(lineas),
                'con_pago': len(lineas.filtered(lambda l: l.total > CENTIMO)),
                'sin_pago': len(lineas.filtered(lambda l: l.total <= CENTIMO)),
                'con_descuento': len(lineas.filtered(lambda l: l.descuento_total > CENTIMO)),
                'pagados': len(lineas) - len(pendientes),
            },
            'lineas': [self._pl_linea_dict(l) for l in lineas],
            'observaciones': p.observaciones(),
            'atrasadas': [{'inicio': self._pl_fecha(a.fecha_inicio), 'nombre': a.name,
                           'pendiente': r2(sum(a.linea_ids.filtered(lambda l: not l.pagado).mapped('total')))}
                          for a in anteriores],
        }

    # ------------------------------------------------------------------ planilla

    @api.model
    def pl_inicio(self):
        self._pl_check()
        Trabajador = self.env['adt.planilla.trabajador']
        return {
            'hoy': self._pl_fecha(fields.Date.context_today(self)),
            'frecuencias': [{
                'k': k, 'texto': t, 'trabajadores': Trabajador.search_count([('frecuencia', '=', k), ('company_id', '=', self.env.company.id)]),
                'periodos': self._pl_periodos(k),
            } for k, t in FRECUENCIAS],
        }

    @api.model
    def pl_periodo(self, frecuencia, fecha=None):
        """Abre (y crea si hace falta) la planilla del periodo que contiene «fecha»."""
        self._pl_check()
        return self._pl_planilla_dict(self.env['adt.planilla'].obtener(
            frecuencia, fecha or fields.Date.context_today(self)))

    @api.model
    def pl_planilla(self, planilla_id):
        return self._pl_planilla_dict(self._pl_planilla(planilla_id))

    @api.model
    def pl_accion(self, planilla_id, accion, valor=None):
        p = self._pl_planilla(planilla_id)
        if accion == 'dias':
            p.cambiar_dias(valor)
        elif accion == 'nota':
            p.nota = valor or False
        else:
            raise UserError(_('Acción no válida.'))
        return self._pl_planilla_dict(p)

    @api.model
    def pl_pagar(self, planilla_id, linea_id=None):
        """Paga una fila o, sin «linea_id», todas las pendientes de la planilla."""
        p = self._pl_planilla(planilla_id)
        lineas = None
        if linea_id:
            lineas = self._pl_linea(linea_id, editable=False)
            if lineas.planilla_id != p:
                raise UserError(_('La fila no es de esta planilla.'))
        p.pagar(lineas)
        return self._pl_planilla_dict(p)

    @api.model
    def pl_deshacer_pago(self, linea_id):
        linea = self._pl_linea(linea_id, editable=False)
        linea.write({'pagado': False, 'fecha_pago': False})
        return self._pl_planilla_dict(linea.planilla_id)

    @api.model
    def pl_pdf(self, planilla_id):
        return self.env.ref('adt_flota_360.action_report_planilla').report_action(self._pl_planilla(planilla_id))

    @api.model
    def pl_linea(self, linea_id, campo, valor):
        """Guarda un dato de la fila: días, sueldo/básico, comisión o descontar faltas."""
        linea = self._pl_linea(linea_id)
        if campo == 'dias':
            try:
                dias = int(float(valor or 0))
            except (TypeError, ValueError):
                raise UserError(_('Los días no son un número válido.'))
            if not 0 <= dias <= linea.planilla_id.dias_periodo:
                raise UserError(_('Los días trabajados deben estar entre 0 y %s.') % linea.planilla_id.dias_periodo)
            linea.dias_trabajados = dias
        elif campo == 'monto_base':
            linea.monto_base = self._pl_monto(valor, _('El sueldo'))
        elif campo == 'comision':
            if linea.bloque != 'comision':
                raise UserError(_('Este trabajador no recibe comisiones.'))
            linea.comision = self._pl_monto(valor, _('La comisión'))
        elif campo == 'descontar_faltas':
            linea.descontar_faltas = bool(valor)
        else:
            raise UserError(_('Campo no válido.'))
        linea._sync_faltas()
        return self._pl_planilla_dict(linea.planilla_id)

    # ------------------------------------------------------------------ descuentos de una fila

    @api.model
    def pl_descuento(self, linea_id, monto, nota=None, descuento_id=None):
        """Crea un descuento «otro» o cambia el monto de un descuento de la fila."""
        linea = self._pl_linea(linea_id)
        monto = self._pl_monto(monto, _('El descuento'))
        Descuento = self.env['adt.planilla.descuento']
        if descuento_id:
            d = Descuento.browse(int(descuento_id)).exists()
            if not d or d.linea_id != linea:
                raise UserError(_('El descuento ya no existe.'))
            if d.automatico:
                raise UserError(_('El descuento por faltas se calcula con los días trabajados.'))
            if monto <= CENTIMO:
                return self.pl_descuento_borrar(d.id)
            if d.prestamo_id and monto > r2(d.prestamo_id.saldo + d.monto) + CENTIMO:
                raise UserError(_('No puede ser mayor a lo que falta descontar (%s).')
                                % soles(d.prestamo_id.saldo + d.monto))
            vals = {'monto': monto}
            if nota is not None and not d.prestamo_id:
                vals['nota'] = nota
            d.write(vals)
        else:
            if monto <= CENTIMO:
                raise UserError(_('El descuento debe ser mayor a cero.'))
            Descuento.create({'linea_id': linea.id, 'concepto': 'otro', 'monto': monto, 'nota': nota or False})
        return self._pl_planilla_dict(linea.planilla_id)

    @api.model
    def pl_descuento_borrar(self, descuento_id):
        d = self._pl_get('adt.planilla.descuento', descuento_id, _('El descuento ya no existe.'))
        linea = d.linea_id
        linea._check_editable()
        if d.automatico:
            linea.descontar_faltas = False
        elif d.prestamo_id:
            # Se pasa al siguiente periodo: el saldo sigue y se descuenta en la próxima planilla.
            linea.prestamo_omitido_ids = [(4, d.prestamo_id.id)]
        d.unlink()
        return self._pl_planilla_dict(linea.planilla_id)

    @api.model
    def pl_prestamo_reponer(self, linea_id, prestamo_id):
        """Vuelve a descontar en este periodo un adelanto que se había pasado al siguiente."""
        linea = self._pl_linea(linea_id)
        linea.prestamo_omitido_ids = [(3, int(prestamo_id))]
        linea._sync_prestamos()
        return self._pl_planilla_dict(linea.planilla_id)

    # ------------------------------------------------------------------ trabajadores

    @api.model
    def pl_trabajadores(self):
        self._pl_check()
        res = []
        for t in self.env['adt.planilla.trabajador'].with_context(active_test=False).search(
                [('company_id', 'in', self.env.companies.ids)], order='active desc, bloque desc, sequence, id'):
            vivos = t.prestamo_ids.filtered(lambda p: p.estado != 'terminado')
            # Periodos recientes en que ya se le pagó (para no ofrecerlos al programar un descuento).
            pagados = self.env['adt.planilla.linea'].search([
                ('trabajador_id', '=', t.id), ('pagado', '=', True), ('planilla_id.frecuencia', '=', t.frecuencia),
                ('planilla_id.fecha_fin', '>=', fields.Date.context_today(self) - timedelta(days=7))])
            res.append({'pagados': sorted({self._pl_fecha(f) for f in pagados.mapped('planilla_id.fecha_inicio')}),'id': t.id, 'nombre': t.name, 'bloque': t.bloque, 'frecuencia': t.frecuencia,
                        'monto': t.monto, 'activo': t.active, 'nota': t.nota or '',
                        'prestamos': len(vivos), 'saldo': r2(sum(vivos.mapped('saldo')))})
        return res

    @api.model
    def pl_trabajador_guardar(self, vals, trabajador_id=None):
        self._pl_check()
        Trabajador = self.env['adt.planilla.trabajador'].with_context(active_test=False)
        datos = {}
        if 'nombre' in vals:
            datos['name'] = (vals['nombre'] or '').strip()
            if not datos['name']:
                raise UserError(_('Escribe el nombre del trabajador.'))
        if vals.get('bloque') in dict(BLOQUES):
            datos['bloque'] = vals['bloque']
        if vals.get('frecuencia') in dict(FRECUENCIAS):
            datos['frecuencia'] = vals['frecuencia']
        if 'monto' in vals:
            datos['monto'] = self._pl_monto(vals['monto'], _('El sueldo'))
        if 'activo' in vals:
            datos['active'] = bool(vals['activo'])
        if 'nota' in vals:
            datos['nota'] = vals['nota'] or False
        if trabajador_id:
            t = Trabajador.browse(int(trabajador_id)).exists()
            if not t:
                raise UserError(_('El trabajador ya no existe.'))
            # Las filas sin pagar toman el cambio de sueldo y de bloque; las pagadas no.
            pendientes = self.env['adt.planilla.linea'].search([('trabajador_id', '=', t.id), ('pagado', '=', False)])
            if 'monto' in datos:
                lineas = pendientes.filtered(lambda l: abs(l.monto_base - t.monto) <= CENTIMO)
                lineas.write({'monto_base': datos['monto']})
                lineas._sync_faltas()
            if 'bloque' in datos:
                pendientes.write({'bloque': datos['bloque']})
                if datos['bloque'] == 'fijo':
                    pendientes.write({'comision': 0.0})
            t.write(datos)
        else:
            if not datos.get('name'):
                raise UserError(_('Escribe el nombre del trabajador.'))
            ultimo = Trabajador.search([], order='sequence desc', limit=1)
            datos['sequence'] = (ultimo.sequence or 0) + 1
            Trabajador.create(datos)
        return self.pl_trabajadores()

    # ------------------------------------------------------------------ adelantos y préstamos

    @api.model
    def pl_entregas(self):
        self._pl_check()
        entregas = self.env['adt.planilla.prestamo'].search([('company_id', 'in', self.env.companies.ids)])
        orden = {'activo': 0, 'pausado': 1, 'terminado': 2}
        return [self._pl_prestamo_dict(p) for p in entregas.sorted(lambda p: (orden[p.estado], p.fecha_descuento))]

    @api.model
    def pl_entrega_crear(self, trabajador_id, monto, desde, cuotas=1, nota=None, fecha=None):
        trabajador = self._pl_get('adt.planilla.trabajador', trabajador_id, _('El trabajador ya no existe.'))
        total = self._pl_monto(monto, _('El monto'))
        try:
            cuotas = int(cuotas or 1)
        except (TypeError, ValueError):
            raise UserError(_('El número de partes no es válido.'))
        if total <= CENTIMO:
            raise UserError(_('El monto debe ser mayor a cero.'))
        if cuotas < 1:
            raise UserError(_('Debe descontarse en al menos una parte.'))
        p = self.env['adt.planilla.prestamo'].create({
            'trabajador_id': trabajador.id, 'monto_total': total, 'cuotas': cuotas,
            'fecha_descuento': desde or fields.Date.context_today(self),
            'fecha': fecha or fields.Date.context_today(self), 'name': (nota or '').strip()})
        p._resincronizar()
        return self._pl_prestamo_dict(p)

    @api.model
    def pl_entrega_editar(self, prestamo_id, vals):
        p = self._pl_get('adt.planilla.prestamo', prestamo_id, _('El registro ya no existe.'))
        datos = {}
        if 'nota' in vals:
            datos['name'] = (vals['nota'] or '').strip()
        if 'pausado' in vals:
            datos['pausado'] = bool(vals['pausado'])
        if vals.get('desde'):
            datos['fecha_descuento'] = vals['desde']
        p.write(datos)
        if {'pausado', 'fecha_descuento'} & set(datos):
            p._resincronizar()
        return self._pl_prestamo_dict(p)

    @api.model
    def pl_entrega_borrar(self, prestamo_id):
        self._pl_get('adt.planilla.prestamo', prestamo_id, _('El registro ya no existe.')).unlink()
        return True

    # ------------------------------------------------------------------ reportes

    @api.model
    def pl_reporte(self, desde, hasta, frecuencia=None):
        """Pagos por periodo, descuentos (total, por trabajador y por concepto) y acumulado por trabajador
        de las planillas que terminan (se pagan) entre «desde» y «hasta»: así una semana que cruza dos
        meses cuenta en uno solo. «anterior_con_datos»: fin de la última planilla antes de «desde» con
        trabajadores, para saltar a un mes con datos cuando el elegido está vacío."""
        self._pl_check()
        base = [('company_id', 'in', self.env.companies.ids), ('linea_ids', '!=', False)]
        if frecuencia in DIAS_DEFECTO:
            base.append(('frecuencia', '=', frecuencia))
        Planilla = self.env['adt.planilla']
        planillas = Planilla.search(base + [('fecha_fin', '>=', desde), ('fecha_fin', '<=', hasta)],
                                    order='fecha_inicio, frecuencia')
        anterior = Planilla.search(base + [('fecha_fin', '<', desde)], order='fecha_fin desc', limit=1)
        conceptos = dict(CONCEPTOS)
        periodos, por_frecuencia, por_concepto, trabajadores, detalle = [], {}, {}, {}, []
        totales = dict.fromkeys(('fijo', 'basico', 'comision', 'descuento', 'neto', 'pagado'), 0.0)
        for p in planillas:
            pagado = r2(sum(p.linea_ids.filtered('pagado').mapped('total')))
            fila = {'id': p.id, 'nombre': p.name, 'frecuencia': p.frecuencia, 'estado': p.estado,
                    'inicio': self._pl_fecha(p.fecha_inicio), 'fin': self._pl_fecha(p.fecha_fin),
                    'neto': p.total_neto, 'fijo': p.total_fijo, 'basico': p.total_basico,
                    'comision': p.total_comision, 'descuento': p.total_descuento, 'pagado': pagado,
                    'trabajadores': len(p.linea_ids)}
            periodos.append(fila)
            for k in totales:
                totales[k] += fila[k]
            f = por_frecuencia.setdefault(p.frecuencia, {'frecuencia': p.frecuencia, 'periodos': 0, 'neto': 0.0,
                                                         'descuento': 0.0})
            f['periodos'] += 1
            f['neto'] += p.total_neto
            f['descuento'] += p.total_descuento
            for l in p.linea_ids:
                t = trabajadores.setdefault(l.trabajador_id.id, {
                    'id': l.trabajador_id.id, 'nombre': l.name, 'bloque': l.bloque,
                    'frecuencia': l.trabajador_id.frecuencia, 'periodos': 0, 'ingreso': 0.0, 'comision': 0.0,
                    'descuento': 0.0, 'neto': 0.0, 'faltas': 0, 'conceptos': dict.fromkeys(conceptos, 0.0)})
                t['periodos'] += 1
                t['ingreso'] += l.ingreso
                t['comision'] += l.comision
                t['descuento'] += l.descuento_total
                t['neto'] += l.total
                t['faltas'] += l.faltas
                for d in l.descuento_ids:
                    t['conceptos'][d.concepto] += d.monto
                    por_concepto[d.concepto] = por_concepto.get(d.concepto, 0.0) + d.monto
                    detalle.append({'periodo': p.name, 'inicio': self._pl_fecha(p.fecha_inicio),
                                    'trabajador_id': l.trabajador_id.id, 'trabajador': l.name,
                                    'concepto': d.concepto, 'concepto_txt': d.etiqueta(), 'monto': d.monto,
                                    'nota': d.nota or ''})
        redondear = lambda d: {k: (r2(v) if isinstance(v, float) else v) for k, v in d.items()}  # noqa: E731
        for t in trabajadores.values():
            t['conceptos'] = redondear(t['conceptos'])
        pendientes = self.env['adt.planilla.prestamo'].search([
            ('estado', '!=', 'terminado'), ('company_id', 'in', self.env.companies.ids)])
        return {
            'anterior_con_datos': self._pl_fecha(anterior.fecha_fin),
            'periodos': periodos,
            'totales': redondear(dict(totales, periodos=len(planillas))),
            'por_frecuencia': [redondear(dict(v, frecuencia_txt=dict(FRECUENCIAS)[k]))
                               for k, v in por_frecuencia.items()],
            'por_concepto': [{'concepto': k, 'texto': conceptos[k], 'monto': r2(por_concepto[k])}
                             for k, _t in CONCEPTOS if por_concepto.get(k)],
            'trabajadores': sorted((redondear(t) for t in trabajadores.values()),
                                   key=lambda t: (t['bloque'] != 'fijo', t['nombre'])),
            'descuentos': detalle,
            'prestamos': [self._pl_prestamo_dict(p) for p in pendientes],
        }
