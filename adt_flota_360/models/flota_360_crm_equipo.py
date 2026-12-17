# -*- coding: utf-8 -*-
"""Secciones Equipo y Ajustes del CRM en Flota 360.

Equipo (supervisor): ventas, comisiones y cartera de cada asesora por mes, exportar las comisiones
y reasignar la cartera. Ajustes (administrador): tiempo máximo por etapa, motivos de pérdida y
reglas comerciales; se guardan en adt_crm y valen también para la app."""
import base64
import io
from datetime import date, datetime, time, timedelta

import pytz
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.osv import expression
from odoo.tools import html2plaintext

from .flota_360_crm import GRUPO_TODOS, GRUPO_VENDEDOR, ZONA, _dia

MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre',
         'octubre', 'noviembre', 'diciembre']
MESES_LISTA = 12
CAMBIOS_RECIENTES = 20
REGLAS = ('inicial_minima_pct', 'plazos_simulacion', 'vigencia_simulacion', 'requisitos_evaluacion', 'comision_pct')


def _limites_mes(mes):
    """(desde, hasta) en UTC del mes «YYYY-MM» de Lima."""
    inicio = date(int(mes[:4]), int(mes[5:7]), 1)
    fin = inicio + relativedelta(months=1)
    return tuple(ZONA.localize(datetime.combine(d, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
                 for d in (inicio, fin))


class AdtFlota360CrmEquipo(models.AbstractModel):
    _inherit = 'adt.flota360'

    def _crm_es_admin(self):
        return self.env.user.has_group('base.group_system')

    def _crm_solo_supervisor(self):
        self._crm_lead_model()
        if not self.env.user.has_group(GRUPO_TODOS):
            raise UserError(_('Solo el supervisor puede ver el equipo de ventas.'))

    def _crm_solo_admin(self):
        self._crm_lead_model()
        if not self._crm_es_admin():
            raise UserError(_('Solo un administrador puede cambiar los ajustes del CRM.'))

    def _crm_mes(self, mes):
        try:
            return '%04d-%02d' % (int(mes[:4]), date(2000, int(mes[5:7]), 1).month)
        except (TypeError, ValueError):
            return _dia(fields.Datetime.now()).strftime('%Y-%m')

    # ------------------------------------------------------------------ equipo

    def _crm_ventas_mes(self, mes):
        desde, hasta = _limites_mes(mes)
        return self.env['crm.lead'].with_context(active_test=False).search([
            ('type', '=', 'opportunity'), ('date_closed', '>=', desde), ('date_closed', '<', hasta),
            '|', ('active', '=', False), ('stage_id.is_won', '=', True)], order='date_closed')

    def _crm_comision(self, lead, pct):
        """Comisión de una venta ganada: % de lo financiado (0 si no aplica u observada)."""
        if not lead.active or not lead.adt_comisionable or lead.adt_comision_estado not in ('pendiente', 'validada'):
            return 0.0
        return round((lead.expected_revenue or 0.0) * pct / 100.0, 2)

    @api.model
    def crm_equipo(self, mes=None):
        self._crm_solo_supervisor()
        mes = self._crm_mes(mes)
        Lead = self.env['crm.lead']
        hoy = fields.Date.context_today(self)
        pct = Lead._adt_parametros()['comision_pct']
        cerradas = self._crm_ventas_mes(mes)
        ganadas = cerradas.filtered('active')
        abiertas = Lead.search([('type', '=', 'opportunity'), ('stage_id.is_won', '=', False)])
        sin_contactar = Lead.search(Lead._adt_dominio_sin_contactar())
        actividades = self.env['mail.activity'].search([('res_model', '=', 'crm.lead')])

        usuarios = self._crm_vendedores()
        # También quien ya no está en el equipo pero vendió este mes o aún tiene cartera.
        usuarios |= ganadas.mapped(lambda l: l.adt_comision_user_id or l.user_id) | abiertas.user_id
        filas = []
        for u in usuarios:
            ventas = ganadas.filtered(lambda l: (l.adt_comision_user_id or l.user_id) == u)
            cartera = abiertas.filtered(lambda l: l.user_id == u)
            vencidas = cartera.filtered(lambda l: any(a.date_deadline < hoy for a in l.activity_ids))
            nuevas = cartera & sin_contactar
            filas.append({
                'id': u.id, 'nombre': u.name,
                'ventas': len(ventas), 'monto': sum(ventas.mapped('expected_revenue')),
                'comision': sum(self._crm_comision(l, pct) for l in ventas),
                'abiertas': len(cartera), 'monto_abierto': sum(cartera.mapped('expected_revenue')),
                'hoy': len(actividades.filtered(lambda a: a.user_id == u and a.date_deadline == hoy)),
                'vencidas': len(vencidas), 'sin_contactar': len(nuevas),
                'al_dia': round(100.0 * (len(cartera) - len(vencidas | nuevas)) / len(cartera)) if cartera else 0,
            })
        filas.sort(key=lambda f: (-f['monto'], -f['abiertas'], f['nombre']))
        actual = date(int(mes[:4]), int(mes[5:7]), 1)
        ultimo = _dia(fields.Datetime.now()).replace(day=1)
        meses = [ultimo - relativedelta(months=i) for i in range(MESES_LISTA)]
        return {
            'mes': mes, 'mes_nombre': MESES[actual.month - 1],
            'meses': [[m.strftime('%Y-%m'), '%s %d' % (MESES[m.month - 1].capitalize(), m.year)] for m in meses],
            'es_mes_actual': actual == ultimo,
            'ganadas': len(ganadas), 'perdidas': len(cerradas - ganadas),
            'monto': sum(ganadas.mapped('expected_revenue')),
            'comision_pct': pct,
            'comision': sum(f['comision'] for f in filas),
            'por_validar': self.env['crm.lead'].search_count([
                ('type', '=', 'opportunity'), ('adt_comision_estado', '=', 'pendiente')]),
            'puede_ajustar': self._crm_es_admin(),
            'usuarios': filas,
        }

    @api.model
    def crm_equipo_exportar(self, mes=None):
        """Excel con las ventas ganadas del mes y su comisión: {'nombre', 'contenido' (base64)}."""
        import xlsxwriter
        self._crm_solo_supervisor()
        mes = self._crm_mes(mes)
        pct = self.env['crm.lead']._adt_parametros()['comision_pct']
        ventas = self._crm_ventas_mes(mes).filtered('active')
        estados = dict(ventas._fields['adt_comision_estado']._description_selection(self.env))
        salida = io.BytesIO()
        libro = xlsxwriter.Workbook(salida, {'in_memory': True})
        hoja = libro.add_worksheet('Comisiones')
        titulo = libro.add_format({'bold': True, 'bg_color': '#EEF2FE'})
        dinero = libro.add_format({'num_format': '#,##0.00'})
        dia = libro.add_format({'num_format': 'dd/mm/yyyy'})
        columnas = [('Asesora', 24), ('Cliente', 36), ('DNI / CE', 14), ('Moto', 24), ('Fecha de cierre', 16),
                    ('Monto financiado (S/)', 20), ('Estado de la comisión', 22), ('Comisión %', 12), ('Comisión (S/)', 14)]
        for c, (texto, ancho) in enumerate(columnas):
            hoja.set_column(c, c, ancho)
            hoja.write(0, c, texto, titulo)
        for f, l in enumerate(ventas, 1):
            vendedor = (l.adt_comision_user_id or l.user_id).name or ''
            for c, v in enumerate([vendedor, l.partner_id.name or l.contact_name or l.name or '', l.adt_documento or '',
                                   l.adt_vehiculo_id.name or '']):
                hoja.write_string(f, c, v)
            hoja.write_datetime(f, 4, datetime.combine(_dia(l.date_closed), time.min), dia)
            hoja.write_number(f, 5, l.expected_revenue or 0.0, dinero)
            hoja.write_string(f, 6, estados.get(l.adt_comision_estado, ''))
            if pct:
                hoja.write_number(f, 7, pct)
                hoja.write_number(f, 8, self._crm_comision(l, pct), dinero)
            else:
                hoja.write_string(f, 7, 'Sin definir')
        libro.close()
        return {'nombre': 'comisiones_%s.xlsx' % mes, 'contenido': base64.b64encode(salida.getvalue()).decode()}

    # ------------------------------------------------------------------ reasignar

    def _crm_vendedores(self):
        grupo = self.env.ref(GRUPO_VENDEDOR, raise_if_not_found=False)
        return grupo.users.filtered(lambda u: u.active and not u.share) if grupo else self.env['res.users']

    @api.model
    def crm_reasignar_datos(self, origen_id=None):
        """Sección Reasignar: personas con su carga, la cartera de la elegida y los últimos cambios.
        `origen_id`: un id, «libre» (sin asesora) o None para proponer a quien más lo necesita:
        primero quien ya no trabaja, luego las que nadie atiende y después la cartera más grande."""
        self._crm_solo_supervisor()
        Lead = self.env['crm.lead']
        hoy = fields.Date.context_today(self)
        abiertas = Lead.search([('type', '=', 'opportunity'), ('stage_id.is_won', '=', False)])
        actividades = self.env['mail.activity'].sudo().search([('res_model', '=', 'crm.lead')])
        personas = []
        for u in self._crm_vendedores() | abiertas.user_id | actividades.user_id:
            cartera = abiertas.filtered(lambda l: l.user_id == u)
            # Pendientes en oportunidades que no son de su cartera abierta (p. ej. ventas ya ganadas).
            sueltas = actividades.filtered(lambda a: a.user_id == u and a.res_id not in cartera.ids)
            if not cartera and not u.active and not sueltas:
                continue
            personas.append({
                'id': u.id, 'nombre': u.name, 'activa': u.active,
                'recibe': u.active and u.has_group(GRUPO_VENDEDOR),
                'abiertas': len(cartera), 'sueltas': len(sueltas),
                'vencidas': len(cartera.filtered(lambda l: any(a.date_deadline < hoy for a in l.activity_ids))),
            })
        personas.sort(key=lambda p: (p['activa'], -p['abiertas'], p['nombre']))
        libres = abiertas.filtered(lambda l: not l.user_id)

        ids = [p['id'] for p in personas]
        if origen_id != 'libre':
            origen_id = int(origen_id) if origen_id and int(origen_id) in ids else None
        if not origen_id:
            se_fue = next((p['id'] for p in personas if not p['activa']), None)
            mayor = max(personas, key=lambda p: p['abiertas'], default=None)
            origen_id = se_fue or ('libre' if libres or not mayor else mayor['id'])
        elegidas = libres if origen_id == 'libre' else abiertas.filtered(lambda l: l.user_id.id == origen_id)
        params = Lead._adt_parametros()
        canales = dict(self._crm_seleccion('adt_canal'))
        tipos = dict(self._crm_seleccion('adt_tipo_oportunidad'))
        items = []
        for lead in elegidas.sorted(lambda l: (-l.stage_id.sequence, l.create_date)):
            fila = self._crm_tarjeta(lead, hoy, params, canales, tipos)
            fila['antes'] = lead.adt_vendedor_anterior_id.sudo().name or ''
            items.append(fila)
        return {'origen': origen_id, 'personas': personas, 'libres': len(libres), 'items': items,
                'cambios': self._crm_cambios_asesora()}

    def _crm_cambios_asesora(self):
        """Últimos cambios de asesora de todas las oportunidades que ve el supervisor."""
        subtipo = self.env.ref('adt_crm.mt_cambio_vendedor', raise_if_not_found=False)
        if not subtipo:
            return []
        mensajes = self.env['mail.message'].sudo().search(
            [('model', '=', 'crm.lead'), ('subtype_id', '=', subtipo.id)], order='id desc', limit=CAMBIOS_RECIENTES)
        leads = {l.id: l for l in self.env['crm.lead'].with_context(active_test=False).search(
            [('id', 'in', mensajes.mapped('res_id'))])}
        cambios = []
        for m in mensajes.filtered(lambda m: m.res_id in leads):
            lead = leads[m.res_id]
            lineas = [x.strip() for x in html2plaintext(m.body or '').splitlines() if x.strip()]
            cambios.append({
                'id': m.id, 'lead_id': lead.id, 'cliente': lead.partner_id.name or lead.contact_name or lead.name or '',
                'fecha': fields.Datetime.to_string(m.date), 'autor': m.author_id.name or '',
                'titulo': (lineas[0] if lineas else '').rstrip('.'), 'detalle': ' · '.join(x.rstrip('.') for x in lineas[1:]),
            })
        return cambios

    @api.model
    def crm_reasignar_elegidas(self, origen_id, destino_id, lead_ids, sueltas=False, motivo=None):
        """Pasa las oportunidades elegidas de `origen_id` (id o «libre») a `destino_id` (id o «libre»).
        Sus actividades van con ellas. `sueltas`: también las actividades que tenga en otras
        oportunidades. Lo que cambió de asesora mientras tanto no se toca: se devuelve en `omitidas`."""
        self._crm_solo_supervisor()
        if not origen_id or not destino_id or str(origen_id) == str(destino_id):
            raise UserError(_('Elige a quién se las pasas.'))
        Usuario = self.env['res.users'].sudo().with_context(active_test=False)
        origen = Usuario if origen_id == 'libre' else Usuario.browse(int(origen_id)).exists()
        destino = Usuario if destino_id == 'libre' else Usuario.browse(int(destino_id)).exists()
        if destino_id != 'libre' and not (destino and destino.active and destino.has_group(GRUPO_VENDEDOR)):
            raise UserError(_('%s no puede recibir oportunidades: no es del equipo de ventas.') % (destino.name or ''))
        ids = [int(i) for i in lead_ids or []]
        abiertas = self.env['crm.lead'].sudo().search([
            ('type', '=', 'opportunity'), ('stage_id.is_won', '=', False), ('user_id', '=', origen.id)])
        leads = abiertas.filtered(lambda l: l.id in ids)
        otras = self.env['mail.activity'].sudo()
        if sueltas and origen and destino:
            otras = otras.search([('res_model', '=', 'crm.lead'), ('user_id', '=', origen.id),
                                  ('res_id', 'not in', abiertas.ids)])
        if not leads and not otras:
            raise UserError(_('Esas oportunidades ya cambiaron de asesora. Actualiza la lista.') if ids
                            else _('Elige al menos una oportunidad.'))
        motivo = (motivo or '').strip()
        if leads and destino:
            leads.with_context(adt_motivo_cambio=motivo).write({'user_id': destino.id})
        elif leads:
            leads._adt_a_bandeja(motivo or _('La liberó el supervisor.'))
        if otras:
            otras.with_context(mail_activity_quick_update=True).write({'user_id': destino.id})
        return {'oportunidades': len(leads), 'actividades': len(otras), 'omitidas': len(ids) - len(leads)}

    # ------------------------------------------------------------------ ajustes

    @api.model
    def crm_ajustes(self):
        self._crm_solo_admin()
        from odoo.addons.adt_crm.models.crm_reglas import REQUISITOS_EVALUACION
        Lead = self.env['crm.lead'].with_context(active_test=False)
        ahora = fields.Datetime.now()
        abiertas = [('type', '=', 'opportunity'), ('active', '=', True)]
        etapas = []
        for s in self._crm_etapas().filtered(lambda e: not e.is_won):
            maximo = s._adt_tiempo_maximo()
            base = abiertas + [('stage_id', '=', s.id)]
            etapas.append({
                'clave': s.adt_clave, 'nombre': s.name, 'dias': maximo, 'n': Lead.search_count(base),
                'fuera': Lead.search_count(base + [('date_last_stage_update', '<=', ahora - timedelta(days=maximo))]),
            })
        usos = {g['lost_reason'][0]: g['lost_reason_count'] for g in Lead.read_group(
            [('type', '=', 'opportunity'), ('active', '=', False), ('lost_reason', '!=', False)],
            ['lost_reason'], ['lost_reason'])}
        params = Lead._adt_parametros()
        return {
            'etapas': etapas,
            'motivos': [{'id': m.id, 'nombre': m.name, 'usos': usos.get(m.id, 0)}
                        for m in self.env['crm.lost.reason'].search([], order='id')],
            'reglas': {clave: params[clave] for clave in REGLAS},
            'requisitos': [[clave, etiqueta] for clave, etiqueta, _campo in REQUISITOS_EVALUACION],
        }

    @api.model
    def crm_ajustes_ritmo(self, dias):
        """{clave de etapa: días máximos}."""
        self._crm_solo_admin()
        etapas = {s.adt_clave: s for s in self._crm_etapas().filtered(lambda e: not e.is_won)}
        for clave, valor in (dias or {}).items():
            try:
                valor = int(valor)
            except (TypeError, ValueError):
                valor = 0
            if clave not in etapas or not 1 <= valor <= 365:
                raise UserError(_('El tiempo máximo de cada etapa va de 1 a 365 días.'))
            if clave == 'nuevo':
                self.env['ir.config_parameter'].sudo().set_param('adt_crm.dias_sin_contacto', valor)
            else:
                etapas[clave].sudo().adt_dias_maximo = valor
        return True

    @api.model
    def crm_ajustes_regla(self, clave, valor):
        """Guarda una regla comercial; vacía la deja sin definir."""
        self._crm_solo_admin()
        if clave not in REGLAS:
            raise UserError(_('Regla no válida.'))
        if clave == 'requisitos_evaluacion':
            from odoo.addons.adt_crm.models.crm_reglas import REQUISITOS_EVALUACION
            valor = ','.join(c for c, _e, _f in REQUISITOS_EVALUACION if c in (valor or []))
        elif clave == 'plazos_simulacion':
            plazos = [x.strip() for x in str(valor or '').split(',') if x.strip()]
            if not all(x.isdigit() and 0 < int(x) <= 120 for x in plazos):
                raise UserError(_('Escribe los meses separados por coma, por ejemplo 12, 18, 24, 36.'))
            valor = ','.join(str(x) for x in sorted({int(x) for x in plazos}))
        else:
            try:
                numero = float(str(valor or 0).replace(',', '.'))
            except ValueError:
                numero = -1
            if not 0 <= numero <= (365 if clave == 'vigencia_simulacion' else 100):
                raise UserError(_('El valor no es válido.'))
            if clave == 'vigencia_simulacion':
                numero = int(numero)
            valor = '%g' % numero if numero else ''
        self.env['ir.config_parameter'].sudo().set_param('adt_crm.%s' % clave, valor or False)
        return True

    @api.model
    def crm_ajustes_motivo(self, nombre, motivo_id=None, archivar=False):
        self._crm_solo_admin()
        Motivo = self.env['crm.lost.reason'].sudo()
        motivo = Motivo.browse(int(motivo_id or 0)).exists()
        if archivar:
            motivo.active = False
            return True
        nombre = (nombre or '').strip()
        if not nombre:
            raise UserError(_('Escribe el motivo.'))
        if Motivo.search_count([('name', '=ilike', nombre), ('id', '!=', motivo.id)]):
            raise UserError(_('Ese motivo ya existe.'))
        if motivo:
            motivo.name = nombre
        else:
            Motivo.create({'name': nombre})
        return True
