# -*- coding: utf-8 -*-
"""Sección «Capturas» de la vista SAT (acción JS: adt_flota_360_indicadores).

Cruza las órdenes de captura del SAT Lima (adt.captura.sat, de adt_captura_sat) con:

* la flota: vehículo vinculado, o encontrado por placa / placa original si la orden no
  quedó vinculada; cliente, razón social, financiera y captura interna en curso;
* las papeletas: el documento de la orden suele ser el número de la papeleta, así que se
  busca en las papeletas del SAT (adt.papeleta.sat) y, si no está, en las internas
  (adt.papeleta).

Con eso cada moto queda en una sola «situación», que dice qué hacer con ella (ver SITUACIONES);
los «hallazgos» de sus órdenes se muestran en el detalle. La vista filtra en el navegador.
"""
import re
from collections import defaultdict
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .flota_360_indicadores import GRUPO_GERENCIA

DIAS_LEVANTADAS = 30
# Qué hacer con cada moto, en orden de atención. El texto de cada paso está en la vista.
SITUACIONES = ('riesgo', 'levantar', 'stock', 'revisar', 'retenida')
NIVEL_ORDEN = {'critico': 0, 'atencion': 1, 'info': 2, 'ok': 3}


def _clave(texto):
    """Placa / número sin espacios ni símbolos, en mayúsculas."""
    return re.sub(r'[^A-Z0-9]', '', (texto or '').upper())


def _clave_documento(texto):
    """Número de documento comparable: solo dígitos y sin ceros a la izquierda."""
    clave = _clave(texto)
    digitos = re.sub(r'[^0-9]', '', clave).lstrip('0')
    return digitos or clave


def _es_papeleta(concepto):
    """«Inf. RNT», «Papeleta»…: órdenes por infracciones de tránsito (no deuda tributaria)."""
    texto = (concepto or '').lower()
    return any(p in texto for p in ('inf', 'papeleta', 'rnt', 'tránsito', 'transito'))


