# -*- coding: utf-8 -*-
"""PDF del expediente con formato propio de ADT Corporación (sin el layout de Odoo).

* El cuerpo no usa web.external_layout: las secciones (en el orden del formulario del expediente) se maquetan en
  reports/expediente_report.xml con estilos propios.
* El encabezado (solo el logo de ADT) se inyecta aquí como documento HTML independiente
  (wkhtmltopdf lo dibuja en la franja margin_top). No hay pie de página.
* Fuente Lato (incluida en el módulo web de Odoo) e imágenes van en base64:
  wkhtmltopdf no necesita resolver URLs, que es lo que suele fallar en Docker.
* Las fotos se enderezan (EXIF) y se reducen antes de insertarlas.
* Los metadatos del PDF (autor, creador, productor) son los de ADT, no Odoo.
"""
import base64
import io
import logging
import os

from markupsafe import Markup
from PIL import Image, ImageOps

from odoo import api, models
from odoo.tools import file_open

_logger = logging.getLogger(__name__)

REPORT_NAME = 'adt_expedientes.report_adt_expediente_pdf'

EMPRESA = {'nombre': 'ADT Corporación'}

_LATO = 'web/static/fonts/lato/Lato-%s-webfont.ttf'
_LOGO = 'adt_expedientes/static/img/adt_logo.png'

# Tamaño de cada imagen en la hoja: 'mitad' = media hoja por cara (documentos de identidad,
# licencia, tarjeta de propiedad); el resto, 'completa' = una hoja por imagen.
MITAD = {
    'foto_dni_frente', 'foto_dni_reverso', 'foto_ce_frente', 'foto_ce_reverso',
    'foto_pasaporte_frente', 'foto_pasaporte_reverso', 'foto_licencia', 'foto_licencia_reverso',
    'foto_tarjeta_propiedad_frente', 'foto_tarjeta_propiedad_reverso', 'foto_beneficiario_documento',
}

# Lado mayor (px) de las fotos en el PDF: nítidas impresas y sin inflar el archivo.
_MAX_PX = {'mitad': 1600, 'completa': 2200}

# Medidas (mm) para repartir las hojas de imágenes. Deben coincidir con el CSS de
# reports/expediente_report.xml. Área útil = 297 - margin_top 24 - margin_bottom 12.
_AREA = 261.0
_HOLGURA = 9.0      # margen de seguridad para que una hoja nunca se desborde
_SEC_H = 15.0       # título de sección (.sec-h + margen superior)
_FILA = 12.5        # fila de la rejilla de datos (.grid.fija)
_DATOS_GAP = 3.0    # espacio entre los datos y la primera imagen
_CAP = 10.0         # rótulo de la imagen + margen (.slot)
_MITAD_MAX = 110.0  # alto máximo del recuadro de una imagen de media hoja


def _b64_file(path):
    with file_open(path, 'rb') as f:
        return base64.b64encode(f.read()).decode()


def _fonts_css(pesos=('Lig', 'Reg', 'Bol', 'Bla')):
    """@font-face de Lato embebida. Pesos: Lig 300, Reg 400, Bol 700, Bla 900."""
    weight = {'Lig': 300, 'Reg': 400, 'Bol': 700, 'Bla': 900}
    css = []
    for p in pesos:
        try:
            data = _b64_file(_LATO % p)
        except (OSError, ValueError):
            _logger.warning('Fuente Lato %s no encontrada para el PDF del expediente.', p)
            continue
        css.append("@font-face{font-family:'ADT Lato';font-style:normal;font-weight:%d;"
                   "src:url(data:font/truetype;base64,%s) format('truetype');}" % (weight[p], data))
    return ''.join(css)


def _imagen_data_uri(valor, max_px):
    """data URI de una foto (base64 del campo Binary), enderezada y reducida.

    Si la imagen no se puede procesar se inserta tal cual (wkhtmltopdf la intentará leer).
    """
    if not valor:
        return ''
    if isinstance(valor, (bytes, bytearray)):
        valor = valor.decode('ascii')
    try:
        img = Image.open(io.BytesIO(base64.b64decode(valor)))
        img = ImageOps.exif_transpose(img)
        if img.mode in ('RGBA', 'LA', 'P'):
            fondo = Image.new('RGB', img.size, (255, 255, 255))
            img = img.convert('RGBA')
            fondo.paste(img, mask=img.getchannel('A'))
            img = fondo
        elif img.mode != 'RGB':
            img = img.convert('RGB')
        img.thumbnail((max_px, max_px), Image.LANCZOS)
        out = io.BytesIO()
        img.save(out, format='JPEG', quality=86, optimize=True, progressive=True)
        return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode('ascii')
    except Exception:  # noqa: BLE001 - una foto dañada no debe impedir el PDF
        _logger.warning('No se pudo procesar una imagen del expediente; se inserta sin procesar.', exc_info=True)
        return 'data:image/jpeg;base64,' + valor


