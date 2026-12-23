# -*- coding: utf-8 -*-
"""Contactos en Flota 360: la lista de contactos y el alta / edición con el diseño del CRM.

Una persona se guarda por el punto de entrada único (res.partner.adt_guardar_cliente): las mismas
reglas que la app y el simulador. Una empresa se guarda con su RUC, sin reglas de cliente.
Los errores de validación vuelven por campo para marcarlos en el formulario."""
import re

from odoo import _, api, models
from odoo.exceptions import AccessError, ValidationError
from odoo.osv import expression

from odoo.addons.adt_clientes_extension.models.res_partner import (
    ClienteInvalido, _documento, _telefono, _texto)

CONTACTOS_LIMITE = 60
RUC_RE = re.compile(r'^(10|15|16|17|20)\d{9}$')
CAMPOS_PERSONA = ('document_number', 'nombre_completo', 'apellido_paterno', 'apellido_materno',
                  'nationality', 'mobile', 'phone', 'email', 'street', 'street2', 'l10n_pe_district',
                  'occupation', 'marital_status', 'children_count')
CAMPOS_EMPRESA = ('document_number', 'name', 'mobile', 'phone', 'email', 'street', 'street2',
                  'l10n_pe_district')
# En este formulario todo es obligatorio, salvo el teléfono fijo y el apellido materno con CE
# (esa regla y la del documento las aplica adt_guardar_cliente).
OBLIGATORIOS_PERSONA = ('nationality', 'occupation', 'marital_status', 'children_count', 'mobile', 'email',
                        'street', 'street2', 'l10n_pe_district')
OBLIGATORIOS_EMPRESA = ('mobile', 'email', 'street', 'street2', 'l10n_pe_district')
ETIQUETAS = {'nationality': 'Nacionalidad', 'occupation': 'Ocupación', 'marital_status': 'Estado civil',
             'children_count': 'Hijos', 'mobile': 'Celular', 'email': 'Correo', 'street': 'Dirección',
             'street2': 'Referencia', 'l10n_pe_district': 'Distrito'}
# Clientes a los que les falta un dato para un documento firmable (mismo criterio que
# res.partner.adt_faltantes_lista, como dominio para poder contarlos y filtrarlos).
INCOMPLETOS = [('adt_cliente', '=', True)] + expression.OR([
    [(c, '=', False)] for c in ('document_number', 'nombre_completo', 'apellido_paterno',
                                'nationality', 'mobile', 'street', 'l10n_pe_district')
] + [[('apellido_materno', '=', False), ('document_number', '=like', '_' * 8)]])
SIN_VERIFICAR = [('adt_cliente', '=', True), ('adt_doc_verificado', '=', False)]


def _ruc_valido(ruc):
    if not RUC_RE.match(ruc or ''):
        return False
    suma = sum(int(d) * p for d, p in zip(ruc, (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)))
    return (11 - suma % 11) % 10 == int(ruc[10])


