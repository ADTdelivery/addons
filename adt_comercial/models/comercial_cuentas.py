from datetime import timedelta, datetime, date
import calendar
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError, RedirectWarning, UserError
from odoo.http import request
from odoo import tools

import math
import logging
from math import trunc

_logger = logging.getLogger(__name__)


class ADTComercialCuentas(models.Model):
    _name = "adt.comercial.cuentas"
    _description = "ADT Módulo comercial - Cuentas"
    _inherit = ['mail.thread', 'mail.activity.mixin']


    reference_no = fields.Char(
        string='Referencia', required=True, readonly=True, default=lambda self: _('Nuevo'))
    state = fields.Selection(
        [("borrador", "Borrador"), ("aprobado", "Aprobado"), ("en_curso", "En curso"), ("cancelado", "Cancelado"),
         ("pagado", "Pagado")], default="borrador", string="Estado", tracking=1)

    #whether happen when a user see that account
    state_view = fields.Selection(
        [
            ("new","Nuevo") , ("visto","Visto")
        ] , default = "new" , string = "Asignado" , tracking = 1)


    # --- Copia fija de los datos del firmante (se toma al aprobar el crédito) ----------
    # Los documentos firmables leen esta copia: si después cambian los datos del contacto,
    # un contrato reimpreso sigue mostrando lo que se firmó.
    firma_fecha = fields.Datetime(string='Datos del firmante tomados el', readonly=True, copy=False)
    firma_doc_tipo = fields.Selection([('DNI', 'DNI'), ('CE', 'Carnet de Extranjería')],
                                      string='Tipo de documento', readonly=True, copy=False)
    firma_doc_numero = fields.Char(string='N° de documento', readonly=True, copy=False)
    firma_doc_verificado = fields.Boolean(string='Documento verificado', readonly=True, copy=False)
    firma_nombres = fields.Char(string='Nombres', readonly=True, copy=False)
    firma_apellido_paterno = fields.Char(string='Apellido paterno', readonly=True, copy=False)
    firma_apellido_materno = fields.Char(string='Apellido materno', readonly=True, copy=False)
    firma_direccion = fields.Char(string='Dirección', readonly=True, copy=False)
    firma_referencia = fields.Char(string='Referencia', readonly=True, copy=False)
    firma_distrito = fields.Char(string='Distrito', readonly=True, copy=False)
    firma_provincia = fields.Char(string='Provincia', readonly=True, copy=False)
    firma_departamento = fields.Char(string='Departamento', readonly=True, copy=False)
    firma_ubigeo = fields.Char(string='Ubigeo', readonly=True, copy=False)
    firma_celular = fields.Char(string='Celular', readonly=True, copy=False)

    def _adt_tomar_datos_firmante(self):
        """Valida al cliente (bloquea si falta algo) y guarda la copia fija."""
        for cuenta in self:
            datos = cuenta.partner_id.adt_datos_legales()
            cuenta.write({
                'firma_fecha': fields.Datetime.now(),
                'firma_doc_tipo': datos['doc_tipo'],
                'firma_doc_numero': datos['doc_numero'],
                'firma_doc_verificado': datos['doc_verificado'],
                'firma_nombres': datos['nombres'],
                'firma_apellido_paterno': datos['apellido_paterno'],
                'firma_apellido_materno': datos['apellido_materno'],
                'firma_direccion': datos['direccion'],
                'firma_referencia': datos['referencia'] or False,
                'firma_distrito': datos['distrito'],
                'firma_provincia': datos['provincia'],
                'firma_departamento': datos['departamento'],
                'firma_ubigeo': datos['ubigeo'],
                'firma_celular': datos['celular'],
            })

    def _adt_datos_firmante(self, validar=True):
        """Datos del firmante para imprimir: la copia fija si existe; si no (cuentas aprobadas
        antes de existir la copia), los datos actuales del contacto. Con `validar` bloquea si están incompletos."""
        self.ensure_one()
        if not self.firma_fecha:
            return self.partner_id.adt_datos_legales(validar=validar)
        es_ce = self.firma_doc_tipo == 'CE'
        partes = [self.firma_direccion, self.firma_distrito, self.firma_provincia, self.firma_departamento]
        return {
            'doc_tipo': self.firma_doc_tipo,
            'doc_tipo_puntos': 'C.E.' if es_ce else 'D.N.I.',
            'doc_tipo_nombre': 'Carnet de Extranjería' if es_ce else 'Documento Nacional de Identidad',
            'doc_numero': self.firma_doc_numero,
            'nombres': self.firma_nombres,
            'apellido_paterno': self.firma_apellido_paterno,
            'apellido_materno': self.firma_apellido_materno,
            'nombre_completo': ' '.join(filter(None, [self.firma_nombres, self.firma_apellido_paterno,
                                                      self.firma_apellido_materno])),
            'direccion': self.firma_direccion,
            'referencia': self.firma_referencia or '',
            'distrito': self.firma_distrito,
            'provincia': self.firma_provincia,
            'departamento': self.firma_departamento,
            'ubigeo': self.firma_ubigeo,
            'direccion_completa': ', '.join(p for p in partes if p),
            'celular': self.firma_celular,
            'doc_verificado': self.firma_doc_verificado,
        }

    def aprobar_cuenta(self):
        # Sin datos completos del cliente no se aprueba: el contrato no puede salir en blanco.
        self._adt_tomar_datos_firmante()
        for cuenta in self:
            cuenta.write({'state': 'en_curso',
                          'reference_no': self.env['ir.sequence'].next_by_code('comercial.cuentas')})
            cuenta.vehiculo_id.write({'disponible': False})
            # Si ya existen cuotas pre-generadas (por ej. via cronograma por tramos), no sobreescribir
            if not cuenta.cuota_ids:
                cuenta.generar_cuotas()

    def action_cronograma_tramos(self):
        self.ensure_one()
        return {
            'name': 'Cronograma por Tramos',
            'res_model': 'adt.cronograma.tramos.wizard',
            'view_mode': 'form',
            'context': {
                'default_cuenta_id': self.id,
                'default_periodicidad': self.periodicidad or 'quincena',
                'default_fecha_inicio': self.fecha_gracia,
                'default_monto_fraccionado': self.monto_fraccionado,
                'default_cuota_gracia': self.cuota_gracia,
            },
            'target': 'new',
            'type': 'ir.actions.act_window',
        }

    def action_cancelar_credito(self):
        self.ensure_one()
        return {
            'name': _('Cancelar crédito'),
            'res_model': 'adt.cancelar.credito.wizard',
            'view_mode': 'form',
            'context': {'default_cuenta_id': self.id},
            'target': 'new',
            'type': 'ir.actions.act_window',
        }

    def cancelar_cuenta(self):
        for cuenta in self:
            cuenta.write({'state': 'cancelado'})
            cuenta.vehiculo_id.write({'disponible': True})

    def recuperar_vehiculo(self):
        for cuenta in self:
            cuenta.write({'recuperado': True})
            cuenta.cancelar_cuenta()

    def restablecer_vehiculo(self):
        for cuenta in self:
            cuenta.write({'recuperado': False, 'state': 'en_curso'})
            cuenta.vehiculo_id.write({'disponible': False})

    @api.depends('state')
    def name_get(self):
        result = []
        for cuenta in self:
            name = cuenta.reference_no + " - " + cuenta.partner_id.name

            result.append((cuenta.id, name))
        return result

    partner_id = fields.Many2one("res.partner", "Socio", tracking=2)
    partner_document = fields.Char(string="Documento", related="partner_id.vat", readonly=True)
    mobile = fields.Char(related="partner_id.phone_sanitized")
    user_id = fields.Many2one(
        "res.users", string="Vendedor", default=lambda self: self.env.user)

    fecha_desembolso = fields.Date(
        string="Fecha de desembolso", default=fields.Date.today)
    fecha_entrega = fields.Date(
        string="Fecha de entrega", default=fields.Date.today)

    fecha_cierre = fields.Integer(string="Fecha de cierre", default=1)

    company_id = fields.Many2one("res.company", string="Company", required=True, readonly=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one("res.currency",
                                  string="Company Currency", readonly=True, related="company_id.currency_id")

    periodicidad = fields.Selection(
        [('semanal', 'Semanal'), ('quincena', 'Quincenal'), ('mensual', 'Mensual')], default="quincena",
        string="Periodo")
    monto_total = fields.Monetary(string="Valor total del vehículo", default=0)
    # monto_financiado = fields.Monetary(string="Monto financiado", default=0)
    monto_inicial = fields.Monetary(string="Inicial", default=0)

    monto_fraccionado = fields.Monetary(string="Monto fraccionado", default=0)
    cuota_gracia = fields.Monetary(string="Cuota de gracia", default=0)
    fecha_gracia = fields.Date(
        string="Fecha de gracia", default=fields.Date.today)

    asesor = fields.Selection([
        ('1', 'Rogers Héctor Vizarreta Puchuri'),
        ('2', 'Luis Bullón Aponte '),
        ('3', 'Jaico Cervera Luna')
    ], string='Asesor')

    # Tipo de financiera dinamico desde catalogo.
    tipo_financiera_id = fields.Many2one(
        'adt.comercial.financiera',
        string='Tipo de Financiera',
        tracking=True,
        ondelete='restrict',
    )

    cuota_inicio_1 = fields.Integer(string="Cuota inicio 1", default=0)
    cuota_fin_1 = fields.Integer(string="Cuota fin 1", default=0)
    monto_1 = fields.Monetary(string="Monto 1 ", default=0)

    cuota_inicio_2 = fields.Integer(string="Cuota inicio 2", default=0)
    cuota_fin_2 = fields.Integer(string="Cuota fin 2", default=0)
    monto_2 = fields.Monetary(string="Monto 2", default=0)

    qty_cuotas = fields.Integer(string="Total de cuotas", default=24)
    monto_cuota = fields.Monetary(string="Monto de cuota", default=0)

    vehiculo_id = fields.Many2one("fleet.vehicle", string="Moto")
    moto_marca = fields.Char(
        string="Marca", related="vehiculo_id.model_id.brand_id.name")
    moto_modelo = fields.Char(
        string="Modelo", related="vehiculo_id.model_id.name")
    moto_chasis = fields.Char(string="Chasis", related="vehiculo_id.vin_sn")
    moto_tarjeta = fields.Char(string="Tarjeta de propiedad")
    moto_placa = fields.Char(string="Número de placa",
                             related="vehiculo_id.license_plate")
    gps_chip = fields.Char(string="GPS Chip")
    gps_activo = fields.Boolean(string="GPS activo")
    soat_activo = fields.Boolean(string="SOAT")

    cuotas_saldo = fields.Monetary(
        string="Saldo restante", compute="_compute_pagado_restante")
    cuotas_pagado = fields.Monetary(
        string="Total pagado", compute="_compute_pagado_restante")
    cuotas_retrasado = fields.Monetary(
        string="Total retrasado", compute="_compute_pagado_restante")
    qty_cuotas_restantes = fields.Integer(
        string="Cuotas restantes", compute="_compute_qty_cuotas")
    qty_cuotas_pagadas = fields.Integer(
        string="Cuotas pagadas", compute="_compute_qty_cuotas")
    qty_cuotas_retrasado = fields.Integer(
        string="Cuotas retrasadas", compute="_compute_qty_cuotas")

    recuperado = fields.Boolean(string="Recuperado", readonly=True)

    message = fields.Char()

    mora_pendiente = fields.Float(
        string="Mora pendiente por cobrar",
        compute="_compute_mora_total",
        store=True
    )

    mora_dias_total = fields.Integer(
        string="Días de mora por cobrar",
        compute="_compute_mora_total",
        store=True
    )

    is_available_pay_mora = fields.Boolean(string="¿Paga Mora?")

    captura_prioridad = fields.Selection([
        ('normal', 'Normal'),
        ('urgente', 'Urgente')
    ], string='Prioridad de Captura', default='', tracking=True)

    @api.onchange('fecha_desembolso')
    def fecha_desembolso_change(self):
        temp_date = int(self.fecha_desembolso.strftime("%d"))
        general_message = "La fecha de cierre es aproximada,en caso no cumpla puede ser modificado"
        exception_message = "Ojo : Fecha límite por lo tanto sera pasado para el siguiente cierre"

        year = int(self.fecha_desembolso.strftime("%Y"))
        month = int(self.fecha_desembolso.strftime("%m"))
        num_days = calendar.monthrange( year, month)[1]

        CIERRE_1 = 23
        CIERRE_2 = 5
        CIERRE_3 = 10
        CIERRE_4 = 15

        if 1 <= temp_date < 8:
            self.fecha_cierre = CIERRE_1
            self.message = general_message
        if 9 <= temp_date < 15:
            self.fecha_cierre = CIERRE_2
            self.message = general_message
        if 16 <= temp_date < 25:
            self.fecha_cierre = CIERRE_3
            self.message = general_message
        if 26 <= temp_date <= 29:
            self.fecha_cierre = CIERRE_4
            self.message = general_message

        if num_days == 30:
            if temp_date == 30:
                self.fecha_cierre = CIERRE_1

        if num_days == 31:
            if temp_date == 30:
                self.fecha_cierre = 15
                self.message = general_message

            if temp_date == 31:
                self.fecha_cierre = CIERRE_1
                self.message = exception_message

        if temp_date == 8:
            self.fecha_cierre = CIERRE_2
            self.message = exception_message
        if temp_date == 15:
            self.fecha_cierre = CIERRE_3
            self.message = exception_message
        if temp_date == 25:
            self.fecha_cierre = CIERRE_4
            self.message = exception_message



    def prueba_data(self):
        for data in self:
            print(str(data.cuota_ids))
            for cuota in data.cuota_ids:
                account_payment = request.env['account.payment']\
                    .search([('cuota_id', '=', cuota.id)]).read([
                    'id',
                    'move_id',
                ])
                print(account_payment)
                if len(account_payment) > 0:
                    account_move = request.env['account.move'].search(
                        [('id', '=', account_payment[0]['move_id'][0])]).read([
                        'date',
                        'ref'
                    ])

                    print(str(account_payment[0]['id']))
                    asesora_data = request.env['mail.message'].search(
                        [
                            ('res_id', '=', account_payment[0]['id']),
                            ('model', '=', 'account.payment'),
                            ('author_id', '!=', False),
                        ],
                        order='create_date desc, id desc',
                        limit=1,
                    ).read([
                        'body',
                        'author_id'
                    ])
                    print(str(asesora_data))
                    _logger.info("Payment created successfully"+str(asesora_data))
                    cuota.real_date = str(account_move[0]['date'])
                    cuota.numero_operacion = str(account_move[0]['ref'])
                    cuota.x_asesora = self.emptyList(asesora_data)

                else:
                    cuota.real_date = ""
                    cuota.numero_operacion = ""
                    cuota.x_asesora = ""
    @api.depends('cuota_ids')
    def _compute_pagado_restante(self):
        for rec in self:
            rec.cuotas_saldo = sum(rec.cuota_ids.filtered(
                lambda x: x.state in ['pendiente', 'retrasado', 'a_cuenta'] and x.type == 'cuota').mapped('saldo'))

            rec.cuotas_pagado = sum(rec.cuota_ids.filtered(
                lambda x: x.state == 'pagado').mapped('monto'))

            rec.cuotas_retrasado = sum(rec.cuota_ids.filtered(
                lambda x: x.state == 'retrasado').mapped('monto'))

    @api.depends('cuota_ids')
    def _compute_qty_cuotas(self):
        for rec in self:
            rec.qty_cuotas_restantes = len(rec.cuota_ids.filtered(
                lambda x: x.state in ['pendiente', 'retrasado', 'a_cuenta'] and x.type == 'cuota'))
            pagadas = len(rec.cuota_ids.filtered(
                lambda x: x.state == 'pagado' and x.type == 'cuota'))
            rec.qty_cuotas_pagadas = pagadas
            rec.qty_cuotas_retrasado = len(rec.cuota_ids.filtered(
                lambda x: x.state == 'retrasado' and x.type == 'cuota'))

            if (pagadas > 0) and rec.state != 'cancelado':
                rec.state = 'en_curso'

        for rec in self:
            cuotas = rec.cuota_ids
            # Si no hay cuotas, no hay nada pagado: evita 0==0 → True
            pagadas_all = bool(cuotas) and (
                len(cuotas.filtered(lambda x: x.state == 'pagado')) == len(cuotas)
            )
            no_mora_pending = not cuotas.filtered(lambda x: (x.mora_pendiente or 0) > 0)

            if pagadas_all:
                if rec.is_available_pay_mora:
                    if no_mora_pending:
                        rec.state = 'pagado'
                    else:
                        rec.state = 'en_curso'
                else:
                    # marcar la cuenta como pagada
                    rec.state = 'pagado'
                    # buscar el estado de vehículo "Transferido" y actualizar el vehicle.state_id
                    try:
                        state = self.env['fleet.vehicle.state'].search([
                            ('name', '=', 'Transferido')
                        ], limit=1)
                        _logger.info('Found state: %s', state)
                        if state:
                            vehicle = getattr(rec, 'vehiculo_id', False)
                            if vehicle:
                                vehicle.write({'state_id': state.id})
                                _logger.info('Updated vehicle %s state to Transferido (id=%s)', vehicle.id, state.id)
                            else:
                                _logger.debug('No vehiculo_id set for cuenta %s, skipping vehicle state update', rec.id)
                        else:
                            _logger.debug('fleet.vehicle.state "Transferido" not found, skipping vehicle update for cuenta %s', rec.id)
                    except Exception:
                        _logger.exception('Failed to update vehicle state for cuenta %s', rec.id)


    cuota_ids = fields.One2many(
        "adt.comercial.cuotas", "cuenta_id", string="Pagos")

    """cuota2_ids = fields.One2many(
        "adt.comercial.cuotas", "cuenta_id", string="Pagos 2")"""

    attachment_ids = fields.Many2many("ir.attachment", string="Adjuntos")

    contrato_ids = fields.Many2many(
        "ir.attachment",
        "adt_comercial_cuentas_contrato_rel",
        "cuenta_id",
        "attachment_id",
        string="Contrato",
        help="Documentos del contrato. Solo se permiten archivos PDF o Word (.doc/.docx).",
    )

    @api.constrains('contrato_ids')
    def _check_contrato_ids_extension(self):
        allowed_ext = ('.pdf', '.doc', '.docx')
        for cuenta in self:
            for attachment in cuenta.contrato_ids:
                name = (attachment.name or '').lower()
                if not name.endswith(allowed_ext):
                    raise ValidationError(
                        'El archivo "%s" no es válido. Solo se permiten documentos PDF o Word (.doc/.docx) en Contrato.'
                        % attachment.name
                    )

    def action_ver_contrato(self):
        self.ensure_one()
        return {
            'name': 'Contrato',
            'res_model': 'adt.comercial.cuentas',
            'res_id': self.id,
            'view_mode': 'form',
            'view_id': self.env.ref('adt_comercial.adt_comercial_cuentas_contrato_form').id,
            'target': 'new',
            'type': 'ir.actions.act_window',
        }

    def refinanciar_cuotas(self):
        return {
            'name': "Refinanciar",
            'res_model': 'adt.registrar.refinanciamiento',
            'view_mode': 'form',
            'context': {
                'active_model': 'adt.comercial.cuentas',
                # 'active_ids': self.ids,
                # 'default_amount': self.monto,
                # 'default_fecha': date.today(),
                'default_monto_cuota': self.monto_cuota,
                'default_qty_cuotas': self.qty_cuotas,
                'default_periodicidad': self.periodicidad,
                'default_monto_refinanciado': self.cuotas_saldo,
                'default_cuenta_id': self.id,
            },
            'target': 'new',
            'type': 'ir.actions.act_window',
        }

    def agregar_mora(self):
        return {
            'name': 'Registrar cuota',
            'res_model': 'adt.registrar.mora',
            'view_mode': 'form',
            'context': {
                'active_model': 'adt.comercial.cuentas',
                # 'active_ids': self.ids,
                # 'default_amount': self.monto,
                # 'default_fecha': date.today(),

                'default_cuenta_id': self.id,
            },
            'target': 'new',
            'type': 'ir.actions.act_window',
        }

    def generar_cuotas(self):
        if self.monto_fraccionado <= 0:
            raise UserError(
                'Se debe establecer el monto fraccionado para continuar.')

        if self.monto_cuota <= 0 and self.qty_cuotas <= 0:
            raise UserError(
                'Se debe establecer el número de cuotas o el monto de la cuota para generar el cronograma.')

        monto_fraccionado = self.monto_fraccionado if self.monto_fraccionado else 0
        qty_cuotas = self.qty_cuotas if self.qty_cuotas else 0
        monto_cuota = self.monto_cuota if self.monto_cuota else 0
        cuota_gracia = self.cuota_gracia if self.cuota_gracia else 0

        if self.periodicidad == 'semanal':
            days = 7
        if self.periodicidad == 'quincena':
            days = 15
        elif self.periodicidad == 'mensual':
            days = 30

        a = []
        fecha_inicial = self.fecha_gracia + timedelta(days=0)

        # Cuota 0 solo se crea cuando hay un monto de gracia mayor a 0
        if cuota_gracia > 0:
            a.append(self.env["adt.comercial.cuotas"].create(
                {'name': 'Cuota 0', 'monto': cuota_gracia, 'fecha_cronograma': self.fecha_gracia,
                 'periodicidad': self.periodicidad}).id)

        if monto_cuota == 0:
            monto_cuota_mod = (monto_fraccionado - cuota_gracia) % qty_cuotas

            if monto_cuota_mod > 0:
                monto_cuota_temp = (
                                           (monto_fraccionado - cuota_gracia) - monto_cuota_mod) / qty_cuotas
            else:
                monto_cuota_temp = (monto_fraccionado -
                                    cuota_gracia) / qty_cuotas

            self.monto_cuota = monto_cuota_temp

            for i in range(qty_cuotas):
                fecha_inicial = fecha_inicial + timedelta(days=days)

                if i == (qty_cuotas - 1):
                    monto_cuota_temp += monto_cuota_mod

                a.append(self.env["adt.comercial.cuotas"].create(
                    {'name': 'Cuota ' + str(i + 1), 'monto': monto_cuota_temp, 'fecha_cronograma': fecha_inicial,
                     'periodicidad': self.periodicidad}).id)

        else:
            if self.cuota_inicio_2 != 0:
                print("Cuotas extras")
                #total_temp = qty_cuotas * monto_cuota
                total_temp = self.cuota_fin_1 * self.monto_1 + (qty_cuotas - self.cuota_fin_1) * self.monto_2
                # if total_temp > monto_financiado:
                #     raise UserError(
                #         'El monto calculado [cuotas * monto] es mayor al saldo a pagar. Por favor corrija la cantidad de cuotas o el monto.')

                # ? ASIGNACION DE CUOTAS
                #print(str(fecha_inicial))
                for i in range(qty_cuotas):

                    fecha_inicial = fecha_inicial + timedelta(days=days)
                    #print(str(fecha_inicial))

                    if i == (qty_cuotas - 1):
                        monto_cuota += ((monto_fraccionado -
                                         cuota_gracia) - total_temp)

                    if i < self.cuota_fin_1:
                        a.append(self.env["adt.comercial.cuotas"].create(
                            {'name': 'Cuota ' + str(i + 1), 'monto': self.monto_1, 'fecha_cronograma': fecha_inicial,
                             'periodicidad': self.periodicidad}).id)

                    if (self.cuota_inicio_2 - 1)<= i :
                        a.append(self.env["adt.comercial.cuotas"].create(
                            {'name': 'Cuota ' + str(i + 1), 'monto': self.monto_2, 'fecha_cronograma': fecha_inicial,
                             'periodicidad': self.periodicidad}).id)

            else:
                print("Cuotas normales")
                # for i in range(self.cuota_inicio_1,(self.cuota_fin_1 + 1)) :

                total_temp = qty_cuotas * monto_cuota
                # if total_temp > monto_financiado:
                #     raise UserError(
                #         'El monto calculado [cuotas * monto] es mayor al saldo a pagar. Por favor corrija la cantidad de cuotas o el monto.')

                # ? ASIGNACION DE CUOTAS
                for i in range(qty_cuotas):
                    fecha_inicial = fecha_inicial + timedelta(days=days)

                    if i == (qty_cuotas - 1):
                        monto_cuota += ((monto_fraccionado -
                                         cuota_gracia) - total_temp)

                    # if self.cuota_inicio_1 != 0  and self.cuota_fin_1 != 0 :
                    a.append(self.env["adt.comercial.cuotas"].create(
                        {'name': 'Cuota ' + str(i + 1), 'monto': monto_cuota, 'fecha_cronograma': fecha_inicial,
                         'periodicidad': self.periodicidad}).id)

        self.cuota_ids = [(6, 0, a)]

    def get_cronograma_report(self, cuenta):
        self.env.cr.execute("""
            select
                acc.name as cuota,
                TO_CHAR(acc.fecha_cronograma :: DATE, 'dd/mm/yyyy') as fecha_cronograma,
                round(coalesce(acc.monto, 0),2) as monto_cuota,
                round(coalesce(ap.amount, 0),2) as monto_pagado,
                TO_CHAR(coalesce(am.date, acc.fecha_cronograma) :: DATE, 'dd/mm/yyyy') as fecha_pago,
                coalesce(am.ref, 'Pendiente') as operacion,
                acc.resumen_observaciones as observaciones
            from adt_comercial_cuotas acc
            left join account_payment ap on acc.id=ap.cuota_id 
            left join account_move am on ap.move_id=am.id
            where acc.cuenta_id={}
            order by acc.fecha_cronograma
            """.format(cuenta))

        result = self.env.cr.dictfetchall()
        return result

    def emptyList(self,data):
        if not data:
            return ""
        author = data[0].get('author_id')
        if author and isinstance(author, (list, tuple)) and len(author) > 1:
            return str(author[1])
        return ""

    @api.depends('cuota_ids', 'cuota_ids.mora_total','cuota_ids.mora_pendiente', 'cuota_ids.mora_estado_texto', 'cuota_ids.mora_dias')
    def _compute_mora_total(self):
        for record in self:
            mora_pendiente = 0.0
            total_dias = 0

            for cuota in record.cuota_ids:
            
                # Si la cuota tiene mora pendiente (incluye pago parcial)
                if cuota.mora_estado_texto in ('Pendiente', 'Pago parcial'):
                    mora_pendiente += cuota.mora_pendiente or 0.0
                    total_dias += cuota.mora_dias or 0

            record.mora_pendiente = mora_pendiente
            record.mora_dias_total = total_dias

    def action_open_moras_wizard(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Pagar moras',
            'res_model': 'adt.moras.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_line_ids': self._prepare_moras_lines(),
                'pagar_todo_ctx': False
            }
        }

    def _prepare_moras_lines(self):
        lines = []

        moras_pendientes = self.cuota_ids.filtered(
            lambda c: c.mora_total > 0 and c.mora_pendiente > 0
        )

        for cuota in moras_pendientes:
            lines.append((0, 0, {
                'cuota_id': cuota.id,
                'monto': cuota.mora_pendiente,
                'dias': cuota.mora_dias,
                'seleccionado': True,
            }))

        return lines





    # def generar_cuotas(self):

    #     if self.monto_financiado <= 0:
    #         raise UserError(
    #             'Se debe establecer el monto financiado para continuar.')

    #     if self.monto_cuota <= 0 and self.qty_cuotas <= 0:
    #         raise UserError(
    #             'Se debe establecer el número de cuotas o el monto de la cuota para generar el cronograma.')

    #     monto_financiado = self.monto_financiado if self.monto_financiado else 0
    #     qty_cuotas = self.qty_cuotas if self.qty_cuotas else 0
    #     monto_cuota = self.monto_cuota if self.monto_cuota else 0

    #     if self.periodicidad == 'semanal':
    #         days = 7
    #     if self.periodicidad == 'quincena':
    #         days = 15
    #     elif self.periodicidad == 'mensual':
    #         days = 30

    #     a = []
    #     fecha_inicial = self.fecha_desembolso+timedelta(days=days)

    #     if monto_cuota == 0:
    #         monto_cuota_mod = monto_financiado % qty_cuotas

    #         if monto_cuota_mod > 0:
    #             monto_cuota_temp = (
    #                 monto_financiado-monto_cuota_mod)/qty_cuotas
    #         else:
    #             monto_cuota_temp = monto_financiado/qty_cuotas

    #         self.monto_cuota = monto_cuota_temp

    #         # ? ASIGNACION DE CUOTAS
    #         for i in range(qty_cuotas):
    #             fecha_inicial = fecha_inicial+timedelta(days=days)

    #             if i == (qty_cuotas-1):
    #                 monto_cuota_temp += monto_cuota_mod

    #             a.append(self.env["adt.comercial.cuotas"].create(
    #                 {'name': 'Cuota '+str(i+1), 'monto': monto_cuota_temp, 'fecha_cronograma': fecha_inicial}).id)

    #     elif qty_cuotas == 0:
    #         qty_cuotas = math.floor(monto_financiado/monto_cuota)
    #         total_temp = qty_cuotas*monto_cuota

    #         self.qty_cuotas = qty_cuotas

    #         # ? ASIGNACION DE CUOTAS
    #         for i in range(qty_cuotas):
    #             fecha_inicial = fecha_inicial+timedelta(days=days)

    #             if i == (qty_cuotas-1):
    #                 monto_cuota += (monto_financiado-total_temp)

    #             a.append(self.env["adt.comercial.cuotas"].create(
    #                 {'name': 'Cuota '+str(i+1), 'monto': monto_cuota, 'fecha_cronograma': fecha_inicial}).id)
    #     else:
    #         total_temp = qty_cuotas*monto_cuota
    #         if total_temp > monto_financiado:
    #             raise UserError(
    #                 'El monto calculado [cuotas * monto] es mayor al saldo a pagar. Por favor corrija la cantidad de cuotas o el monto.')

    #         # ? ASIGNACION DE CUOTAS
    #         for i in range(qty_cuotas):
    #             fecha_inicial = fecha_inicial+timedelta(days=days)

    #             if i == (qty_cuotas-1):
    #                 monto_cuota += (monto_financiado-total_temp)

    #             a.append(self.env["adt.comercial.cuotas"].create(
    #                 {'name': 'Cuota '+str(i+1), 'monto': monto_cuota, 'fecha_cronograma': fecha_inicial}).id)

    #     self.cuota_ids = [(6, 0, a)]


