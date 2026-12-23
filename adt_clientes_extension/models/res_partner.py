# -*- coding: utf-8 -*-
"""Cliente ADT: reglas únicas de identidad, nombre, teléfono y ubicación.

Un solo punto de entrada (`adt_guardar_cliente`) y las mismas reglas aplicadas en
`create`/`write` para cualquier canal (app de ventas, Flota 360, simulador, Contactos).

Reglas (solo para contactos con `adt_cliente`, ver `_adt_en_alcance`):
  - Documento: solo se expone `document_number`. `vat` se escribe con el mismo valor y el
    tipo se deduce: 8 dígitos -> DNI, 9 a 12 dígitos -> Carnet de Extranjería (CE).
  - Nombre: `name` se arma siempre con nombres + apellido paterno + apellido materno.
    El apellido materno es obligatorio con DNI y opcional con CE (hay extranjeros con un
    solo apellido).
  - Teléfono: se normaliza; si `phone` está vacío se copia `mobile`.
  - Ubicación: se elige solo el distrito (ubigeo INEI); provincia, departamento, país,
    código postal y ciudad se deducen de él. Nunca se interpreta texto libre.
  - Nunca se inventa un valor: lo que falta queda vacío y se reporta en `adt_faltantes`.
"""
import logging
import re
from datetime import timedelta

from lxml import etree

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

DNI_RE = re.compile(r'^\d{8}$')
CE_RE = re.compile(r'^\d{9,12}$')

# Campos que el punto de entrada acepta. Todo lo demás se ignora.
CAMPOS_CLIENTE = (
    'document_number', 'nombre_completo', 'apellido_paterno', 'apellido_materno',
    'nationality', 'mobile', 'phone', 'email', 'street', 'street2', 'l10n_pe_district',
    'occupation', 'marital_status', 'children_count',
)
CAMPOS_NOMBRE = ('nombre_completo', 'apellido_paterno', 'apellido_materno')
CAMPOS_UBICACION = ('l10n_pe_district', 'city_id', 'state_id', 'country_id', 'zip', 'city')
# Escribir alguno de estos campos dispara las reglas de derivación.
CAMPOS_DISPARADORES = set(CAMPOS_NOMBRE) | set(CAMPOS_UBICACION) | {
    'document_number', 'vat', 'l10n_latam_identification_type_id', 'nationality',
    'mobile', 'phone', 'name', 'adt_cliente',
}
CACHE_CONSULTA_DIAS = 30


class ClienteInvalido(ValidationError):
    """Error de validación con detalle por campo: [{'field', 'code', 'message'}]."""

    def __init__(self, errores):
        self.errores = errores
        super().__init__('\n'.join(e['message'] for e in errores))


def _texto(valor):
    """Texto limpio con espacios simples, o False si queda vacío."""
    if valor in (None, False):
        return False
    valor = re.sub(r'\s+', ' ', str(valor)).strip()
    return valor or False


def _documento(valor):
    valor = _texto(valor)
    return re.sub(r'[\s.-]', '', valor).upper() if valor else False


def _telefono(valor):
    """Perú: solo dígitos, sin el prefijo +51 / 0051. Otro país: "+" y el código del país
    ("+573001234567"), para poder llamarlo o escribirle desde cualquier lugar."""
    valor = _texto(valor)
    if not valor:
        return False
    internacional = valor.strip().startswith('+')
    digitos = re.sub(r'\D', '', valor)
    if digitos.startswith('00'):
        internacional, digitos = True, digitos[2:]
    if digitos.startswith('51') and len(digitos) == 11:
        return digitos[2:]
    if internacional:
        return ('+' + digitos) if digitos else False
    return digitos or False