class AdtFlota360CapturaSat(models.AbstractModel):
    _inherit = 'adt.flota360'

    @api.model
    def capturas_sat(self):
        if not self.env.user.has_group(GRUPO_GERENCIA):
            raise AccessError(_('Solo gerencia puede ver las capturas del SAT.'))
        hoy = fields.Date.context_today(self)
        Orden = self._modelo('adt.captura.sat', 'vehicle_id', 'vigente', 'monto', 'placa_original', 'gestion')
        if Orden is None:
            return {'disponible': False}
        vigentes = Orden.search_read([('vigente', '=', True)], [
            'name', 'placa', 'placa_original', 'vehicle_id', 'concepto', 'anio', 'referencia', 'monto',
            'primera_vez_visto', 'ultima_vez_visto', 'gestion', 'responsable_id'])
        desde = fields.Datetime.now() - timedelta(days=DIAS_LEVANTADAS)
        self._cap_vehiculos(vigentes)
        self._cap_contexto(vigentes)
        self._cap_papeletas(vigentes)
        nuevas_desde = self._cap_nuevas_desde()
        for o in vigentes:
            o['nueva'] = bool(nuevas_desde and o['primera_vez_visto'] and o['primera_vez_visto'] >= nuevas_desde)
            o['hallazgos'] = self._cap_hallazgos(o)
            o['dias'] = (hoy - self._sat_fecha(o['primera_vez_visto'])).days if o['primera_vez_visto'] else 0
        Vehicle = self.env['fleet.vehicle']
        ultima = self._cap_ultima_consulta()
        return {
            'disponible': True,
            'razones': self._rep_razones(),
            'filas': self._cap_filas(vigentes),
            'levantadas': Orden.search([('vigente', '=', False), ('levantada_en', '>=', desde)]).ids,
            'sin_consultar': Vehicle.search([('captura_sat_estado', '=', 'sin_consultar')]).ids,
            'ultima': fields.Datetime.to_string(ultima) if ultima else False,
        }

    def _cap_ultima_consulta(self):
        """Última vez que se consultaron capturas en el SAT (también por placas fuera de la flota)."""
        vehiculo = self.env['fleet.vehicle'].search([('captura_sat_ultima_consulta', '!=', False)], limit=1,
                                                    order='captura_sat_ultima_consulta desc')
        orden = self.env['adt.captura.sat'].search([('ultima_vez_visto', '!=', False)], limit=1, order='ultima_vez_visto desc')
        return max(filter(None, (vehiculo.captura_sat_ultima_consulta, orden.ultima_vez_visto)), default=False)

    def _cap_nuevas_desde(self):
        """Una orden es nueva si apareció en la última consulta: la marca dura hasta la siguiente.
        Cuenta la jornada completa (desde las 20:00 de Lima), porque una corrida dura horas."""
        ultima = self._cap_ultima_consulta()
        corte = timedelta(hours=1)  # 20:00 de Lima = 01:00 UTC
        return datetime.combine((ultima - corte).date(), time.min) + corte if ultima else False

    # ------------------------------------------------------------------ cruce

    def _cap_vehiculos(self, ordenes):
        """Los dos vehículos posibles de cada orden.

        * _vid_actual: el vinculado a la orden o, si no hay, el de la placa actual;
        * _vid_original: el de la placa original, cuando el SAT la publica distinta;
        * _vid: el principal (actual o, si no está en la flota, el original).
        """
        Sat = self.env['adt.papeleta.sat'] if 'adt.papeleta.sat' in self.env else None
        cache = {}

        def buscar(placa):
            placa = _clave(placa)
            if not placa or Sat is None:
                return False
            if placa not in cache:
                cache[placa] = Sat._buscar_vehiculo(placa).id
            return cache[placa]

        for o in ordenes:
            o['_cambio_placa'] = bool(o['placa_original']) and _clave(o['placa_original']) != _clave(o['placa'])
            o['_vid_original'] = buscar(o['placa_original']) if o['_cambio_placa'] else False
            if o['vehicle_id']:
                o['_vid_actual'], o['_match'] = o['vehicle_id'][0], 'vinculado'
            elif buscar(o['placa']):
                o['_vid_actual'], o['_match'] = buscar(o['placa']), 'placa'
            else:
                o['_vid_actual'] = False
                o['_match'] = 'placa_original' if o['_vid_original'] else 'sin_flota'
            if o['_vid_original'] == o['_vid_actual']:
                o['_vid_original'] = False  # la placa original es del mismo vehículo
            o['_vid'] = o['_vid_actual'] or o['_vid_original']

    def _cap_contexto(self, ordenes):
        """Resumen de los vehículos de cada orden: cliente, razón social, financiera, captura interna…"""
        vids = {v for o in ordenes for v in (o['_vid_actual'], o['_vid_original']) if v}
        Vehicle = self.env['fleet.vehicle'].with_context(active_test=False)
        resumen_de = {r['id']: r for r in self._resumenes(Vehicle.browse(list(vids)))} if vids else {}
        activos = {v['id']: v['active'] for v in Vehicle.browse(list(vids)).read(['active'])}
        razon = self._rep_razon_de(vids)

        def tarjeta(vid):
            r = resumen_de.get(vid)
            if not r:
                return None
            cliente = r.get('cliente') or {}
            interna = next((m for m in r.get('modulos', []) if m['key'] == 'capturas'), None)
            return {
                'id': r['id'],
                'placa': r['placa'],
                'nombre': ' '.join(filter(None, [r.get('marca'), r.get('modelo')])),
                'anio': r.get('anio') or '',
                'color': r.get('color') or '',
                'cliente': cliente.get('nombre') or '',
                'documento': cliente.get('documento') or '',
                'telefono': cliente.get('telefono') or '',
                'con_cliente': not r.get('stock'),
                'razon': razon.get(vid) or '',
                'razon_social': r.get('razon_social') or '',
                'financiera': r.get('financiera') or '',
                'captura_interna': interna['texto'] if interna else '',
                'archivado': not activos.get(vid, True),
            }

        for o in ordenes:
            o['_vehiculo_actual'] = tarjeta(o['_vid_actual'])
            o['_vehiculo_original'] = tarjeta(o['_vid_original'])
            o['_vehiculo'] = o['_vehiculo_actual'] or o['_vehiculo_original'] or {}

    def _cap_papeletas(self, ordenes):
        """Papeleta SAT o interna del documento de cada orden (el documento es el número de la papeleta)."""
        claves = {_clave_documento(o['name']) for o in ordenes if o['name']}
        for o in ordenes:
            o['_papeleta'] = None
        if not claves:
            return
        Sat = self._modelo('adt.papeleta.sat', 'estado_pago', 'deuda', 'papeleta_id')
        por_clave = defaultdict(list)
        if Sat is not None:
            self.env.cr.execute("""
                SELECT id FROM adt_papeleta_sat
                 WHERE ltrim(regexp_replace(coalesce(name, ''), '[^0-9]', '', 'g'), '0') IN %s
                    OR regexp_replace(upper(coalesce(name, '')), '[^A-Z0-9]', '', 'g') IN %s
            """, (tuple(claves), tuple(claves)))
            # El SQL solo ubica candidatas; la búsqueda aplica las reglas de acceso (compañía).
            ids = [r[0] for r in self.env.cr.fetchall()]
            for p in Sat.search([('id', 'in', ids)]).read(['name', 'placa', 'estado_pago', 'estado_sat', 'deuda', 'importe',
                                           'fecha_infraccion', 'codigo_falta', 'papeleta_id', 'vehicle_id']):
                por_clave[_clave_documento(p['name'])].append(p)

        Interna = self._modelo('adt.papeleta', 'name', 'state', 'monto')
        for o in ordenes:
            candidatas = por_clave.get(_clave_documento(o['name'])) or []
            # Prioridad: misma placa que la orden; luego, la del mismo vehículo; luego, cualquiera.
            exacta = [p for p in candidatas if _clave(p['placa']) in (_clave(o['placa']), _clave(o['placa_original']))]
            suyos = {v for v in (o['_vid_actual'], o['_vid_original']) if v}
            mismo_vehiculo = [p for p in candidatas if self._id(p['vehicle_id']) in suyos]
            p = (exacta or mismo_vehiculo or candidatas or [None])[0]
            if p:
                o['_papeleta'] = {
                    'tipo': 'sat', 'id': p['id'], 'numero': p['name'],
                    'coincide': 'exacta' if exacta else ('vehiculo' if mismo_vehiculo else 'documento'),
                    'placa': p['placa'] or '',
                    'pagada': p['estado_pago'] != 'pendiente',
                    'estado': p['estado_sat'] or ('Pagada' if p['estado_pago'] != 'pendiente' else 'Pendiente'),
                    'deuda': p['deuda'] or p['importe'] or 0.0,
                    'falta': p['codigo_falta'] or '',
                    'fecha': fields.Date.to_string(p['fecha_infraccion']) if p['fecha_infraccion'] else False,
                    'interna': self._m2o(p['papeleta_id']),
                    'interna_id': self._id(p['papeleta_id']),
                }
                continue
            if Interna is None or 'adt.papeleta.sat' not in self.env:
                continue
            internas = Interna.search([('id', 'in', self.env['adt.papeleta.sat']._candidatas_internas(o['name']).ids)])
            if len(internas) == 1:
                i = internas.read(['name', 'state', 'monto', 'vehicle_id'])[0]
                o['_papeleta'] = {
                    'tipo': 'interna', 'id': i['id'], 'numero': i['name'], 'coincide': 'documento',
                    'placa': '', 'pagada': i['state'] == 'pagado', 'estado': self._etiqueta(Interna, 'state', i['state']),
                    'deuda': i['monto'] or 0.0, 'falta': '', 'fecha': False, 'interna': i['name'], 'interna_id': i['id'],
                }

    def _cap_hallazgos(self, o):
        """Lo que hay que saber de la orden, del más al menos grave."""
        h = []
        # situacion=True: ya lo dice el grupo de la moto, no se repite en el detalle.
        add = lambda nivel, texto, situacion=False: h.append({'nivel': nivel, 'texto': texto, 'situacion': situacion})
        v, p = o['_vehiculo'], o['_papeleta']
        if v and v['captura_interna']:
            add('info', _('Vehículo ya retenido por ADT (%s)') % v['captura_interna'])
        elif v and v['con_cliente']:
            add('critico', _('Moto con cliente: puede ser capturada en la calle'), True)
        elif v:
            add('atencion', _('Moto en stock con orden de captura'), True)
        if o['_match'] == 'sin_flota':
            add('atencion', _('La placa no está en la flota'), True)
        elif o['_match'] == 'placa':
            add('atencion', _('Encontrado por placa: la orden no está vinculada al vehículo'))
        elif o['_match'] == 'placa_original':
            add('atencion', _('Encontrado por placa original %s') % o['placa_original'])
        elif o['_cambio_placa']:
            add('info', _('Placa original distinta: %s') % o['placa_original'])
        if o['_vehiculo_actual'] and o['_vehiculo_original']:
            orig = o['_vehiculo_original']
            add('critico' if orig['con_cliente'] and not orig['captura_interna'] else 'atencion',
                _('La placa original %s es de otro vehículo de la flota%s: dos vehículos afectados')
                % (o['placa_original'], ' (con cliente: %s)' % orig['cliente'] if orig['con_cliente'] else ''))
        if v and v.get('archivado'):
            add('atencion', _('El vehículo está archivado'))
        if p and p['pagada']:
            add('atencion', _('Papeleta %s pagada, pero la orden sigue vigente') % p['numero'])
        elif p and p['coincide'] == 'documento' and p['placa']:
            add('atencion', _('La papeleta %s figura con otra placa (%s)') % (p['numero'], p['placa']))
        elif p and p['tipo'] == 'sat' and abs((p['deuda'] or 0.0) - (o['monto'] or 0.0)) >= 1:
            add('info', _('Monto en captura %s y deuda de la papeleta %s') % (self._soles(o['monto']), self._soles(p['deuda'])))
        elif not p and _es_papeleta(o['concepto']):
            add('atencion', _('Papeleta sin registrar: no figura en las papeletas SAT ni internas'))
        elif not p:
            add('info', _('Concepto «%s»: no es una papeleta de tránsito') % (o['concepto'] or _('sin concepto')))
        return sorted(h, key=lambda x: NIVEL_ORDEN[x['nivel']])

    def _cap_situacion(self, ordenes):
        """Una de SITUACIONES para la moto de estas órdenes."""
        o = ordenes[0]
        if not o['_vehiculo']:
            return 'revisar'  # la placa no está en la flota
        if all(x['_papeleta'] and x['_papeleta']['pagada'] for x in ordenes):
            return 'levantar'  # ya se pagó: falta que el SAT retire la orden
        motos = [v for v in (o['_vehiculo_actual'], o['_vehiculo_original']) if v]
        if any(v['con_cliente'] and not v['captura_interna'] for v in motos):
            return 'riesgo'
        return 'retenida' if o['_vehiculo']['captura_interna'] else 'stock'

    def _cap_filas(self, vigentes):
        """Una fila por vehículo (o placa fuera de la flota), con sus órdenes y papeletas."""
        grupos = defaultdict(list)
        for o in vigentes:
            clave = ('v', o['_vid']) if o['_vid'] else ('p', _clave(o['placa']))
            grupos[clave + (o['_vid_original'] or _clave(o['placa_original']) if o['_cambio_placa'] else '',)].append(o)
        filas = []
        for lista in grupos.values():
            hallazgos, vistos = [], set()
            for o in lista:
                for h in o['hallazgos']:
                    if h['texto'] not in vistos:
                        vistos.add(h['texto'])
                        hallazgos.append(h)
            hallazgos.sort(key=lambda x: NIVEL_ORDEN[x['nivel']])
            primera = lista[0]
            filas.append({
                'placa': primera['placa'],
                'vehicle_id': primera['_vid'] or False,
                'match': primera['_match'],
                'situacion': self._cap_situacion(lista),
                'nueva': any(o['nueva'] for o in lista),
                'razon': (primera['_vehiculo'] or {}).get('razon') or '',
                'vehiculo': primera['_vehiculo'] or None,
                'placa_original': primera['placa_original'] if primera['_cambio_placa'] else '',
                'vehiculo_actual': primera['_vehiculo_actual'],
                'vehiculo_original': primera['_vehiculo_original'],
                'nivel': hallazgos[0]['nivel'] if hallazgos else 'info',
                'hallazgos': hallazgos,
                'monto': sum(o['monto'] or 0.0 for o in lista),
                'dias': max(o['dias'] for o in lista),
                'ordenes': [{
                    'id': o['id'], 'documento': o['name'], 'concepto': o['concepto'] or '', 'anio': o['anio'] or '',
                    'referencia': o['referencia'] or '', 'placa_original': o['placa_original'] or '',
                    'monto': o['monto'] or 0.0, 'dias': o['dias'],
                    'detectada': fields.Datetime.to_string(o['primera_vez_visto']) if o['primera_vez_visto'] else False,
                    'ultima_consulta': fields.Datetime.to_string(o['ultima_vez_visto']) if o['ultima_vez_visto'] else False,
                    'gestion': o['gestion'],
                    'nueva': o['nueva'],
                    'responsable': self._m2o(o['responsable_id']),
                    'papeleta': o['_papeleta'],
                } for o in sorted(lista, key=lambda o: -(o['monto'] or 0.0))],
            })
        filas.sort(key=lambda r: (SITUACIONES.index(r['situacion']), not r['nueva'], -r['monto'], -r['dias']))
        return filas
