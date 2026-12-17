# -*- coding: utf-8 -*-
"""Saneamiento de clientes existentes.

1. "Simular" no escribe nada: genera un CSV con una fila por contacto y la acción que
   correspondería.
2. "Aplicar" corrige solo lo que se deduce con certeza (copiar el documento a `vat`, fijar
   el tipo DNI/CE, armar el nombre desde las partes, normalizar teléfonos) y marca el
   contacto como cliente ADT.
3. "Consultar nombres" completa nombres y apellidos con json.pe (tiene costo: pide
   confirmación con la cantidad de consultas).

Lo que no se puede resolver con certeza (documentos distintos en `vat` y `document_number`,
duplicados, formato inválido, sin distrito) queda en el reporte para corrección manual. Nunca
se rellena con valores por defecto. Aun en esos contactos se fija el tipo DNI/CE (y `vat`, si
está vacío) cuando el formato del número no deja dudas: Odoo les pone el tipo genérico "VAT".

Un RUC nunca se convierte en CE, aunque tenga 11 dígitos.
"""
import base64
import csv
import io
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.res_partner import _documento, _texto

_logger = logging.getLogger(__name__)

RUC_RE = re.compile(r'^(10|15|16|17|20)\d{9}$')
# Acciones que se escriben tal cual, sin las reglas de cliente (no marcan `adt_cliente`).
CAMPOS_SOLO_TIPO = {'vat', 'l10n_latam_identification_type_id'}

CATEGORIAS = [
    ('ok', 'Completo'),
    ('derivable', 'Se corrige automáticamente'),
    ('sin_nombres', 'Sin nombres/apellidos separados (consultar json.pe)'),
    ('conflicto', 'Documento distinto en vat y document_number'),
    ('duplicado', 'Documento repetido en otro contacto'),
    ('formato', 'Documento con formato inválido'),
    ('ruc', 'Persona con RUC en lugar de DNI/CE (corrección manual)'),
    ('no_persona', 'Compañía o contacto hijo con DNI/CE (corrección manual)'),
    ('incompleto', 'Faltan datos (corrección manual)'),
]