class ResPartner(models.Model):
    _inherit = 'res.partner'

    nationality = fields.Selection([
        ('peruana', 'Peruana'),
        ('argentina', 'Argentina'),
        ('bolivia', 'Bolivia'),
        ('brasil', 'Brasil'),
        ('chile', 'Chile'),
        ('colombia', 'Colombia'),
        ('costa_rica', 'Costa Rica'),
        ('cuba', 'Cuba'),
        ('republica_dominicana', 'República Dominicana'),
        ('ecuador', 'Ecuador'),
        ('el_salvador', 'El Salvador'),
        ('guatemala', 'Guatemala'),
        ('honduras', 'Honduras'),
        ('mexico', 'México'),
        ('nicaragua', 'Nicaragua'),
        ('panama', 'Panamá'),
        ('paraguay', 'Paraguay'),
        ('puerto_rico', 'Puerto Rico'),
        ('uruguay', 'Uruguay'),
        ('venezuela', 'Venezuela'),
        ('belice', 'Belice'),
        ('haiti', 'Haití'),
        ('guyana', 'Guyana'),
        ('suriname', 'Surinam'),
        ('guayana_francesa', 'Guayana Francesa'),
        ('otro', 'Otro'),
    ], string="Nacionalidad")

    document_number = fields.Char(string="Documento de identidad", required=True)

    marital_status = fields.Selection([
        ('soltero', 'Soltero'),
        ('casado', 'Casado'),
        ('conviviente', 'Conviviente'),
        ('divorciado', 'Divorciado'),
        ('viudo', 'Viudo')
    ], string="Estado civil")

    children_count = fields.Selection([
        ('0', '0'),
        ('1', '1'),
        ('2', '2'),
        ('3', '3'),
        ('4+', '4 o más')
    ], string="Cantidad de hijos")

    occupation = fields.Selection(
        [
            # Mototaxi / Transporte
            ('mototaxista', 'Mototaxista'),
            ('mototaxista_empleado', 'Chofer de mototaxi (empleado)'),
            ('delivery', 'Repartidor / Delivery'),
            ('conductor_informal', 'Conductor de transporte informal (taxi, combi)'),

            # Comercio
            ('comerciante_ambulante', 'Comerciante ambulante'),
            ('tiendecista', 'Pequeño comerciante / Tiendecista'),
            ('microempresario', 'Microempresario'),

            # Construcción / Oficios
            ('obrero_construccion', 'Trabajador de construcción'),
            ('obrero_general', 'Obrero general'),
            ('electricista', 'Electricista'),
            ('plomero', 'Plomero'),
            ('carpintero', 'Carpintero'),
            ('mecanico', 'Mecánico'),
            ('soldador', 'Soldador'),
            ('cerrajero', 'Cerrajero'),

            # Servicios / Otros trabajos
            ('empleado_servicios', 'Empleado de servicios (hotel, retail, atención al cliente)'),
            ('jornalero', 'Trabajador por días / Jornalero'),
            ('agricultor', 'Agricultor / Campesino'),
            ('estudiante_trabajador', 'Estudiante con trabajo informal'),

            # Otros
            ('otro', 'Otro'),
        ],
        string="Ocupación",
        required=True
    )

    # --- Cliente ADT (campos nuevos, todos opcionales) ---------------------------------
    adt_cliente = fields.Boolean(
        string='Es cliente ADT', index=True, copy=False,
        help='Marca los contactos a los que se aplican las reglas de cliente (documento, '
             'nombres y apellidos, teléfono y ubicación). Compañías, usuarios y proveedores '
             'no la llevan.')
    adt_doc_verificado = fields.Boolean(
        string='Documento verificado', copy=False, readonly=True,
        help='El documento y los nombres se confirmaron con RENIEC / Migraciones (json.pe).')
    adt_doc_fuente = fields.Selection(
        [('json_pe', 'json.pe'), ('manual', 'Ingreso manual')],
        string='Fuente de los datos', copy=False, readonly=True)
    adt_doc_verificado_fecha = fields.Datetime(string='Verificado el', copy=False, readonly=True)
    adt_doc_verificado_uid = fields.Many2one(
        'res.users', string='Verificado por', copy=False, readonly=True)
    adt_doc_tipo = fields.Selection(
        [('dni', 'DNI'), ('ce', 'Carnet de Extranjería')], string='Tipo de documento (ADT)',
        compute='_compute_adt_doc_tipo')
    adt_faltantes = fields.Char(
        string='Datos faltantes', compute='_compute_adt_faltantes',
        help='Datos obligatorios para aprobar un crédito o imprimir documentos firmables.')

    _sql_constraints = [
        ('unique_document', 'unique(document_number)', 'Este documento ya está registrado.')
    ]

    @api.constrains('document_number', 'nationality')
    def _check_dni(self):
        for rec in self:
            if rec.document_number and rec.nationality == 'peruana':
                if not re.fullmatch(r'\d{8}', rec.document_number):
                    raise ValidationError("El DNI debe tener exactamente 8 dígitos.")

    # ------------------------------------------------------------------------------
    # Utilidades
    # ------------------------------------------------------------------------------
    @api.model
    def adt_tipo_documento(self, numero):
        """'dni', 'ce' o False según el formato del número."""
        numero = _documento(numero)
        if not numero:
            return False
        if DNI_RE.match(numero):
            return 'dni'
        if CE_RE.match(numero):
            return 'ce'
        return False

    def _adt_tipo_identificacion(self, tipo):
        """Registro l10n_latam.identification.type para 'dni' o 'ce'."""
        xmlid = {'dni': 'l10n_pe.it_DNI', 'ce': 'l10n_latam_base.it_fid'}.get(tipo)
        return self.env.ref(xmlid, raise_if_not_found=False) if xmlid else False

    @api.depends('document_number')
    def _compute_adt_doc_tipo(self):
        for rec in self:
            rec.adt_doc_tipo = self.adt_tipo_documento(rec.document_number)

    @api.depends('adt_cliente', 'document_number', 'nombre_completo', 'apellido_paterno',
                 'apellido_materno', 'nationality', 'mobile', 'street', 'l10n_pe_district')
    def _compute_adt_faltantes(self):
        for rec in self:
            rec.adt_faltantes = ', '.join(rec.adt_faltantes_lista()) if rec.adt_cliente else False

    def adt_faltantes_lista(self):
        """Datos que faltan para un documento legal (aprobar crédito / imprimir)."""
        self.ensure_one()
        tipo = self.adt_tipo_documento(self.document_number)
        faltan = []
        if not self.document_number:
            faltan.append(_('N° de documento'))
        elif not tipo:
            faltan.append(_('N° de documento válido (DNI de 8 dígitos o CE de 9 a 12)'))
        for campo, etiqueta in (('nombre_completo', _('Nombres')),
                                ('apellido_paterno', _('Apellido paterno')),
                                ('apellido_materno', _('Apellido materno'))):
            # Con CE el apellido materno es opcional: hay extranjeros con un solo apellido.
            if campo == 'apellido_materno' and tipo == 'ce':
                continue
            if not _texto(self[campo]):
                faltan.append(etiqueta)
        if not self.nationality:
            faltan.append(_('Nacionalidad'))
        if not self.mobile:
            faltan.append(_('Celular'))
        if not _texto(self.street):
            faltan.append(_('Dirección'))
        if not self.l10n_pe_district:
            faltan.append(_('Distrito'))
        return faltan

    def adt_validar_legal(self):
        """Bloquea si al contacto le falta algún dato para un documento firmable."""
        for rec in self:
            faltan = rec.adt_faltantes_lista()
            if faltan:
                raise UserError(_('No se puede continuar: al cliente %s le falta %s. '
                                  'Complétalo antes de aprobar o imprimir.')
                                % (rec.display_name, ', '.join(faltan)))
        return True

    def adt_datos_legales(self, validar=True):
        """Datos del firmante tal como se imprimen. Con `validar` bloquea si falta alguno."""
        self.ensure_one()
        if validar:
            self.adt_validar_legal()
        tipo = self.adt_tipo_documento(self.document_number)
        distrito = self.l10n_pe_district
        provincia = distrito.city_id
        departamento = provincia.state_id
        partes = [_texto(self.street), distrito.name, provincia.name, departamento.name]
        return {
            'doc_tipo': 'CE' if tipo == 'ce' else 'DNI',
            'doc_tipo_puntos': 'C.E.' if tipo == 'ce' else 'D.N.I.',
            'doc_tipo_nombre': 'Carnet de Extranjería' if tipo == 'ce'
                               else 'Documento Nacional de Identidad',
            'doc_numero': self.document_number,
            'nombres': _texto(self.nombre_completo),
            'apellido_paterno': _texto(self.apellido_paterno),
            'apellido_materno': _texto(self.apellido_materno),
            'nombre_completo': ' '.join(filter(None, [_texto(self.nombre_completo),
                                                      _texto(self.apellido_paterno),
                                                      _texto(self.apellido_materno)])),
            'direccion': _texto(self.street),
            'referencia': _texto(self.street2) or '',
            'distrito': distrito.name,
            'provincia': provincia.name,
            'departamento': departamento.name,
            'ubigeo': distrito.code,
            'direccion_completa': ', '.join(p for p in partes if p),
            'celular': self.mobile,
            'doc_verificado': self.adt_doc_verificado,
        }

    def adt_cliente_datos(self):
        """Representación única del cliente para las APIs (lectura)."""
        self.ensure_one()
        d = self.l10n_pe_district
        return {
            'id': self.id,
            'document_number': self.document_number or '',
            'tipo_documento': self.adt_tipo_documento(self.document_number) or '',
            'nombres': self.nombre_completo or '',
            'apellido_paterno': self.apellido_paterno or '',
            'apellido_materno': self.apellido_materno or '',
            'nombre_completo': self.name or '',
            'nationality': self.nationality or '',
            'occupation': self.occupation or '',
            'marital_status': self.marital_status or '',
            'children_count': self.children_count or '',
            'mobile': self.mobile or '',
            'phone': self.phone or '',
            'email': self.email or '',
            'street': self.street or '',
            'street2': self.street2 or '',
            'ubigeo': d.code or '',
            'distrito': d.name or '',
            'provincia_codigo': d.city_id.l10n_pe_code or '',
            'provincia': d.city_id.name or '',
            'departamento_codigo': d.city_id.state_id.code or '',
            'departamento': d.city_id.state_id.name or '',
            'doc_verificado': bool(self.adt_doc_verificado),
            'faltantes': self.adt_faltantes_lista() if self.adt_cliente else [],
        }

    # ------------------------------------------------------------------------------
    # Formulario de Contactos: el distrito siempre visible y obligatorio para clientes
    # ------------------------------------------------------------------------------
    @api.model
    def _fields_view_get_address(self, arch):
        """El bloque de dirección depende del país de la compañía del usuario: con algunas
        configuraciones no muestra el distrito, o lo filtra por una provincia que nadie
        eligió. Para que un cliente creado desde Contactos tenga lo que exigen los
        documentos firmables, el distrito queda siempre en el bloque, se busca sin elegir
        antes la provincia y, junto con la dirección, es obligatorio para un cliente ADT."""
        arch = super()._fields_view_get_address(arch)
        if self._context.get('no_address_format'):
            return arch
        doc = etree.fromstring(arch)
        bloques = doc.xpath("//div[hasclass('o_address_format')]")
        if not bloques:
            return arch
        solo_lectura = "('type', '=', 'contact'), ('parent_id', '!=', False)"
        obligatorio = "('adt_cliente', '=', True), ('parent_id', '=', False)"
        for bloque in bloques:
            for campo in ('adt_cliente', 'parent_id', 'type'):
                if not bloque.xpath(".//field[@name='%s']" % campo):
                    bloque.insert(0, etree.Element('field', name=campo, invisible='1'))
            distrito = bloque.xpath(".//field[@name='l10n_pe_district']")
            if distrito:
                distrito = distrito[0]
            else:
                distrito = etree.Element('field', name='l10n_pe_district')
                ancla = bloque.xpath(".//field[@name='street']")
                if ancla:
                    ancla[-1].addnext(distrito)
                else:
                    bloque.append(distrito)
            distrito.attrib.pop('domain', None)
            distrito.attrib.pop('readonly', None)
            distrito.set('placeholder', 'Distrito (escribe el nombre o el ubigeo)')
            distrito.set('class', 'o_address_street')
            distrito.set('options', "{'no_open': True, 'no_create': True}")
            distrito.set('context', "{'adt_distrito_completo': True}")
            distrito.set('attrs', "{'required': [%s], 'readonly': [%s]}" % (obligatorio, solo_lectura))
            for calle in bloque.xpath(".//field[@name='street']"):
                calle.set('attrs', "{'required': [%s], 'readonly': [%s]}" % (obligatorio, solo_lectura))
        return etree.tostring(doc, encoding='unicode')

    @api.onchange('l10n_pe_district')
    def _adt_onchange_distrito(self):
        """Al elegir el distrito se completan provincia, departamento, país y código postal,
        igual que al guardar (ver `_adt_derivar`)."""
        distrito = self.l10n_pe_district
        if distrito:
            provincia = distrito.city_id
            self.city_id = provincia
            self.state_id = provincia.state_id
            self.country_id = provincia.country_id or provincia.state_id.country_id
            self.zip = distrito.code
            self.city = provincia.name

    @api.onchange('city_id')
    def _onchange_city_id(self):
        # base_address_city pone el código postal de la provincia (vacío) al cambiarla: el de
        # un cliente es el ubigeo de su distrito.
        anterior = getattr(super(), '_onchange_city_id', None)
        if anterior:
            anterior()
        distrito = self.l10n_pe_district
        if distrito and distrito.city_id == self.city_id:
            self.zip = distrito.code

    # ------------------------------------------------------------------------------
    # Reglas de derivación (aplicadas en create/write)
    # ------------------------------------------------------------------------------
    @api.model
    def _adt_en_alcance_vals(self, vals):
        """Un contacto nuevo es cliente ADT si se marca o si es persona con documento."""
        if vals.get('adt_cliente'):
            return True
        if vals.get('parent_id') or vals.get('is_company') or vals.get('company_type') == 'company':
            return False
        # Persona con documento, o canal antiguo que solo envía `vat` con un DNI (nunca un RUC).
        return bool(_texto(vals.get('document_number'))) or bool(DNI_RE.match(_documento(vals.get('vat')) or ''))

    def _adt_en_alcance(self, vals):
        self.ensure_one()
        if self.env.context.get('adt_sin_reglas'):
            return False
        if self.adt_cliente or vals.get('adt_cliente'):
            return True
        if self.parent_id or self.is_company:
            return False
        if 'document_number' in vals and _texto(vals.get('document_number')):
            return True
        return 'vat' in vals and not self.document_number and bool(DNI_RE.match(_documento(vals.get('vat')) or ''))

    def _adt_derivar(self, vals):
        """Completa `vals` con todo lo que se deduce de forma exacta.

        `self` es el registro que se escribe (vacío al crear). Nunca rellena con valores
        por defecto: un dato que no llega y no se puede deducir queda como está.
        Punto de extensión: otros módulos agregan sus propios datos derivados.
        """
        rec = self[:1]

        def actual(campo):
            if campo in vals:
                return vals[campo]
            return rec[campo] if rec else False

        # Limpieza de textos.
        for campo in CAMPOS_NOMBRE + ('street', 'street2', 'email'):
            if campo in vals:
                vals[campo] = _texto(vals[campo])

        # Documento: `vat` escrito a mano (canales antiguos) se trata como el documento.
        if 'vat' in vals and 'document_number' not in vals and not (rec and rec.document_number):
            vals['document_number'] = vals['vat']
        if 'document_number' in vals:
            numero = _documento(vals['document_number'])
            vals['document_number'] = numero
            if numero:
                tipo = self.adt_tipo_documento(numero)
                if not tipo:
                    raise ClienteInvalido([{
                        'field': 'document_number', 'code': 'DOCUMENTO_FORMATO',
                        'message': _('El documento «%s» no es válido: el DNI tiene 8 dígitos y '
                                     'el Carnet de Extranjería de 9 a 12.') % numero}])
                vals['vat'] = numero
                tipo_id = self._adt_tipo_identificacion(tipo)
                if tipo_id:
                    vals['l10n_latam_identification_type_id'] = tipo_id.id
                if tipo == 'dni':
                    vals['nationality'] = 'peruana'
                elif actual('nationality') == 'peruana':
                    raise ClienteInvalido([{
                        'field': 'nationality', 'code': 'NACIONALIDAD_CE',
                        'message': _('Un Carnet de Extranjería no corresponde a nacionalidad '
                                     'peruana. Elige la nacionalidad del cliente.')}])
            else:
                vals['vat'] = False
        elif 'vat' in vals and rec and rec.document_number:
            # El documento manda: `vat` no se edita por separado.
            vals['vat'] = rec.document_number

        # Nombre: siempre desde las partes, si hay alguna.
        partes = [_texto(actual(c)) for c in CAMPOS_NOMBRE]
        if any(partes) and (set(CAMPOS_NOMBRE) & set(vals) or 'name' in vals or not rec):
            vals['name'] = ' '.join(p for p in partes if p)

        # Teléfonos.
        for campo in ('mobile', 'phone'):
            if campo in vals:
                vals[campo] = _telefono(vals[campo])
        if ('mobile' in vals or 'phone' in vals) and actual('mobile') and not actual('phone'):
            vals['phone'] = actual('mobile')

        # Ubicación: todo sale del distrito.
        if set(CAMPOS_UBICACION) & set(vals):
            distrito_id = actual('l10n_pe_district')
            distrito_id = distrito_id.id if hasattr(distrito_id, 'id') else distrito_id
            distrito = self.env['l10n_pe.res.city.district'].browse(distrito_id).exists() \
                if distrito_id else False
            if distrito:
                provincia = distrito.city_id
                vals.update({
                    'l10n_pe_district': distrito.id,
                    'city_id': provincia.id,
                    'state_id': provincia.state_id.id,
                    'country_id': provincia.country_id.id or provincia.state_id.country_id.id,
                    'zip': distrito.code,
                    'city': provincia.name,
                })
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get('adt_sin_reglas'):
            for vals in vals_list:
                if self._adt_en_alcance_vals(vals):
                    vals['adt_cliente'] = True
                    self.browse()._adt_derivar(vals)
        return super().create(vals_list)

    def write(self, vals):
        if self.env.context.get('adt_sin_reglas') or not (CAMPOS_DISPARADORES & set(vals)):
            return super().write(vals)
        en_alcance = self.filtered(lambda r: r._adt_en_alcance(vals))
        resto = self - en_alcance
        if resto:
            super(ResPartner, resto).write(vals)
        for rec in en_alcance:
            propios = dict(vals, adt_cliente=True)
            rec._adt_derivar(propios)
            super(ResPartner, rec).write(propios)
        return True

    # ------------------------------------------------------------------------------
    # Punto de entrada único
    # ------------------------------------------------------------------------------
    @api.model
    def _adt_resolver_distrito(self, valor):
        """Acepta el id del distrito o su ubigeo INEI de 6 dígitos. Nunca un nombre."""
        if not valor:
            return False
        District = self.env['l10n_pe.res.city.district'].sudo()
        texto = str(valor).strip()
        if isinstance(valor, int):
            distrito = District.browse(valor).exists()
        elif re.fullmatch(r'\d{6}', texto):
            distrito = District.search([('code', '=', texto)], limit=1)
        elif texto.isdigit():
            distrito = District.browse(int(texto)).exists()
        else:
            distrito = District.browse()
        if not distrito:
            raise ClienteInvalido([{'field': 'l10n_pe_district', 'code': 'DISTRITO_INVALIDO',
                                    'message': _('El distrito elegido no existe.')}])
        return distrito.id

    @api.model
    def _adt_validar_registro(self, final):
        """Datos mínimos para registrar a un cliente."""
        errores = []
        obligatorios = (
            ('document_number', _('El N° de documento es obligatorio.')),
            ('nombre_completo', _('Los nombres son obligatorios.')),
            ('apellido_paterno', _('El apellido paterno es obligatorio.')),
            ('apellido_materno', _('El apellido materno es obligatorio.')),
            ('mobile', _('El celular es obligatorio.')),
        )
        es_ce = self.adt_tipo_documento(final.get('document_number')) == 'ce'
        for campo, mensaje in obligatorios:
            # Con CE el apellido materno es opcional: hay extranjeros con un solo apellido.
            if campo == 'apellido_materno' and es_ce:
                continue
            if not final.get(campo):
                errores.append({'field': campo, 'code': 'OBLIGATORIO', 'message': mensaje})
        movil = final.get('mobile')
        if movil and not (re.fullmatch(r'9\d{8}', movil) or re.fullmatch(r'\+\d{7,15}', movil)):
            errores.append({'field': 'mobile', 'code': 'CELULAR_FORMATO',
                            'message': _('El celular debe tener 9 dígitos y empezar con 9, '
                                         'o llevar el código de su país (+57…).')})
        if es_ce and not final.get('nationality'):
            errores.append({'field': 'nationality', 'code': 'OBLIGATORIO',
                            'message': _('La nacionalidad es obligatoria para un Carnet de Extranjería.')})
        if final.get('nationality'):
            validas = dict(self._fields['nationality'].selection)
            if final['nationality'] not in validas:
                errores.append({'field': 'nationality', 'code': 'VALOR_INVALIDO',
                                'message': _('Nacionalidad no válida.')})
        for campo in ('occupation', 'marital_status', 'children_count'):
            if final.get(campo) and final[campo] not in dict(self._fields[campo].selection):
                errores.append({'field': campo, 'code': 'VALOR_INVALIDO',
                                'message': _('Valor no válido para %s.') % self._fields[campo].string})
        if errores:
            raise ClienteInvalido(errores)

    @api.model
    def _adt_buscar_duplicado(self, numero, excluir=None):
        Partner = self.with_context(active_test=False)
        dominio = ['|', ('document_number', '=', numero), ('vat', '=', numero)]
        if excluir:
            dominio = [('id', '!=', excluir.id)] + dominio
        return Partner.search(dominio, limit=1)

    @api.model
    def adt_guardar_cliente(self, datos, partner_id=None, usuario=None):
        """Crea o actualiza un cliente con las reglas únicas. Devuelve el res.partner.

        `datos`: solo se aceptan los campos de CAMPOS_CLIENTE (más el alias `ubigeo`).
        `usuario`: res.users que registra (auditoría de la verificación).
        Lanza ClienteInvalido con el detalle por campo.
        """
        datos = dict(datos or {})
        if 'ubigeo' in datos and 'l10n_pe_district' not in datos:
            datos['l10n_pe_district'] = datos.pop('ubigeo')
        vals = {k: datos[k] for k in CAMPOS_CLIENTE if k in datos}
        if 'l10n_pe_district' in vals:
            vals['l10n_pe_district'] = self._adt_resolver_distrito(vals['l10n_pe_district'])

        partner = self.browse(int(partner_id)).exists() if partner_id else self.browse()
        if partner_id and not partner:
            raise ClienteInvalido([{'field': 'partner_id', 'code': 'NO_EXISTE',
                                    'message': _('El cliente ya no existe.')}])

        # Normalizar como lo hará create/write, para validar sobre los valores finales.
        previo = dict(vals)
        partner._adt_derivar(previo) if partner else self.browse()._adt_derivar(previo)
        final = {c: (previo[c] if c in previo else (partner[c] if partner else False))
                 for c in CAMPOS_CLIENTE + ('vat',)}
        if hasattr(final.get('l10n_pe_district'), 'id'):
            final['l10n_pe_district'] = final['l10n_pe_district'].id
        numero = final.get('document_number')

        if partner and partner.adt_doc_verificado:
            if 'document_number' in vals and numero != partner.document_number:
                raise ClienteInvalido([{'field': 'document_number', 'code': 'DOCUMENTO_VERIFICADO',
                                        'message': _('El documento ya fue verificado y no se puede cambiar.')}])
            for c in CAMPOS_NOMBRE:
                if c in vals and _texto(vals[c]) != _texto(partner[c]):
                    raise ClienteInvalido([{'field': c, 'code': 'NOMBRE_VERIFICADO',
                                            'message': _('Los nombres verificados con RENIEC / Migraciones '
                                                         'no se pueden editar.')}])

        # Datos verificados con json.pe (consulta reciente del mismo documento).
        consulta = self.env['adt.documento.consulta'].sudo().adt_ultima_valida(numero) if numero else False
        if consulta and not (partner and partner.adt_doc_verificado):
            for c, v in (('nombre_completo', consulta.nombres),
                         ('apellido_paterno', consulta.apellido_paterno),
                         ('apellido_materno', consulta.apellido_materno)):
                if v:
                    vals[c] = final[c] = v

        self._adt_validar_registro(final)

        if numero:
            duplicado = self._adt_buscar_duplicado(numero, excluir=partner)
            if duplicado:
                archivado = '' if duplicado.active else _(' (archivado)')
                raise ClienteInvalido([{
                    'field': 'document_number', 'code': 'DOCUMENTO_DUPLICADO',
                    'message': _('Ya existe un cliente con el documento %s: %s%s.')
                               % (numero, duplicado.display_name, archivado),
                    'partner_id': duplicado.id}])

        # Reutilizar al invitado de "Únete a la flota" con el mismo correo y sin documento.
        if not partner and final.get('email'):
            partner = self.search([('email', '=ilike', final['email']), ('adt_cliente', '=', False),
                                   ('document_number', '=', False), ('is_company', '=', False),
                                   ('parent_id', '=', False)], limit=1)

        vals['adt_cliente'] = True
        if consulta and not (partner and partner.adt_doc_verificado):
            vals.update({
                'adt_doc_verificado': True,
                'adt_doc_fuente': 'json_pe',
                'adt_doc_verificado_fecha': fields.Datetime.now(),
                'adt_doc_verificado_uid': (usuario or self.env.user).id,
            })
        elif not partner or not partner.adt_doc_fuente:
            vals['adt_doc_fuente'] = 'manual'

        if partner:
            partner.write(vals)
        else:
            # Sin distrito no se asume país ni ciudad: quedan vacíos y aparecen en faltantes.
            partner = self.create(vals)
        return partner

    # ------------------------------------------------------------------------------
    # Consulta de documento (json.pe)
    # ------------------------------------------------------------------------------
    @api.model
    def adt_consultar_documento(self, numero, usuario=None):
        """Consulta el DNI o CE. Devuelve un dict con `estado`:
        'existente' | 'encontrado' | 'no_encontrado' | 'invalido' | 'error'.

        Orden (para no pagar consultas innecesarias a json.pe):
          1. Formato del número.
          2. Odoo: si el documento ya es de un cliente (de cualquier vendedor, incluso
             archivado), se devuelve ese cliente y NO se consulta json.pe: no se puede
             registrar de nuevo, el vendedor debe elegirlo.
          3. Caché de consultas encontradas (CACHE_CONSULTA_DIAS).
          4. json.pe.
        """
        numero = _documento(numero)
        tipo = self.adt_tipo_documento(numero)
        if not tipo:
            return {'estado': 'invalido', 'documento': numero or '', 'tipo': '',
                    'mensaje': _('El DNI tiene 8 dígitos y el Carnet de Extranjería de 9 a 12.')}
        existente = self._adt_buscar_duplicado(numero)
        if existente:
            return self._adt_resultado_existente(existente, numero, tipo)
        Consulta = self.env['adt.documento.consulta'].sudo()
        consulta = Consulta.adt_ultima_valida(numero) or Consulta.adt_consultar(numero, tipo, usuario)
        res = consulta.adt_resultado()
        res['cliente_existente'] = None
        return res

    @api.model
    def _adt_resultado_existente(self, partner, numero, tipo):
        """Respuesta de consultar-documento cuando el cliente ya está en Odoo (sin json.pe)."""
        datos = partner.adt_cliente_datos()
        archivado = '' if partner.active else _(' (archivado)')
        return {
            'estado': 'existente',
            'documento': numero,
            'tipo': tipo,
            'consulta_id': None,
            'nombres': datos['nombres'],
            'apellido_paterno': datos['apellido_paterno'],
            'apellido_materno': datos['apellido_materno'],
            'direccion': datos['street'],
            'ubigeo': datos['ubigeo'],
            'distrito': datos['distrito'],
            'provincia_codigo': datos['provincia_codigo'],
            'provincia': datos['provincia'],
            'departamento_codigo': datos['departamento_codigo'],
            'departamento': datos['departamento'],
            'mensaje': _('Ya existe el cliente %s%s con este documento. Elígelo en lugar de '
                         'registrarlo de nuevo.') % (partner.display_name, archivado),
            'cliente_existente': datos,
        }


