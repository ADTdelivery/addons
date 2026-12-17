# -*- coding: utf-8 -*-
"""Reporte diario de papeletas (sección «Reporte del día» de la vista SAT y su PDF).

Se arma con las consultas que el monitor del SAT deja en Odoo (adt.papeleta.sat.import): para
cada placa vale su última consulta completa hasta ese día. Por eso siempre hay reporte: si una
noche el monitor no corrió o una placa falló, se muestra lo último conocido y se avisa.

El día del reporte empieza a las 20:00 (Lima) del día anterior, para que una corrida nocturna
que cruza la medianoche quede completa en el reporte de la mañana siguiente.
"""
import json
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .flota_360 import nivel_sat
from .flota_360_indicadores import GRUPO_GERENCIA

# Medianoche de Lima son las 05:00 UTC; el corte de las 20:00 del día anterior, la 01:00 UTC.
CORTE_UTC = timedelta(hours=1)
LIMA_UTC = timedelta(hours=5)
CONSULTA_COMPLETA = ('con_papeletas', 'sin_papeletas')
DIAS_HISTORIAL = 10
ESTADOS_EJECUCION_MALA = ('fallida', 'con_errores', 'cancelada')


def dia_reporte(utc):
    """Día del reporte al que pertenece un instante UTC."""
    return (utc - CORTE_UTC).date()