def _sel(record, campo):
    """Etiqueta de un campo Selection (o '')."""
    if campo not in record._fields or not record[campo]:
        return ''
    return dict(record._fields[campo]._description_selection(record.env)).get(record[campo], record[campo])


class ReportAdtExpedientePdf(models.AbstractModel):
    _name = 'report.adt_expedientes.report_adt_expediente_pdf'
    _description = 'PDF del expediente'

    @api.model
    def _get_report_values(self, docids, data=None):
        docs = self.env['adt.expediente'].browse(docids)
        # Bloquea el PDF de expedientes cargados en un solo archivo (también desde el menú Imprimir).
        docs._check_pdf_generable()
        docs = docs.with_context(bin_size=False)
        return {
            'doc_ids': docids,
            'doc_model': 'adt.expediente',
            'docs': docs,
            'data': data,
            'bloques': {doc.id: self._bloques(doc) for doc in docs},
            'fonts_css': Markup(_fonts_css()),
        }

    # ------------------------------------------------------------- secciones
    @api.model
    def _secciones(self, doc):
        """Secciones del PDF en el orden del formulario del expediente.

        Cada sección: {'num', 'titulo', 'items': [(etiqueta, valor)], 'referencias': [...] | None,
        'imagenes': [(campo, etiqueta)], 'nota'}. Las secciones 1 a 7 (requisitos) siempre
        aparecen; las opcionales (fase final, documentos adicionales, beneficiario) solo si tienen datos.
        """
        partner = doc.cliente_id
        tipo_doc = _sel(partner, 'adt_doc_tipo') or 'Documento de identidad'
        direccion = ', '.join(p for p in (
            partner.street, partner.street2, partner.city, partner.state_id.name) if p) or doc.direccion_cliente or ''

        def sec(num, titulo, items=(), imagenes=(), referencias=None, nota=''):
            imagenes = [(c, e) for c, e in imagenes if c in doc._fields and doc[c]]
            return {'num': num, 'titulo': titulo, 'items': list(items), 'imagenes': imagenes,
                    'referencias': referencias, 'nota': nota}

        # Solo el documento de identidad del cliente: DNI (peruano) o CE (extranjero). Fotos
        # cargadas en el otro tipo por error no se imprimen. El pasaporte (histórico) solo
        # acompaña a un extranjero; si no se sabe el tipo, se muestra lo que haya.
        fotos_dni = [('foto_dni_frente', 'DNI - Anverso'), ('foto_dni_reverso', 'DNI - Reverso')]
        fotos_ce = [('foto_ce_frente', 'Carnet de Extranjería - Anverso'),
                    ('foto_ce_reverso', 'Carnet de Extranjería - Reverso'),
                    ('foto_pasaporte_frente', 'Pasaporte - Anverso'),
                    ('foto_pasaporte_reverso', 'Pasaporte - Reverso')]
        fotos_identidad = {'dni': fotos_dni, 'ce': fotos_ce}.get(doc.tipo_documento_identidad(),
                                                                 fotos_dni + fotos_ce)

        moto = doc.cliente_occupation_code == 'mototaxista'
        imgs_moto = [('foto_moto', 'Foto en la moto'), ('foto_soat', 'SOAT'),
                     ('foto_tarjeta_propiedad_frente', 'Tarjeta de propiedad - Frente'),
                     ('foto_tarjeta_propiedad_reverso', 'Tarjeta de propiedad - Reverso')]
        imgs_indep = [('foto_lugar_trabajo', 'Lugar de trabajo'), ('foto_lugar_negocio', 'Lugar del negocio'),
                      ('foto_boletas', 'Boletas / Contrato / Recibos'), ('foto_estado_cuenta', 'Estado de cuenta')]
        if moto:
            sec5 = sec('5', 'Documentos mototaxista', [
                ('Ganancia diaria / mensual', doc.ganancia_diaria_mensual or ''),
                ('Tiempo trabajando', doc.tiempo_trabajando or ''),
                ('Empresa asociada', doc.moto_empresa or ''),
                ('Moto propia o alquilada', _sel(doc, 'moto_propiedad')),
            ], imgs_moto + imgs_indep)
        else:
            sec5 = sec('5', 'Documentos trabajo independiente', [
                ('Ganancia diaria / mensual', doc.ganancia_diaria_mensual_no or ''),
                ('Tiempo trabajando', doc.tiempo_trabajando_no or ''),
            ], imgs_indep + imgs_moto)

        domicilio = [('Tipo de vivienda', _sel(doc, 'tipo_vivienda'))]
        if doc.tipo_vivienda == 'alquilada':
            domicilio.append(('Número del dueño / contacto', doc.propietario_contacto or ''))
        domicilio.append(('Tiempo viviendo en el lugar', doc.tiempo_viviendo or ''))

        referencias = []
        for i in range(1, 5):
            if doc['ref_%d_name' % i] or doc['ref_%d_phone' % i]:
                referencias.append({'n': i, 'nombre': doc['ref_%d_name' % i] or '',
                                    'telefono': doc['ref_%d_phone' % i] or '',
                                    'vinculo': _sel(doc, 'ref_%d_vinculo' % i)})

        secciones = [
            sec('', 'Datos del cliente', [
                ('Cliente', partner.name or ''),
                (tipo_doc, partner.document_number or ''),
                ('Nacionalidad', doc.cliente_nationality or ''),
                ('Ocupación', doc.cliente_occupation or ''),
                ('Estado civil', _sel(partner, 'marital_status')),
                ('Cantidad de hijos', _sel(partner, 'children_count')),
                ('Teléfono', partner.mobile or partner.phone or ''),
                ('Correo electrónico', partner.email or ''),
                ('Dirección', direccion),
            ]),
            sec('', 'Vehículo', [('Vehículo', _sel(doc, 'vehiculo'))]),
            sec('1', 'Documento de identidad', imagenes=fotos_identidad),
            sec('2', 'Licencia', imagenes=[('foto_licencia', 'Licencia - Anverso'),
                                           ('foto_licencia_reverso', 'Licencia - Reverso')]),
            sec('3', 'Recibo de luz o agua (últimos 2 meses)', imagenes=[('foto_recibo', 'Recibo de luz o agua')]),
            sec('4', 'Sentinel - Score / Deudas', imagenes=[
                ('foto_sentinel_1', 'Score'), ('foto_sentinel_2', 'Deudas / Servicios')]),
            sec5,
            sec('6', 'Ubicación y fachada del domicilio', domicilio, [
                ('foto_ubicacion_actual', 'Ubicación en tiempo actual'),
                ('foto_fachada_domicilio', 'Fachada de domicilio con el cliente en la puerta'),
                ('foto_contrato_alquiler', 'Contrato de alquiler'),
            ]),
            sec('7', 'Referencias', referencias=referencias,
                nota='' if referencias else 'Sin referencias registradas.'),
        ]
        for s_ in secciones:
            if s_['num'] in ('1', '2', '3', '4') and not s_['imagenes']:
                s_['nota'] = 'Documento no adjuntado.'

        fase = sec('', 'Fase final', [(k, v) for k, v in (('Placa', doc.placa or ''), ('Chasis', doc.chasis or '')) if v],
                   [('foto_entrega', 'Foto con cliente')])
        if fase['items'] or fase['imagenes']:
            secciones.append(fase)

        adicionales = [(i['field'], i['label']) for i in doc.documentos_adicionales_reporte() if i['imagen']]
        if adicionales:
            secciones.append(sec('', 'Documentos adicionales', imagenes=adicionales))

        benef = sec('', 'Beneficiario', [(k, v) for k, v in (
            ('Celular', doc.beneficiario_celular or ''),
            ('Parentesco', _sel(doc, 'beneficiario_parentesco'))) if v],
            [('foto_beneficiario_documento', 'Documento del beneficiario')])
        if benef['items'] or benef['imagenes']:
            secciones.append(benef)
        return secciones

    @api.model
    def _bloques(self, doc):
        """Reparte las secciones en bloques que se maquetan en orden.

        * 'texto': secciones sin imágenes, seguidas en la misma hoja.
        * 'hoja': una hoja de una sección con imágenes. La primera lleva el título y los datos;
          las siguientes, el título con «(continuación)». Una hoja lleva una imagen completa o
          dos de media hoja (las caras de un documento quedan juntas).
        """
        bloques, texto = [], []
        for s_ in self._secciones(doc):
            if not s_['imagenes']:
                texto.append(s_)
                continue
            if texto:
                bloques.append({'tipo': 'texto', 'secciones': texto})
                texto = []
            hojas, mitades = [], []
            for campo, etiqueta in s_['imagenes']:
                tamano = 'mitad' if campo in MITAD else 'completa'
                slot = {'etiqueta': etiqueta, 'tamano': tamano,
                        'src': _imagen_data_uri(doc[campo], _MAX_PX[tamano])}
                if tamano == 'completa':
                    if mitades:
                        hojas.append(mitades)
                        mitades = []
                    hojas.append([slot])
                else:
                    mitades.append(slot)
                    if len(mitades) == 2:
                        hojas.append(mitades)
                        mitades = []
            if mitades:
                hojas.append(mitades)
            for n, slots in enumerate(hojas):
                items = s_['items'] if n == 0 else []
                alto = _AREA - _HOLGURA - _SEC_H
                if items:
                    alto -= -(-len(items) // 2) * _FILA + _DATOS_GAP
                marco = (alto - len(slots) * _CAP) / len(slots)
                if slots[0]['tamano'] == 'mitad':
                    marco = min(marco, _MITAD_MAX)
                bloques.append({'tipo': 'hoja', 'seccion': s_, 'continuacion': n > 0, 'items': items,
                                'slots': slots, 'marco': round(marco, 1), 'img': round(marco - 6, 1)})
        if texto:
            bloques.append({'tipo': 'texto', 'secciones': texto})
        return bloques


# ---------------------------------------------------------------------- encabezado
# El PDF va a la financiera: solo el símbolo de ADT arriba; sin pie de página.
def _header_html(alto):
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8"/><style>'
        'html,body{margin:0;padding:0;}'
        'body{position:relative;width:210mm;height:%.2fmm;overflow:hidden;}'
        '.logo{position:absolute;left:16mm;top:7mm;height:9mm;}'
        '</style></head><body><img class="logo" src="data:image/png;base64,%s"/></body></html>'
    ) % (alto, _b64_file(_LOGO))


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _run_wkhtmltopdf(self, bodies, header=None, footer=None, **kwargs):
        if self.report_name == REPORT_NAME:
            pf = self.get_paperformat()
            header = _header_html(pf.margin_top)
            footer = None
            # Sin div.article Odoo pasa el body como fragmento: se envuelve en un documento
            # completo (con doctype) para que el navegador no entre en quirks mode.
            bodies = [
                b if b.lstrip()[:9].lower() == '<!doctype'
                else '<!DOCTYPE html><html><head><meta charset="utf-8"/></head><body>%s</body></html>' % b
                for b in bodies
            ]
        return super()._run_wkhtmltopdf(bodies, header=header, footer=footer, **kwargs)

    def _render_qweb_pdf(self, res_ids=None, data=None):
        pdf, tipo = super()._render_qweb_pdf(res_ids=res_ids, data=data)
        if self.report_name == REPORT_NAME and pdf and tipo == 'pdf':
            pdf = self._adt_metadatos_pdf(pdf, res_ids)
        return pdf, tipo

    def _adt_metadatos_pdf(self, pdf, res_ids):
        """Reemplaza los metadatos de Odoo por los de ADT Corporación."""
        try:
            from PyPDF2 import PdfFileReader, PdfFileWriter
            lector = PdfFileReader(io.BytesIO(pdf), strict=False)
            escritor = PdfFileWriter()
            escritor.appendPagesFromReader(lector)
            titulo = 'Expediente de evaluación crediticia'
            docs = self.env['adt.expediente'].browse(res_ids or []).exists()
            if len(docs) == 1 and docs.cliente_id:
                titulo = '%s - %s' % (titulo, docs.cliente_id.name)
            escritor.addMetadata({
                '/Title': titulo,
                '/Author': EMPRESA['nombre'],
                '/Subject': 'Expediente del solicitante para evaluación de financiamiento',
                '/Creator': EMPRESA['nombre'],
                '/Producer': EMPRESA['nombre'],
            })
            out = io.BytesIO()
            escritor.write(out)
            return out.getvalue()
        except Exception:  # noqa: BLE001 - los metadatos no deben impedir entregar el PDF
            _logger.warning('No se pudieron reescribir los metadatos del PDF del expediente.', exc_info=True)
            return pdf