class AdtDocumentoConsulta(models.Model):
    """Registro de cada consulta a json.pe: auditoría, costo y caché."""
    _name = 'adt.documento.consulta'
    _description = 'Consulta de documento de identidad (json.pe)'
    _order = 'create_date desc, id desc'
    _rec_name = 'numero'

    numero = fields.Char(required=True, index=True, readonly=True)
    tipo = fields.Selection([('dni', 'DNI'), ('ce', 'Carnet de Extranjería')], readonly=True)
    estado = fields.Selection([('encontrado', 'Encontrado'), ('no_encontrado', 'No encontrado'),
                               ('error', 'Error del servicio')], required=True, index=True, readonly=True)
    nombres = fields.Char(readonly=True)
    apellido_paterno = fields.Char(readonly=True)
    apellido_materno = fields.Char(readonly=True)
    direccion = fields.Char(readonly=True)
    ubigeo = fields.Char(readonly=True, help='Ubigeo INEI (SUNAT) devuelto por el servicio.')
    distrito_id = fields.Many2one('l10n_pe.res.city.district', string='Distrito', readonly=True)
    mensaje = fields.Char(readonly=True)
    usuario_id = fields.Many2one('res.users', string='Consultado por', readonly=True)

    @api.model
    def adt_ultima_valida(self, numero):
        """Última consulta encontrada del documento, si tiene menos de 30 días."""
        desde = fields.Datetime.now() - timedelta(days=CACHE_CONSULTA_DIAS)
        return self.search([('numero', '=', numero), ('estado', '=', 'encontrado'),
                            ('create_date', '>=', desde)], limit=1)

    @api.model
    def adt_consultar(self, numero, tipo, usuario=None):
        from ..services import json_pe
        r = json_pe.consultar(self.env, tipo, numero)
        distrito = False
        if r.get('ubigeo'):
            distrito = self.env['l10n_pe.res.city.district'].search([('code', '=', r['ubigeo'])], limit=1)
            # Solo se acepta si el nombre coincide: evita cruzar un ubigeo RENIEC con uno INEI.
            if distrito and r.get('distrito') and json_pe.normalizar(r['distrito']) != json_pe.normalizar(distrito.name):
                _logger.info('json.pe: ubigeo %s (%s) no coincide con %s; no se prellena.',
                             r['ubigeo'], r.get('distrito'), distrito.name)
                distrito = False
        return self.create({
            'numero': numero, 'tipo': tipo, 'estado': r['estado'],
            'nombres': r.get('nombres') or False,
            'apellido_paterno': r.get('apellido_paterno') or False,
            'apellido_materno': r.get('apellido_materno') or False,
            'direccion': r.get('direccion') or False,
            'ubigeo': r.get('ubigeo') or False,
            'distrito_id': distrito.id if distrito else False,
            'mensaje': (r.get('mensaje') or '')[:250] or False,
            'usuario_id': (usuario or self.env.user).id,
        })

    def adt_resultado(self):
        self.ensure_one()
        d = self.distrito_id
        mensajes = {
            'encontrado': _('Documento encontrado.'),
            'no_encontrado': _('No se encontró el documento en RENIEC / Migraciones. Revisa el número.'),
            'error': _('No se pudo consultar el documento en este momento. Puedes ingresar los '
                       'datos a mano; quedarán como "no verificados".'),
        }
        return {
            'estado': self.estado,
            'documento': self.numero,
            'tipo': self.tipo,
            'consulta_id': self.id,
            'nombres': self.nombres or '',
            'apellido_paterno': self.apellido_paterno or '',
            'apellido_materno': self.apellido_materno or '',
            'direccion': self.direccion or '',
            'ubigeo': d.code or '',
            'distrito': d.name or '',
            'provincia_codigo': d.city_id.l10n_pe_code or '',
            'provincia': d.city_id.name or '',
            'departamento_codigo': d.city_id.state_id.code or '',
            'departamento': d.city_id.state_id.name or '',
            'mensaje': mensajes[self.estado],
        }