class ADTRegistrarMora(models.TransientModel):
    _name = "adt.registrar.mora"
    _description = "ADT Registro de mora"

    company_id = fields.Many2one("res.company", string="Company", required=True, readonly=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one("res.currency",
                                  string="Company Currency", readonly=True, related="company_id.currency_id")
    fecha_cronograma = fields.Date(
        string="Fecha de cronograma", default=fields.Date.today)
    amount = fields.Monetary(currency_field='currency_id', readonly=False)
    cuenta_id = fields.Many2one('adt.comercial.cuentas', string="Id de cuenta")
    name = fields.Char(string="Nombre", required=True)


    def action_create_mora(self):
        if self.amount <= 0:
            raise UserError("El monto de mora no puede ser '0'.")
        # if self.fecha_cronograma < (datetime.now()-timedelta(hours=5)):
        #     raise UserError(
        #         "La fecha programada no puede ser anterior a la fecha actual.")
        cuota = self.env['adt.comercial.cuotas'].create({
            'type': 'mora',
            'cuenta_id': self.cuenta_id.id,
            'monto': self.amount,
            'fecha_cronograma': self.fecha_cronograma,
            'name': self.name
        })


class ADTRegistrarRefinanciamiento(models.TransientModel):
    _name = "adt.registrar.refinanciamiento"
    _description = "ADT Registro de refinanciamiento"

    company_id = fields.Many2one("res.company", string="Company",
                                 required=True, readonly=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(
        "res.currency", string="Company Currency", readonly=True, related="company_id.currency_id")
    monto_refinanciado = fields.Monetary(
        currency_field='currency_id', readonly=True)
    monto_adicional = fields.Monetary(currency_field='currency_id')
    monto_cuota = fields.Monetary(currency_field='currency_id')
    qty_cuotas = fields.Integer(string="# de cuotas")
    fecha_refinanciamiento = fields.Date(
        string="Fecha de refinanciamiento", required="1")

    cuenta_id = fields.Many2one('adt.comercial.cuentas', string="Id de cuenta")

    periodicidad = fields.Selection(
        [('semanal', 'Semanal'), ('quincena', 'Quincenal'), ('mensual', 'Mensual')], string="Periodo de pago")

    def action_create_cuotas(self):
        global days
        # pagado , anulada
        for sin_pagar in self.cuenta_id.cuota_ids.filtered(lambda x: x.state in ['pendiente', 'a_cuenta', 'retrasado']):
            if sin_pagar.state == 'a_cuenta':
                sin_pagar.monto = sum(sin_pagar.payment_ids.mapped('amount'))
                sin_pagar.saldo = 0
                sin_pagar.state = 'pagado'
            else:
                sin_pagar.unlink()
        # ?

        if self.monto_cuota <= 0 and self.qty_cuotas <= 0:
            raise UserError(
                'Se debe establecer el número de cuotas o el monto de la cuota para generar el cronograma.')

        qty_cuotas = self.qty_cuotas if self.qty_cuotas else 0
        monto_cuota = self.monto_cuota if self.monto_cuota else 0
        total_a_pagar = self.monto_refinanciado + self.monto_adicional

        if self.periodicidad == 'semanal':
            days = 7
        if self.periodicidad == 'quincena':
            days = 15
        elif self.periodicidad == 'mensual':
            days = 30

        # new_qty_cuotas = int(math.floor(self.type_cuota(self.cuenta_id.periodicidad, self.periodicidad, qty_cuotas)))

        new_qty_cuotas = trunc(self.type_cuota(self.cuenta_id.periodicidad, self.periodicidad, qty_cuotas))
        new_monto_cuota = self.type_monto(self.cuenta_id.periodicidad, self.periodicidad, monto_cuota)

        qty_cuotas = new_qty_cuotas
        # Dividir el total entre la cantidad total de las cuotas
        monto_cuota = total_a_pagar / qty_cuotas

        # Actualizar la periodicidad de la cuenta
        vehicle = self.env['adt.comercial.cuentas'].search([('id', '=', self.cuenta_id.id)])
        vehicle.write({'periodicidad': self.periodicidad, 'qty_cuotas': qty_cuotas})

        a = []
        fecha_inicial = self.fecha_refinanciamiento  # +timedelta(days=days)

        if monto_cuota == 0:
            monto_cuota_mod = total_a_pagar % qty_cuotas

            if monto_cuota_mod > 0:
                monto_cuota_temp = (total_a_pagar - monto_cuota_mod) / qty_cuotas
            else:
                monto_cuota_temp = total_a_pagar / qty_cuotas

            self.monto_cuota = monto_cuota_temp

            # ? ASIGNACION DE CUOTAS
            for i in range(qty_cuotas):
                fecha_inicial = fecha_inicial + timedelta(days=days)

                if i == (qty_cuotas - 1):
                    monto_cuota_temp += monto_cuota_mod

                new_cuota = self.env["adt.comercial.cuotas"].create(
                    {'name': 'Cuota R. - ' + str(i + 1), 'monto': monto_cuota_temp,
                     'fecha_cronograma': fecha_inicial, 'periodicidad': self.periodicidad}).id
                self.cuenta_id.cuota_ids = [(4, new_cuota)]
        elif qty_cuotas == 0:
            qty_cuotas = math.floor(total_a_pagar / monto_cuota)
            total_temp = qty_cuotas * monto_cuota

            self.qty_cuotas = qty_cuotas

            # ? ASIGNACION DE CUOTAS
            for i in range(qty_cuotas):
                fecha_inicial = fecha_inicial + timedelta(days=days)

                if i == (qty_cuotas - 1):
                    monto_cuota += (total_a_pagar - total_temp)

                new_cuota = self.env["adt.comercial.cuotas"].create(
                    {'name': 'Cuota R. - ' + str(i + 1), 'monto': monto_cuota, 'fecha_cronograma': fecha_inicial,
                     'periodicidad': self.periodicidad}).id
                self.cuenta_id.cuota_ids = [(4, new_cuota)]
        else:
            total_temp = round(qty_cuotas * monto_cuota, 2)
            last_cuota = False
            if total_temp > total_a_pagar:
                raise UserError(
                    'El monto calculado [cuotas * monto] es mayor al saldo a pagar. Por favor corrija la cantidad de cuotas o el monto.')

            # ? ASIGNACION DE CUOTAS
            for i in range(qty_cuotas):
                fecha_inicial = fecha_inicial + timedelta(days=days)

                # Restriccion de si llega al final de la cuota y si es una cuota impar
                if i == (qty_cuotas - 1):
                    # monto_cuota += (total_a_pagar - total_temp)
                    if total_a_pagar - total_temp > 0:
                        last_cuota = True

                new_cuota = self.env["adt.comercial.cuotas"].create(
                    {'name': 'Cuota R. - ' + str(i + 1), 'monto': monto_cuota, 'fecha_cronograma': fecha_inicial,
                     'periodicidad': self.periodicidad}).id

                self.cuenta_id.cuota_ids = [(4, new_cuota)]

                if last_cuota:
                    new_cuota = self.env["adt.comercial.cuotas"].create(
                        {'name': 'Cuota R. - ' + str(i + 2), 'monto': (total_a_pagar - total_temp),
                         'fecha_cronograma': fecha_inicial + timedelta(days=days),
                         'periodicidad': self.periodicidad}).id

                    self.cuenta_id.cuota_ids = [(4, new_cuota)]

    def type_cuota(self, old_periodicidad, new_periodicidad, qty_cuotas):
        new_qty_cuotas = 0.0

        if old_periodicidad == 'semanal' and new_periodicidad == 'quincena':
            new_qty_cuotas = qty_cuotas / 2.0
        if old_periodicidad == 'semanal' and new_periodicidad == 'mensual':
            new_qty_cuotas = qty_cuotas / 4.0
        if old_periodicidad == 'quincena' and new_periodicidad == 'mensual':
            new_qty_cuotas = qty_cuotas / 2.0

        if old_periodicidad == 'quincena' and new_periodicidad == 'semanal':
            new_qty_cuotas = qty_cuotas * 2
        if old_periodicidad == 'mensual' and new_periodicidad == 'semanal':
            new_qty_cuotas = qty_cuotas * 4
        if old_periodicidad == 'mensual' and new_periodicidad == 'quincena':
            new_qty_cuotas = qty_cuotas * 2

        if (old_periodicidad == 'semanal' and new_periodicidad == 'semanal') or \
                (old_periodicidad == 'quincena' and new_periodicidad == 'quincena') or \
                (old_periodicidad == 'mensual' and new_periodicidad == 'mensual'):
            new_qty_cuotas = qty_cuotas

        return new_qty_cuotas

    def type_monto(self, old_periodicidad, new_periodicidad, monto_cuota):
        new_monto_cuota = 0.0

        if old_periodicidad == 'semanal' and new_periodicidad == 'quincena':
            new_monto_cuota = monto_cuota * 2
        if old_periodicidad == 'semanal' and new_periodicidad == 'mensual':
            new_monto_cuota = monto_cuota * 4
        if old_periodicidad == 'quincena' and new_periodicidad == 'mensual':
            new_monto_cuota = monto_cuota * 2

        if old_periodicidad == 'quincena' and new_periodicidad == 'semanal':
            new_monto_cuota = monto_cuota / 2
        if old_periodicidad == 'mensual' and new_periodicidad == 'semanal':
            new_monto_cuota = monto_cuota / 4
        if old_periodicidad == 'mensual' and new_periodicidad == 'quincena':
            new_monto_cuota = monto_cuota / 2

        return new_monto_cuota


class ADTComercialCuentasFunction(models.Model):
    _inherit = 'adt.comercial.cuentas'

    def unlink(self):
        # Extract id from adt.comercial.cuentas
        data = self.env['adt.comercial.cuentas'].search([('id', '=', self.id)])

        # Then search into fleet.vehicle by id for update disponible state
        vehicle = self.env['fleet.vehicle'].search([('id', '=', data.vehiculo_id.id)])
        vehicle.write({'disponible': True})

        return super(ADTComercialCuentasFunction, self).unlink()

"""

class ADTComercialCustom(models.Model):
    _name = 'adt.comercial.custom'
    _inherit = 'res.users'
    _description = 'Comercial Custom'
    _auto = False
    _rec_name = 'cuenta_id'
    _order = "cuenta_id asc"


    reference_no = fields.Char(string='Referencia')
    cuenta_id = fields.Many2one('adt.comercial.cuentas', string='Cuenta')
    partner_id = fields.Many2one('res.partner', string='Socio')
    vehiculo_id = fields.Many2one("fleet.vehicle", string="Moto")
    fecha_cierre = fields.Integer(string="Fecha de cierre", default=1)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute('''
            CREATE or REPLACE VIEW {} as (
              SELECT 
                  acc.id,
                  acc.partner_id AS partner_id,
                  acc.reference_no AS reference_no,
                  acc.user_id AS user_id,
                  acc.id as cuenta_id,
                  acc.vehiculo_id as vehiculo_id,
                  acc.fecha_desembolso AS fecha_desembolso,
                  acc.fecha_entrega AS fecha_entrega,
                  acc.vehiculo_id AS moto,
                  acc.monto_inicial AS monto_inicial,
                  acc.state AS state,
                  acc.fecha_cierre AS fecha_cierre
                  FROM adt_comercial_cuentas AS acc
                WHERE fecha_cierre = 2
            )
        '''.format(self._table))
"""

class AdtMorasWizard(models.TransientModel):
    _name = 'adt.moras.wizard'

    pagar_todo = fields.Boolean(string="Pagar todo")
    operacion_global = fields.Char(string="N° operación global")

    line_ids = fields.One2many('adt.moras.wizard.line', 'wizard_id')
    payment_date = fields.Date(string="Fecha pago mora", default=fields.Date.context_today)

    @api.onchange('pagar_todo', 'operacion_global')
    def _onchange_pagar_todo(self):
        for wizard in self:
            if wizard.pagar_todo and wizard.operacion_global:
                for line in wizard.line_ids:
                    line.operacion = wizard.operacion_global

    @api.onchange('pagar_todo')
    def _onchange_context_flag(self):
        self = self.with_context(pagar_todo_ctx=self.pagar_todo)

    def action_pagar_moras(self):
        self.ensure_one()

        if self.pagar_todo and not self.operacion_global:
            raise UserError("Ingrese el número de operación global.")

        lineas = self.line_ids if self.pagar_todo else self.line_ids.filtered(lambda l: l.seleccionado)

        if not lineas:
            raise UserError("No hay moras seleccionadas.")

        for line in lineas:
            oper = self.operacion_global if self.pagar_todo else line.operacion

            if not oper:
                raise UserError("Todas las moras deben tener número de operación.")

            line.cuota_id.write({
                'mora_pendiente': 0,
                'mora_estado_texto': 'Pagado',
                'mora_operacion': oper,
                'mora_last_payment_date': self.payment_date,
            })

        return {'type': 'ir.actions.act_window_close'}



class AdtMorasWizardLine(models.TransientModel):
    _name = 'adt.moras.wizard.line'

    wizard_id = fields.Many2one('adt.moras.wizard')
    cuota_id = fields.Many2one('adt.comercial.cuotas')
    monto = fields.Float()
    dias = fields.Integer()
    seleccionado = fields.Boolean()
    operacion = fields.Char()