class AdtFlota360ReporteSat(models.AbstractModel):
    _inherit = 'adt.flota360'

    @api.model
    def reporte_papeletas(self, fecha=None):
        """Reporte de un día (sin fecha: el último). La vista filtra y suma en el navegador."""
        if not self.env.user.has_group(GRUPO_GERENCIA):
            raise AccessError(_('Solo gerencia puede ver el reporte de papeletas.'))
        Sat = self._modelo('adt.papeleta.sat', 'vehicle_id', 'primera_vez_visto', 'resuelta_en', 'deuda')
        if Sat is None:
            return {'disponible': False}
        self.env['adt.papeleta.sat.import'].flush()
        Sat.flush()

        ultimo = self._rep_ultimo_dia()
        dia = min(fields.Date.to_date(fecha) or ultimo, ultimo)
        desde = datetime.combine(dia, time.min) + CORTE_UTC
        hasta = desde + timedelta(days=1)

        consultas = self._rep_consultas(desde, hasta)
        papeletas, salieron = self._rep_papeletas(Sat, desde, hasta, dia)
        placas = self._rep_placas(papeletas, salieron, consultas['vehiculos'])
        return {
            'disponible': True,
            'fecha': fields.Date.to_string(dia),
            'ultimo': fields.Date.to_string(ultimo),
            'consulta': consultas['resumen'],
            'monitoreadas': self._rep_por_razon(consultas['vehiculos']),
            'sin_consultar': consultas['fallidas'],
            'razones': self._rep_razones(),
            'placas': placas,
            'historial': self._rep_historial(ultimo),
        }

    @api.model
    def sat_novedades(self):
        """Cuántas papeletas y capturas nuevas hay, para las marcas del menú de la vista SAT."""
        if not self.env.user.has_group(GRUPO_GERENCIA):
            raise AccessError(_('Solo gerencia puede ver las novedades del SAT.'))
        res = {'reporte': 0, 'capturas': 0}
        Sat = self._modelo('adt.papeleta.sat', 'primera_vez_visto')
        if Sat is not None:
            desde = datetime.combine(self._rep_ultimo_dia(), time.min) + CORTE_UTC
            res['reporte'] = Sat.search_count([('primera_vez_visto', '>=', desde), ('estado_pago', '=', 'pendiente')])
        Orden = self._modelo('adt.captura.sat', 'vigente', 'primera_vez_visto')
        desde = self._cap_nuevas_desde() if Orden is not None else False
        if desde:
            res['capturas'] = Orden.search_count([('vigente', '=', True), ('primera_vez_visto', '>=', desde)])
        return res

    def _rep_ultimo_dia(self):
        """Día del último reporte. Desde las 20:00 corre el día siguiente, pero su reporte existe
        recién con la primera consulta."""
        ahora = fields.Datetime.now()
        hoy, ultimo = (ahora - LIMA_UTC).date(), dia_reporte(ahora)
        return hoy if ultimo > hoy and not self._rep_hubo_consulta(ultimo) else ultimo

    # ---------------------------------------------------------------- consultas

    def _rep_hubo_consulta(self, dia):
        desde = datetime.combine(dia, time.min) + CORTE_UTC
        return bool(self.env['adt.papeleta.sat.import'].sudo().search_count([
            ('consultado_en', '>=', desde), ('consultado_en', '<', desde + timedelta(days=1))]))

    def _rep_consultas(self, desde, hasta):
        """Qué se consultó ese día: placas, horas, fallas y estado de la corrida."""
        a_texto = lambda v: fields.Datetime.to_string(v) if v else False
        self.env.cr.execute("""
            SELECT DISTINCT ON (placa) placa, vehicle_id, estado_consulta, mensaje
              FROM adt_papeleta_sat_import
             WHERE consultado_en >= %s AND consultado_en < %s AND coalesce(placa, '') != ''
             ORDER BY placa, (estado_consulta IN %s) DESC, consultado_en DESC, id DESC
        """, (desde, hasta, CONSULTA_COMPLETA))
        vehiculos, fallidas = {}, {}
        for placa, vehicle_id, estado, mensaje in self.env.cr.fetchall():
            vehiculos[placa] = vehicle_id
            if estado not in CONSULTA_COMPLETA:
                fallidas[placa] = mensaje or _('El SAT no respondió.')
        completas = set(vehiculos) - set(fallidas)

        self.env.cr.execute("""
            SELECT min(consultado_en) FILTER (WHERE consultado_en >= %s), max(consultado_en), min(consultado_en)
              FROM adt_papeleta_sat_import WHERE consultado_en < %s
        """, (desde, hasta))
        inicio, fin, primera = self.env.cr.fetchone()

        corridas = self.env['adt.papeleta.sat.ejecucion'].sudo().search([
            ('create_date', '>=', desde), ('create_date', '<', hasta)])
        for linea in corridas.mapped('linea_ids'):
            vehiculos.setdefault(linea.placa, linea.vehicle_id.id)
            if linea.state in ('error', 'no_consultada') and linea.placa not in completas:
                fallidas.setdefault(linea.placa, linea.mensaje or _('No se llegó a consultar.'))
        en_curso = corridas.filtered(lambda c: c.state in ('pendiente', 'en_proceso'))
        problema = corridas.filtered(lambda c: c.state in ESTADOS_EJECUCION_MALA and c.error)[:1]
        return {
            'vehiculos': vehiculos,
            'fallidas': [{'placa': p, 'motivo': m} for p, m in sorted(fallidas.items())],
            'resumen': {
                'hubo': bool(inicio),
                'inicio': a_texto(inicio),
                'fin': a_texto(fin),
                'primera': bool(primera and primera >= desde),
                'en_curso': {'procesadas': sum(en_curso.mapped('procesadas')),
                             'total': sum(en_curso.mapped('total_placas'))} if en_curso else False,
                'problema': problema.error or False,
            },
        }

    def _rep_historial(self, ultimo):
        """Últimos días: si hubo consulta y cuántas papeletas aparecieron o salieron."""
        desde = ultimo - timedelta(days=DIAS_HISTORIAL - 1)
        inicio = datetime.combine(desde, time.min) + CORTE_UTC

        def contar(tabla, campo):
            self.env.cr.execute(
                "SELECT ({c} - interval '1 hour')::date, count(*) FROM {t} WHERE {c} >= %s GROUP BY 1".format(
                    c=campo, t=tabla), (inicio,))
            return dict(self.env.cr.fetchall())

        consultas = contar('adt_papeleta_sat_import', 'consultado_en')
        nuevas = contar('adt_papeleta_sat', 'primera_vez_visto')
        salieron = contar('adt_papeleta_sat', 'resuelta_en')
        dias = [ultimo - timedelta(days=n) for n in range(DIAS_HISTORIAL)]
        return [{'fecha': fields.Date.to_string(d), 'hubo': bool(consultas.get(d)),
                 'nuevas': nuevas.get(d, 0), 'salieron': salieron.get(d, 0)} for d in dias]

    # ---------------------------------------------------------------- papeletas

    def _rep_papeletas(self, Sat, desde, hasta, dia):
        """(pendientes al cierre del día, las que dejaron de figurar ese día)."""
        from odoo.addons.adt_papeletas.models.papeleta_sat import ESTADOS_PAGADOS, _fecha, _numero

        self.env.cr.execute("""
            SELECT u.placa, u.vehicle_id, u.consultado_en, u.payload
              FROM (SELECT DISTINCT ON (placa) placa, vehicle_id, consultado_en, estado_consulta, payload
                      FROM adt_papeleta_sat_import
                     WHERE consultado_en < %s AND estado_consulta IN %s AND coalesce(placa, '') != ''
                     ORDER BY placa, consultado_en DESC, id DESC) u
             WHERE u.estado_consulta = 'con_papeletas'
        """, (hasta, CONSULTA_COMPLETA))
        crudas = []
        for placa, vehicle_id, consultado, payload in self.env.cr.fetchall():
            for p in json.loads(payload or '{}').get('papeletas') or []:
                numero = (p.get('numero_papeleta') or '').strip()
                if numero and not any(e in (p.get('estado') or '').lower() for e in ESTADOS_PAGADOS):
                    crudas.append((placa, vehicle_id, consultado, numero, p))

        registros = {r['name']: r for r in Sat.search_read(
            [('name', 'in', [c[3] for c in crudas])], ['name', 'vehicle_id', 'primera_vez_visto'])}
        pendientes = []
        for placa, vehicle_id, consultado, numero, p in crudas:
            r = registros.get(numero) or {}
            vista = r.get('primera_vez_visto')
            monto = _numero(p.get('deuda_num', p.get('deuda'))) or _numero(p.get('importe_num', p.get('importe'))) or 0.0
            pendientes.append(self._rep_fila(
                dia, placa, self._id(r.get('vehicle_id')) or vehicle_id, numero, r.get('id'), p.get('codigo_falta'),
                _fecha(p.get('fecha_infraccion')) or (vista and (vista - LIMA_UTC).date()), p.get('estado'), monto,
                nueva=bool(vista and desde <= vista < hasta),
                # Con datos de un día anterior: esa placa no se pudo consultar en este.
                consultada=False if consultado >= desde else fields.Datetime.to_string(consultado)))

        salieron = [self._rep_fila(
            dia, r['placa'] or '', self._id(r['vehicle_id']), r['name'], r['id'], r['codigo_falta'],
            r['fecha_infraccion'], r['estado_sat'], r['deuda'] or r['importe'] or 0.0)
            for r in Sat.search_read([('resuelta_en', '>=', desde), ('resuelta_en', '<', hasta)], [
                'name', 'placa', 'vehicle_id', 'codigo_falta', 'fecha_infraccion', 'estado_sat', 'deuda', 'importe'])]
        return pendientes, salieron

    def _rep_fila(self, dia, placa, vehicle_id, numero, sat_id, falta, fecha, estado, monto, nueva=False, consultada=False):
        dias = max((dia - fecha).days, 0) if fecha else 0
        return {
            'id': sat_id or False, 'numero': numero, 'placa': placa, 'vehicle_id': vehicle_id or False,
            'falta': falta or '', 'fecha': fields.Date.to_string(fecha) if fecha else False, 'dias': dias,
            'estado': estado or '', 'nivel': nivel_sat(estado), 'tipo': self._sat_tipo({'estado_sat': estado}, dias),
            'monto': monto, 'nueva': nueva, 'consultada': consultada,
        }

    def _rep_placas(self, pendientes, salieron, consultadas):
        """Una entrada por placa con su cliente, razón social, financiera y papeletas."""
        grupos = {}
        for clave, filas in (('papeletas', pendientes), ('salieron', salieron)):
            for f in filas:
                g = grupos.setdefault(f['placa'], {'placa': f['placa'], 'vehicle_id': False, 'papeletas': [], 'salieron': []})
                g['vehicle_id'] = g['vehicle_id'] or f['vehicle_id'] or consultadas.get(f['placa']) or False
                g[clave].append(f)
        Vehicle = self.env['fleet.vehicle'].with_context(active_test=False)
        vehiculos = Vehicle.browse({g['vehicle_id'] for g in grupos.values() if g['vehicle_id']}).exists()
        resumen = {r['id']: r for r in self._resumenes(vehiculos)} if vehiculos else {}
        razon = self._rep_razon_de(vehiculos.ids)
        res = []
        for g in grupos.values():
            r = resumen.get(g['vehicle_id']) or {}
            nuevas = sum(1 for p in g['papeletas'] if p['nueva'])
            g['papeletas'].sort(key=lambda p: (not p['nueva'], p['fecha'] or '', p['numero']))
            g.update(
                cliente=(r.get('cliente') or {}).get('nombre') or '', modelo=r.get('modelo') or '',
                financiera=r.get('financiera') or '', razon=razon.get(g['vehicle_id']) or '',
                nuevas=nuevas, total=sum(p['monto'] for p in g['papeletas']),
                # nueva: la placa tiene alguna papeleta de hoy; primera: antes no tenía ninguna.
                grupo='nueva' if nuevas else ('antes' if g['papeletas'] else 'salio'),
                primera=bool(nuevas) and nuevas == len(g['papeletas']) and not g['salieron'],
            )
            res.append(g)
        return sorted(res, key=lambda g: g['placa'])

    # ---------------------------------------------------------------- razón social

    def _rep_razon_de(self, vehicle_ids):
        Vehicle = self.env['fleet.vehicle'].with_context(active_test=False)
        if 'razon_social' not in Vehicle._fields:
            return {}
        return {v['id']: v['razon_social'] or '' for v in Vehicle.search_read(
            [('id', 'in', [i for i in vehicle_ids if i])], ['razon_social'])}

    def _rep_razones(self):
        Vehicle = self.env['fleet.vehicle']
        if 'razon_social' not in Vehicle._fields:
            return []
        return [{'id': k, 'name': v} for k, v in Vehicle._fields['razon_social']._description_selection(self.env)]

    def _rep_por_razon(self, vehiculos):
        """Placas consultadas por razón social ('' = sin razón social o fuera de la flota)."""
        razon = self._rep_razon_de(vehiculos.values())
        res = {}
        for vid in vehiculos.values():
            clave = razon.get(vid) or ''
            res[clave] = res.get(clave, 0) + 1
        return res