class AdtFlota360Contactos(models.AbstractModel):
    _inherit = 'adt.flota360'

    def _contactos_base(self):
        """Contactos de primer nivel, sin los de los usuarios ni los de las compañías propias."""
        usuarios = self.env['res.users'].sudo().with_context(active_test=False).search([])
        propios = usuarios.mapped('partner_id') | self.env['res.company'].sudo().search([]).mapped('partner_id')
        return [('parent_id', '=', False), ('id', 'not in', propios.ids)]

    def _contactos_puede(self, operacion):
        return self.env['res.partner'].check_access_rights(operacion, raise_exception=False)

    def _contacto_fila(self, p):
        d = p.l10n_pe_district
        faltan = p.adt_faltantes_lista() if p.adt_cliente else []
        ocupacion = dict(p._fields['occupation'].selection).get(p.occupation) if p.occupation else ''
        return {
            'id': p.id,
            'nombre': p.name or '',
            'empresa': p.is_company,
            'documento': p.document_number or p.vat or '',
            'tipo_documento': 'RUC' if p.is_company else (
                {'dni': 'DNI', 'ce': 'CE'}.get(p.adt_tipo_documento(p.document_number or p.vat)) or ''),
            'celular': p.mobile or p.phone or '',
            'correo': p.email or '',
            'ocupacion': ocupacion or '',
            'distrito': ', '.join(filter(None, [d.name, d.city_id.name])) if d else (p.city or ''),
            'cliente': p.adt_cliente,
            'verificado': p.adt_doc_verificado,
            'faltantes': faltan,
        }

    @api.model
    def contactos_catalogos(self):
        P = self.env['res.partner']
        return {
            'nacionalidades': P._fields['nationality'].selection,
            'ocupaciones': P._fields['occupation'].selection,
            'estados_civiles': P._fields['marital_status'].selection,
            'hijos': P._fields['children_count'].selection,
        }

    @api.model
    def contactos_lista(self, buscar=None, tipo=None, filtro=None, limite=CONTACTOS_LIMITE):
        """La lista con sus cifras. `tipo`: persona | empresa; `filtro`: incompletos | sin_verificar."""
        P = self.env['res.partner']
        if not self._contactos_puede('read'):
            raise AccessError(_('No tienes acceso a los contactos.'))
        base = self._contactos_base()
        dominio = list(base)
        if tipo in ('persona', 'empresa'):
            dominio.append(('is_company', '=', tipo == 'empresa'))
        termino = _texto(buscar)
        if termino:
            numero = re.sub(r'[\s.-]', '', termino)
            campos = [('name', 'ilike', termino), ('email', 'ilike', termino)]
            if numero.isdigit():
                campos += [(c, 'ilike', numero) for c in ('document_number', 'vat', 'mobile', 'phone')]
            dominio += expression.OR([[c] for c in campos])
        cifras = {
            'total': P.search_count(base),
            'personas': P.search_count(base + [('is_company', '=', False)]),
            'empresas': P.search_count(base + [('is_company', '=', True)]),
            'incompletos': P.search_count(dominio + INCOMPLETOS),
            'sin_verificar': P.search_count(dominio + SIN_VERIFICAR),
        }
        if filtro == 'incompletos':
            dominio += INCOMPLETOS
        elif filtro == 'sin_verificar':
            dominio += SIN_VERIFICAR
        limite = max(1, min(int(limite or CONTACTOS_LIMITE), 2000))
        return {
            'items': [self._contacto_fila(p) for p in P.search(dominio, order='write_date desc, id desc', limit=limite)],
            'total': P.search_count(dominio),
            'cifras': cifras,
            'puede_crear': self._contactos_puede('create'),
            'puede_editar': self._contactos_puede('write'),
        }

    @api.model
    def contactos_ficha(self, partner_id):
        """Los datos de un contacto para editarlo."""
        p = self.env['res.partner'].search(self._contactos_base() + [('id', '=', int(partner_id))])
        if not p:
            raise ValidationError(_('El contacto ya no existe.'))
        d = p.l10n_pe_district.with_context(adt_distrito_completo=True)
        datos = {c: p[c] or '' for c in CAMPOS_PERSONA + ('name',) if c != 'l10n_pe_district'}
        # Contactos antiguos con el documento solo en `vat`.
        datos['document_number'] = p.document_number or p.vat or ''
        datos.update(self._contacto_fila(p), distrito_id=d.id or False, distrito_nombre=d.display_name if d else '')
        return datos

    @api.model
    def contactos_distritos(self, buscar=None):
        """Distritos por nombre o ubigeo, con su provincia y departamento."""
        termino = _texto(buscar)
        if not termino or len(termino) < 2:
            return []
        D = self.env['l10n_pe.res.city.district'].with_context(adt_distrito_completo=True)
        return [{'id': i, 'nombre': n} for i, n in D.name_search(termino, limit=12)]

    def _contactos_faltan(self, campos, vals, partner):
        """Errores por cada campo obligatorio que queda vacío (con lo que ya tiene el contacto)."""
        return [{'field': c, 'code': 'OBLIGATORIO', 'message': _('%s: este dato es obligatorio.') % ETIQUETAS[c]}
                for c in campos if not (vals[c] if c in vals else partner[c])]

    def _contactos_empresa(self, vals, partner):
        """Valida y arma los valores de una empresa. Devuelve (vals, errores)."""
        errores = []
        ruc = _documento(vals.get('document_number'))
        nombre = _texto(vals.get('name'))
        if not ruc:
            errores.append({'field': 'document_number', 'message': _('El RUC es obligatorio.')})
        elif not _ruc_valido(ruc):
            errores.append({'field': 'document_number', 'message': _(
                'El RUC «%s» no es válido: tiene 11 dígitos y empieza con 10, 15, 16, 17 o 20.') % ruc})
        else:
            duplicado = self.env['res.partner']._adt_buscar_duplicado(ruc, excluir=partner or None)
            if duplicado:
                errores.append({'field': 'document_number', 'partner_id': duplicado.id, 'message': _(
                    'Ya existe un contacto con el RUC %s: %s%s.') % (
                        ruc, duplicado.display_name, '' if duplicado.active else _(' (archivado)'))})
        if not nombre:
            errores.append({'field': 'name', 'message': _('La razón social es obligatoria.')})
        final = {
            'is_company': True, 'name': nombre, 'document_number': ruc, 'vat': ruc,
            'mobile': _telefono(vals.get('mobile')), 'phone': _telefono(vals.get('phone')),
            'email': _texto(vals.get('email')), 'street': _texto(vals.get('street')),
            'street2': _texto(vals.get('street2')),
        }
        tipo = self.env.ref('l10n_pe.it_RUC', raise_if_not_found=False)
        if tipo:
            final['l10n_latam_identification_type_id'] = tipo.id
        distrito = self.env['l10n_pe.res.city.district'].browse(vals.get('l10n_pe_district') or []).exists()
        provincia = distrito.city_id
        final.update({
            'l10n_pe_district': distrito.id, 'city_id': provincia.id, 'state_id': provincia.state_id.id,
            'zip': distrito.code or False, 'city': provincia.name or False,
        })
        if distrito:
            final['country_id'] = provincia.country_id.id or provincia.state_id.country_id.id
        return final, errores

    @api.model
    def contactos_guardar(self, valores, partner_id=None, empresa=False):
        """Crea o edita un contacto. Devuelve {'id', 'nombre'} o {'errores': [{'field', 'message'}]}."""
        P = self.env['res.partner']
        partner = P.browse()
        if partner_id:
            partner = P.search(self._contactos_base() + [('id', '=', int(partner_id))])
            if not partner:
                raise ValidationError(_('El contacto ya no existe.'))
            empresa = partner.is_company
        permitidos = CAMPOS_EMPRESA if empresa else CAMPOS_PERSONA
        vals = {k: (v if v not in ('', None) else False) for k, v in (valores or {}).items() if k in permitidos}
        if 'l10n_pe_district' in vals:
            vals['l10n_pe_district'] = int(vals['l10n_pe_district']) if vals['l10n_pe_district'] else False
        if empresa:
            final, errores = self._contactos_empresa(vals, partner)
            errores += self._contactos_faltan(OBLIGATORIOS_EMPRESA, vals, partner)
            if errores:
                return {'errores': errores}
            if partner:
                partner.write(final)
            else:
                partner = P.create(final)
            return {'id': partner.id, 'nombre': partner.display_name}
        if partner.adt_doc_verificado:
            # Verificados con RENIEC / Migraciones: el documento y los nombres no se editan.
            for campo in ('document_number', 'nombre_completo', 'apellido_paterno', 'apellido_materno'):
                vals.pop(campo, None)
        # La nacionalidad solo se pide con CE: con DNI es peruana y un documento mal escrito lo
        # informan las reglas de cliente.
        ce = P.adt_tipo_documento(vals.get('document_number') or partner.document_number) == 'ce'
        faltan = self._contactos_faltan(
            [c for c in OBLIGATORIOS_PERSONA if ce or c != 'nationality'], vals, partner)
        if faltan:
            return {'errores': faltan}
        try:
            with self.env.cr.savepoint():
                partner = P.adt_guardar_cliente(vals, partner_id=partner.id or None)
        except ClienteInvalido as e:
            return {'errores': e.errores}
        return {'id': partner.id, 'nombre': partner.display_name}
