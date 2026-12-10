#-*- coding: utf-8 -*-
import requests
from odoo import http
from odoo.http import request
from werkzeug.exceptions import NotFound


def validate(data):
    if not data:
        return ""
    else:
        return data


class ResPartnerAddons(http.Controller):
    @http.route('/api/respartner/client', type='json', auth='none')
    def authenticate(self, db,login,password,credential):
        request.session.authenticate(db,login,password)
        data = request.env['res.partner']\
            .search(
            [['vat','=', credential['number_document'] ]])\
            .read(['id','name','street','l10n_latam_identification_type_id',
                   'phone','mobile','vat'])
        try:
            for value in data[0]:
                data[0][value] = validate(data[0][value])
            return data
        except:
            raise NotFound()

    @http.route('/api/respartner/register', type='json', auth='none')
    def register(self, db,login,password,client):
        # RETIRADO: los clientes se registran por el punto de entrada único
        # (/adt/v1/clientes/crear). Solo responde mientras adt.clientes.api_legacy_activa = True;
        # el modelo aplica igual las reglas de cliente (vat -> documento, tipo DNI/CE).
        activa = request.env['ir.config_parameter'].sudo().get_param('adt.clientes.api_legacy_activa', 'False')
        if str(activa).strip().lower() not in ('1', 'true', 'yes'):
            return {'message': 'Servicio retirado: use /adt/v1/clientes/crear.', 'content': False}
        request.session.authenticate(db,login,password)
        data = request.env['res.partner'].sudo().create({
            'name' : client['name'],
            'street' : client['street'],
            'l10n_latam_identification_type_id' : client['l10n_latam_identification_type_id'],
            'phone' : client['phone'],
            'mobile' : client['mobile'],
            'vat' : client['vat']
        })

        result = {
            'message' : 'Order was send successfully',
            'content' : data
        }
        return result





