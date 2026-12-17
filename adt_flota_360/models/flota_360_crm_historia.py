# -*- coding: utf-8 -*-
"""Historia del cliente en la ficha del CRM: desde el primer contacto (y por qué canal) hasta que se
gana o se pierde, en orden, con los días que pasaron y cuánto tiempo se quedó en cada etapa.

Se arma con lo que ya guarda Odoo (mensajes, cambios registrados, simulaciones y expedientes); no hay
que registrar nada aparte y funciona con las oportunidades anteriores."""
import re
from datetime import timedelta

from lxml import etree, html

from odoo import _, fields, models
from odoo.tools import html2plaintext

from .flota_360_crm import TIPOS_NOTA, dias_entre

MAX_MENSAJES = 300
# Cambios que ya se cuentan de otra forma (etapa, vendedor, cierre) o son internos.
CAMPOS_CONTADOS = ('stage_id', 'user_id', 'active', 'lost_reason', 'adt_comision_user_id', 'adt_comisionable',
                   'adt_comision_estado')
INICIO_POR_CANAL = {
    'whatsapp': 'Primer contacto por WhatsApp',
    'llamada': 'Primer contacto por llamada',
    'tienda': 'Primer contacto en la tienda',
    'referido': 'Llegó referido',
    'facebook': 'Primer contacto por Facebook',
    'web': 'Llegó por la página web',
    'app': 'Lo registró el vendedor desde la app',
    'recompra': 'Cliente que vuelve a comprar',
    'link': 'Llegó por el link del vendedor',
}
TONO_RESULTADO = {'Avanzó': 'ok', 'Pidió tiempo': 'info', 'No contestó': 'atencion', 'No le interesa': 'critico'}
RE_AUTOMATICO = re.compile(r'^Pasó a «(?P<etapa>.+?)» automáticamente(?:: (?P<motivo>.+?))?\.?$', re.S)