class ReportPapeletasDiario(models.AbstractModel):
    _name = 'report.adt_flota_360.report_papeletas_diario'
    _description = 'Reporte diario de papeletas (PDF)'

    @api.model
    def _get_report_values(self, docids, data=None):
        """data: fecha, razon, filtro (texto) y, si hay filtros en pantalla, las placas visibles."""
        data = data or {}
        rep = self.env['adt.flota360'].reporte_papeletas(data.get('fecha'))
        if not rep['disponible']:
            raise AccessError(_('El módulo de papeletas SAT no está instalado o no tienes acceso.'))
        placas, razon = data.get('placas'), data.get('razon')
        filas = rep['placas'] if placas is None else [g for g in rep['placas'] if g['placa'] in set(placas)]
        grupos = [
            (_('Placas con papeletas nuevas'), [g for g in filas if g['grupo'] == 'nueva']),
            (_('Placas que ya tenían papeletas'), [g for g in filas if g['grupo'] == 'antes']),
        ]
        pendientes = [p for g in filas for p in g['papeletas']]
        monitoreadas = rep['monitoreadas']
        return {
            'rep': rep,
            'grupos': [(titulo, lista) for titulo, lista in grupos if lista],
            'salieron': [p for g in filas for p in g['salieron']],
            'razon': dict((r['id'], r['name']) for r in rep['razones']).get(razon)
            or (_('Sin razón social') if razon == '' else _('Todas las razones sociales')),
            'razon_de': dict((r['id'], r['name']) for r in rep['razones']),
            'filtro': data.get('filtro') or '',
            'monitoreadas': sum(monitoreadas.values()) if razon is None else monitoreadas.get(razon, 0),
            'n_papeletas': len(pendientes),
            'n_nuevas': sum(1 for p in pendientes if p['nueva']),
            'total': sum(p['monto'] for p in pendientes),
            'fmt': lambda v: 'S/ {:,.2f}'.format(v or 0.0),
            'fd': lambda s: '%s/%s/%s' % (s[8:10], s[5:7], s[:4]) if s else '—',
            'fh': lambda s: (fields.Datetime.to_datetime(s) - LIMA_UTC).strftime('%d/%m/%Y %H:%M') if s else '—',
        }