class AdtSaneamientoClientes(models.TransientModel):
    _name = 'adt.saneamiento.clientes'
    _description = 'Saneamiento de datos de clientes'

    resumen = fields.Text(readonly=True)
    archivo = fields.Binary(string='Reporte CSV', readonly=True, attachment=False)
    archivo_nombre = fields.Char(readonly=True)
    limite_consultas = fields.Integer(
        string='Máximo de consultas a json.pe', default=50,
        help='Cada consulta tiene costo. Se consultan solo documentos válidos sin nombres '
             'separados y sin una consulta reciente.')
    pendientes_json = fields.Integer(string='Consultas pendientes', readonly=True)

    # ------------------------------------------------------------------------------
    def _candidatos(self):
        Partner = self.env['res.partner'].with_context(active_test=False)
        return Partner.search(['&', ('parent_id', '=', False), ('is_company', '=', False),
                               '|', '|', ('adt_cliente', '=', True),
                               ('document_number', '!=', False), ('vat', '!=', False)], order='id')

    def _no_personas(self):
        """Compañías y contactos hijos con un DNI/CE en `document_number`: no son clientes, así
        que no se corrigen, pero se reportan para que no pasen desapercibidos."""
        Partner = self.env['res.partner'].with_context(active_test=False)
        return Partner.search(['|', ('parent_id', '!=', False), ('is_company', '=', True),
                               ('document_number', '!=', False)], order='id').filtered(
            lambda p: Partner.adt_tipo_documento(p.document_number)
            and not RUC_RE.match(_documento(p.document_number)))

    def _acciones_tipo(self, p, tipo, numero=None):
        """Solo el tipo DNI/CE y, si está vacío, `vat`. Para contactos con otro problema que
        impide aplicarles las reglas completas."""
        acciones, detalle = {}, []
        tipo_id = self.env['res.partner']._adt_tipo_identificacion(tipo)
        if tipo_id and p.l10n_latam_identification_type_id != tipo_id:
            acciones['l10n_latam_identification_type_id'] = tipo_id.id
            detalle.append(_('tipo %s') % tipo.upper())
        if numero and not p.vat:
            acciones['vat'] = numero
            detalle.append(_('documento a vat'))
        return acciones, detalle

    def _analizar(self, p, por_documento):
        """(categoría, acciones de escritura, detalle) para un contacto."""
        Partner = self.env['res.partner']
        doc = _documento(p.document_number)
        vat = _documento(p.vat)
        acciones = {}
        detalle = []
        ruc = self.env.ref('l10n_pe.it_RUC', raise_if_not_found=False)
        if any(n and RUC_RE.match(n) for n in (doc, vat)) or (
                vat and not doc and ruc and p.l10n_latam_identification_type_id == ruc):
            return 'ruc', {}, _('document_number=%s, vat=%s') % (doc or '', vat or '')
        if doc and vat and doc != vat:
            # No se sabe cuál es el correcto, pero si ambos son del mismo tipo, el tipo sí.
            tipos = {Partner.adt_tipo_documento(doc), Partner.adt_tipo_documento(vat)}
            if len(tipos) == 1 and all(tipos):
                acciones, detalle = self._acciones_tipo(p, tipos.pop())
            return 'conflicto', acciones, '; '.join(
                [_('document_number=%s, vat=%s') % (doc, vat)] + detalle)
        numero = doc or vat
        if not numero:
            return 'incompleto', {}, _('Sin documento')
        tipo = Partner.adt_tipo_documento(numero)
        if not tipo:
            return 'formato', {}, _('Documento «%s» no es DNI (8) ni CE (9-12)') % numero
        if len(por_documento.get(numero, [])) > 1:
            otros = [str(i) for i in por_documento[numero] if i != p.id]
            acciones, detalle = self._acciones_tipo(p, tipo, numero)
            return 'duplicado', acciones, '; '.join(
                [_('También en contacto(s) id %s') % ', '.join(otros)] + detalle)
        if tipo == 'ce' and p.nationality == 'peruana':
            acciones, detalle = self._acciones_tipo(p, tipo, numero)
            return 'incompleto', acciones, '; '.join(
                [_('CE con nacionalidad peruana: revisar a mano')] + detalle)

        tipo_id = Partner._adt_tipo_identificacion(tipo)
        if doc != p.document_number or vat != p.vat or not vat or not doc:
            acciones['document_number'] = numero
            detalle.append(_('documento a vat/document_number'))
        if tipo_id and p.l10n_latam_identification_type_id != tipo_id:
            acciones['document_number'] = numero
            detalle.append(_('tipo %s') % tipo.upper())
        if tipo == 'dni' and p.nationality != 'peruana':
            acciones['document_number'] = numero
            detalle.append(_('nacionalidad peruana'))
        partes = [_texto(p[c]) for c in ('nombre_completo', 'apellido_paterno', 'apellido_materno')]
        if all(partes):
            nombre = ' '.join(partes)
            if p.name != nombre:
                acciones.update({c: p[c] for c in ('nombre_completo', 'apellido_paterno', 'apellido_materno')})
                detalle.append(_('nombre desde las partes'))
        if p.mobile and not p.phone:
            acciones['mobile'] = p.mobile
            detalle.append(_('copiar celular a teléfono'))
        if not p.adt_cliente:
            acciones['adt_cliente'] = True
            detalle.append(_('marcar como cliente ADT'))

        faltan = p.adt_faltantes_lista()
        if not all(partes):
            categoria = 'sin_nombres'
        elif acciones:
            categoria = 'derivable'
        elif faltan:
            categoria = 'incompleto'
        else:
            categoria = 'ok'
        if faltan:
            detalle.append(_('falta: %s') % ', '.join(faltan))
        return categoria, acciones, '; '.join(detalle)

    def _recorrer(self):
        candidatos = self._candidatos()
        por_documento = {}
        for p in candidatos:
            for numero in {_documento(p.document_number), _documento(p.vat)} - {False}:
                por_documento.setdefault(numero, []).append(p.id)
        for p in candidatos:
            yield (p,) + self._analizar(p, por_documento)
        for p in self._no_personas():
            yield p, 'no_persona', {}, _('Contacto hijo') if p.parent_id else _('Marcado como compañía')

    def _reporte(self, filas, titulo):
        etiquetas = dict(CATEGORIAS)
        salida = io.StringIO()
        w = csv.writer(salida)
        w.writerow(['id', 'nombre', 'document_number', 'vat', 'tipo', 'categoria', 'detalle', 'resultado'])
        conteo = {}
        for p, categoria, detalle, resultado in filas:
            conteo[categoria] = conteo.get(categoria, 0) + 1
            w.writerow([p.id, p.name or '', p.document_number or '', p.vat or '',
                        p.l10n_latam_identification_type_id.name or '', etiquetas[categoria], detalle, resultado])
        resumen = [titulo] + ['%s: %s' % (etiquetas[c], conteo[c]) for c, _e in CATEGORIAS if c in conteo]
        self.write({
            'resumen': '\n'.join(resumen),
            'archivo': base64.b64encode(salida.getvalue().encode('utf-8-sig')),
            'archivo_nombre': 'saneamiento_clientes_%s.csv' % fields.Date.today(),
        })
        return self._reabrir()

    def _reabrir(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': 'new'}

    # ------------------------------------------------------------------------------
    def action_simular(self):
        self.ensure_one()
        filas, pendientes = [], 0
        Consulta = self.env['adt.documento.consulta']
        for p, categoria, acciones, detalle in self._recorrer():
            filas.append((p, categoria, detalle, _('(simulación)')))
            if categoria == 'sin_nombres' and not Consulta.adt_ultima_valida(_documento(p.document_number or p.vat)):
                pendientes += 1
        self.pendientes_json = pendientes
        return self._reporte(filas, _('Simulación: no se escribió nada. Consultas a json.pe '
                                      'necesarias para nombres: %s.') % pendientes)

    def action_aplicar(self):
        self.ensure_one()
        filas = []
        for p, categoria, acciones, detalle in self._recorrer():
            resultado = ''
            if acciones:
                solo_tipo = set(acciones) <= CAMPOS_SOLO_TIPO
                try:
                    with self.env.cr.savepoint():
                        p.with_context(adt_sin_reglas=solo_tipo).write(acciones)
                    resultado = _('solo tipo/vat corregido') if solo_tipo else _('corregido')
                except Exception as e:  # el reporte muestra el motivo; se sigue con el resto
                    resultado = _('error: %s') % e
                    _logger.warning('Saneamiento: contacto %s no corregido: %s', p.id, e)
            filas.append((p, categoria, detalle, resultado))
        return self._reporte(filas, _('Aplicado: solo correcciones deducibles con certeza.'))

    def action_consultar_nombres(self):
        """Completa nombres y apellidos de RENIEC / Migraciones para los contactos sin partes."""
        self.ensure_one()
        if self.limite_consultas <= 0:
            raise UserError(_('Indica cuántas consultas a json.pe se pueden hacer.'))
        Partner = self.env['res.partner']
        filas, hechas = [], 0
        for p, categoria, _acciones, detalle in self._recorrer():
            if categoria != 'sin_nombres':
                continue
            numero = _documento(p.document_number or p.vat)
            Consulta = self.env['adt.documento.consulta']
            consulta = Consulta.adt_ultima_valida(numero)
            if not consulta:
                if hechas >= self.limite_consultas:
                    filas.append((p, categoria, detalle, _('pendiente: se alcanzó el límite')))
                    continue
                consulta = Consulta.adt_consultar(numero, Partner.adt_tipo_documento(numero))
                hechas += 1
            if consulta.estado != 'encontrado':
                filas.append((p, categoria, detalle, _('json.pe: %s') % consulta.estado))
                continue
            try:
                with self.env.cr.savepoint():
                    p.write({
                        'document_number': numero,
                        'nombre_completo': consulta.nombres,
                        'apellido_paterno': consulta.apellido_paterno,
                        'apellido_materno': consulta.apellido_materno,
                        'adt_cliente': True,
                        'adt_doc_verificado': True,
                        'adt_doc_fuente': 'json_pe',
                        'adt_doc_verificado_fecha': fields.Datetime.now(),
                        'adt_doc_verificado_uid': self.env.user.id,
                    })
                filas.append((p, categoria, detalle, _('nombres de json.pe aplicados')))
            except Exception as e:
                filas.append((p, categoria, detalle, _('error: %s') % e))
        return self._reporte(filas, _('Consultas a json.pe realizadas: %s.') % hechas)