class AdtUbigeo(models.AbstractModel):
    """Catálogo de ubicaciones de Perú para los selectores en cascada (por código)."""
    _name = 'adt.ubigeo'
    _description = 'Ubigeo de Perú'

    @api.model
    def departamentos(self):
        peru = self.env.ref('base.pe')
        estados = self.env['res.country.state'].sudo().search([('country_id', '=', peru.id)], order='name')
        return [{'codigo': s.code, 'nombre': s.name} for s in estados]

    @api.model
    def provincias(self, departamento):
        peru = self.env.ref('base.pe')
        ciudades = self.env['res.city'].sudo().search(
            [('country_id', '=', peru.id), ('state_id.code', '=', str(departamento or ''))], order='name')
        return [{'codigo': c.l10n_pe_code, 'nombre': c.name} for c in ciudades]

    @api.model
    def distritos(self, provincia):
        distritos = self.env['l10n_pe.res.city.district'].sudo().search(
            [('city_id.l10n_pe_code', '=', str(provincia or ''))], order='name')
        return [{'codigo': d.code, 'nombre': d.name} for d in distritos]


class L10nPeResCityDistrict(models.Model):
    """En el selector del formulario de Contactos el distrito se muestra con su provincia y
    departamento (hay distritos con el mismo nombre en varias provincias) y se puede
    buscar por ubigeo. Fuera de ese selector el nombre no cambia: los reportes lo imprimen."""
    _inherit = 'l10n_pe.res.city.district'

    def name_get(self):
        if not self._context.get('adt_distrito_completo'):
            return super().name_get()
        return [(d.id, ' - '.join(filter(None, [d.name, d.city_id.name, d.city_id.state_id.name])))
                for d in self]

    @api.model
    def _name_search(self, name, args=None, operator='ilike', limit=100, name_get_uid=None):
        texto = (name or '').strip()
        if self._context.get('adt_distrito_completo') and re.fullmatch(r'\d{6}', texto):
            return self._search([('code', '=', texto)] + list(args or []), limit=limit,
                                access_rights_uid=name_get_uid)
        return super()._name_search(name, args=args, operator=operator, limit=limit,
                                    name_get_uid=name_get_uid)