class AdtFlota360CrmHistoria(models.AbstractModel):
    _inherit = 'adt.flota360'

    def _crm_cierre(self, lead):
        """Cuándo se ganó o se perdió (None si sigue abierta)."""
        if lead.stage_id.is_won or not lead.active:
            return lead.date_closed or lead.date_last_stage_update or lead.write_date
        return None

    def _crm_historia(self, lead):
        """{'inicio', 'fin', 'dias', 'estado', 'canal', 'canal_texto', 'titulo', 'etapas': {clave: …}, 'eventos': […]}"""
        lead = lead.sudo()
        inicio = lead.create_date
        cierre = self._crm_cierre(lead)
        fin = cierre or fields.Datetime.now()
        estado = 'ganada' if lead.stage_id.is_won else ('perdida' if not lead.active else 'abierta')
        mensajes = lead.message_ids.filtered(
            lambda m: m.message_type in ('comment', 'notification'))[:MAX_MENSAJES].sorted('id')
        eventos = [self._crm_evento_inicio(lead, mensajes)]
        eventos += self._crm_eventos_mensajes(lead, mensajes, estado, cierre)
        eventos += self._crm_eventos_proceso(lead)
        if estado == 'perdida' and not any(e['tipo'] == 'perdida' for e in eventos):
            eventos.append(self._crm_evento('perdida', cierre, _('Se perdió: %s') % (
                lead.lost_reason.name or _('sin motivo')), icono='fa-times', tono='critico'))
        # El primer contacto siempre abre la historia; a igual hora se respeta el orden en que se anotaron.
        eventos = eventos[:1] + sorted(eventos[1:], key=lambda e: e['_fecha'])
        for e in eventos:
            e['dia'] = dias_entre(inicio, e['_fecha'])
            e['fecha'] = fields.Datetime.to_string(e.pop('_fecha'))
        return {
            'inicio': fields.Datetime.to_string(inicio),
            'fin': fields.Datetime.to_string(cierre) if cierre else '',
            'dias': dias_entre(inicio, fin),
            'minutos': max(int((fin - inicio).total_seconds() // 60), 0),
            'estado': estado,
            'canal': lead.adt_canal or '',
            'titulo': eventos[0]['titulo'],
            'contactos': len([e for e in eventos if e['tipo'] in ('actividad', 'llamada', 'whatsapp', 'visita')]),
            'etapas': self._crm_tiempo_etapas(lead, mensajes, inicio, fin, estado),
            'eventos': eventos,
        }

    # ------------------------------------------------------------------ eventos

    def _crm_evento(self, tipo, fecha, titulo, texto='', autor='', icono='', tono='', **extra):
        return dict({'id': 0, 'tipo': tipo, '_fecha': fecha, 'titulo': titulo, 'texto': texto or '', 'autor': autor or '',
                     'icono': icono, 'tono': tono, 'resultado': '', 'cambios': [], 'menor': False}, **extra)

    def _crm_evento_inicio(self, lead, mensajes):
        # El nombre con que se registró: el de antes del primer cambio de nombre.
        nombre = next((t.old_value_char for m in mensajes for t in m.tracking_value_ids
                       if t.field.name == 'contact_name' and t.old_value_char), lead.contact_name)
        if lead.adt_creada_por_expediente:
            titulo = _('Llegó listo para financiar')
            texto = _('No se había registrado como prospecto: entró directo con su expediente.')
        else:
            titulo = INICIO_POR_CANAL.get(lead.adt_canal) or _('Se registró el prospecto')
            if lead.adt_canal == 'referido' and lead.adt_referido_por_id:
                titulo = _('Llegó referido por %s') % lead.adt_referido_por_id.name
            texto = _('Se registró como «%s».') % nombre if nombre else ''
        if lead.campaign_id:
            texto = ('%s %s' % (texto, _('Campaña: %s.') % lead.campaign_id.name)).strip()
        return self._crm_evento('inicio', lead.create_date, titulo, texto, lead.create_uid.name, tono='primario')

    def _crm_eventos_mensajes(self, lead, mensajes, estado, cierre):
        eventos, motivos = [], []
        cambio_vendedor = self.env.ref('adt_crm.mt_cambio_vendedor', raise_if_not_found=False)
        anotados = mensajes.filtered(lambda m: cambio_vendedor and m.subtype_id == cambio_vendedor)
        for m in mensajes:
            texto = html2plaintext(m.body or '').strip()
            autor = m.author_id.name
            if m in anotados:
                titulo, _salto, detalle = texto.partition('\n')
                eventos.append(self._crm_evento('asignacion', m.date, titulo.strip().rstrip('.'), '\n'.join(
                    x.strip() for x in detalle.splitlines() if x.strip()), autor, 'fa-user', id=m.id))
                texto = ''
            if m.mail_activity_type_id and m.message_type == 'notification':
                eventos.append(self._crm_evento_actividad(m, autor))
                texto = ''
            auto = RE_AUTOMATICO.match(texto)
            if auto:
                # El motivo acompaña al cambio de etapa, que Odoo guarda en otro mensaje.
                motivos.append({'etapa': auto.group('etapa'), 'motivo': auto.group('motivo') or '', 'fecha': m.date,
                                'autor': autor, 'id': m.id})
                texto = ''
            elif texto and estado == 'perdida' and texto.startswith(('Marcada como perdida', 'Perdida:')) \
                    and abs(m.date - cierre) < timedelta(minutes=5):
                eventos.append(self._crm_evento('perdida', m.date, _('Se perdió: %s') % (
                    lead.lost_reason.name or _('sin motivo')), texto, autor, 'fa-times', 'critico', id=m.id))
                texto = ''
            if texto:
                eventos.append(self._crm_evento_texto(m, texto, autor))
            eventos += self._crm_eventos_cambios(m, autor, motivos, anotados)
        # Avances automáticos cuyo cambio de etapa no quedó registrado.
        eventos += [self._crm_evento('etapa', x['fecha'], _('Pasó a %s') % x['etapa'], x['motivo'].capitalize(), x['autor'],
                                     'fa-flag', id=x['id']) for x in motivos if not x.get('usado')]
        return eventos

    def _crm_evento_actividad(self, m, autor):
        """Mensaje que deja Odoo al terminar una actividad: «Tipo hecho: resumen» + lo que pasó."""
        tipo = m.mail_activity_type_id
        resumen, detalle = '', []
        for el in html.fragment_fromstring(m.body or '<p/>', create_parent='div').iterchildren():
            if 'o_mail_note_title' in (el.get('class') or ''):
                break  # sigue la nota con la que se programó
            if el.tag == 'p' and not detalle:
                # Último tramo del párrafo: el resumen, si lo tenía (antes van ícono, tipo y «: »).
                tramos = [t.text_content().strip() for t in el.iter('span')]
                if ':' in tramos:
                    resumen = ' '.join(t for t in tramos[tramos.index(':') + 1:] if t)
            else:
                detalle.append(html2plaintext(etree.tostring(el, encoding='unicode')).strip())
        texto = '\n'.join(d for d in detalle if d)
        resultado = next((r for r in TONO_RESULTADO if texto == r or texto.startswith(r + ':')), '')
        if resultado:
            texto = texto[len(resultado):].lstrip(': ').strip()
        return self._crm_evento('actividad', m.date, resumen or tipo.name, texto, autor, tipo.icon or 'fa-check',
                                TONO_RESULTADO.get(resultado, ''), id=m.id, resultado=resultado,
                                detalle=tipo.name if resumen and resumen != tipo.name else '')

    def _crm_evento_texto(self, m, texto, autor):
        if m.message_type != 'comment':
            return self._crm_evento('sistema', m.date, texto, '', autor, 'fa-cog', id=m.id, menor=True)
        if texto.startswith('Identificado como '):
            return self._crm_evento('sistema', m.date, _('Se identificó al cliente'), texto, autor, 'fa-id-card-o', id=m.id)
        for clave, (icono, etiqueta) in TIPOS_NOTA.items():
            if texto.startswith(etiqueta + ':'):
                return self._crm_evento(clave, m.date, etiqueta, texto[len(etiqueta) + 1:].strip(), autor, icono, id=m.id)
        return self._crm_evento('nota', m.date, _('Nota'), texto, autor, TIPOS_NOTA['nota'][0], id=m.id)

    def _crm_eventos_cambios(self, m, autor, motivos, anotados):
        eventos, otros = [], []
        for t in m.tracking_value_ids:
            campo, antes, despues = t.field.name, t.old_value_char or '', t.new_value_char or ''
            if campo == 'stage_id' and despues and antes:
                motivo = next((x for x in motivos if x['etapa'] == despues and not x.get('usado')
                               and abs(m.date - x['fecha']) < timedelta(minutes=5)), None)
                if motivo:
                    motivo['usado'] = True
                ganada = self.env['crm.stage'].sudo().browse(t.new_value_integer).exists().is_won
                eventos.append(self._crm_evento(
                    'ganada' if ganada else 'etapa', m.date,
                    _('Oportunidad ganada') if ganada else _('Pasó a %s') % despues,
                    motivo['motivo'][:1].upper() + motivo['motivo'][1:] if motivo else '', autor,
                    'fa-trophy' if ganada else 'fa-flag', 'ok' if ganada else '', id=m.id))
            elif campo == 'user_id':
                # Ya lo cuenta la anotación de adt_crm, con el motivo (los cambios antiguos no la tienen).
                if any(abs(m.date - x.date) < timedelta(minutes=1) for x in anotados):
                    continue
                eventos.append(self._crm_evento(
                    'asignacion', m.date, _('Lo atiende %s') % despues if despues else _('Volvió a la bandeja'),
                    _('Antes: %s') % antes if antes else '', autor, 'fa-user', id=m.id))
            elif campo not in CAMPOS_CONTADOS and (antes or despues):
                otros.append({'campo': t.field_desc, 'antes': antes, 'despues': despues})
        if otros:
            eventos.append(self._crm_evento('sistema', m.date, _('Datos actualizados'), '', autor, 'fa-pencil', id=m.id,
                                            cambios=otros, menor=True))
        return eventos

    def _crm_eventos_proceso(self, lead):
        eventos = []
        for s in lead.adt_simulacion_ids:
            eventos.append(self._crm_evento(
                'simulacion', s.fecha or s.create_date, _('Simulación %s') % s.name,
                _('S/ %s a financiar en %s meses, con S/ %s de inicial.') % (
                    '{:,.2f}'.format(s.importe_financiar or 0), s.plazo_meses, '{:,.2f}'.format(s.cuota_inicial or 0)),
                s.user_id.name or s.create_uid.name))
        for x in lead.adt_expediente_ids:
            eventos.append(self._crm_evento('expediente', x.create_date, _('Se abrió su expediente'), '',
                                            x.create_uid.name, 'fa-folder-open-o'))
        return eventos

    # ------------------------------------------------------------------ tiempo por etapa

    def _crm_tiempo_etapas(self, lead, mensajes, inicio, fin, estado):
        """Días que pasó en cada etapa por la que estuvo: {clave: {'dias', 'desde'}}."""
        cambios = [(m.date, t.old_value_integer, t.new_value_integer) for m in mensajes
                   for t in m.tracking_value_ids if t.field.name == 'stage_id' and t.old_value_integer]
        tramos = [(inicio, cambios[0][1] if cambios else lead.stage_id.id)] + [(f, nueva) for f, _v, nueva in cambios]
        etapas = {e.id: e for e in self.env['crm.stage'].sudo().browse([t[1] for t in tramos]).exists()}
        res = {}
        for i, (desde, etapa_id) in enumerate(tramos):
            etapa = etapas.get(etapa_id)
            if not etapa or not etapa.adt_clave:
                continue
            hasta = tramos[i + 1][0] if i + 1 < len(tramos) else fin
            fila = res.setdefault(etapa.adt_clave, {'dias': 0, 'desde': fields.Datetime.to_string(desde)})
            fila['dias'] += 0 if etapa.is_won else dias_entre(desde, hasta)
        return res
