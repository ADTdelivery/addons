odoo.define('adt_flota_360.Indicadores', function (require) {
    'use strict';

    /**
     * Vista SAT (gerencia), con el diseño del CRM. Secciones del menú lateral:
     *
     *   Reporte placa  las papeletas del día (adt_flota_360.ReporteSat).
     *   Sin consultar  las placas que el monitor no pudo revisar cada día (adt_flota_360.ConsultasSat).
     *   Indicadores  lo necesario para decidir: deuda, riesgo de captura, nuevas, pagadas y qué pagar primero.
     *   Capturas     motos con orden de captura, agrupadas por lo que hay que hacer (adt_flota_360.CapturasSat).
     *
     * Cada sección pide sus datos la primera vez que se abre. La razón social elegida vale para todas.
     */
    var AbstractAction = require('web.AbstractAction');
    var core = require('web.core');
    var ReporteSat = require('adt_flota_360.ReporteSat');
    var CapturasSat = require('adt_flota_360.CapturasSat');
    var ConsultasSat = require('adt_flota_360.ConsultasSat');

    var u = ReporteSat.util;
    var esc = _.escape;
    var FUENTES = 'https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Manrope:wght@600;700;800&display=swap';
    // Sección: etiqueta del menú, método que la carga, dónde quedan sus datos y método que la pinta.
    var SECCIONES = {
        reporte: ['Reporte placa', '_repCargar', 'rep', '_repRender'],
        consultas: ['Sin consultar', '_repCargar', 'rep', '_conRender'],
        papeletas: ['Indicadores', '_indCargar', 'ind', '_indRender'],
        capturas: ['Capturas', '_capCargar', 'cap', '_capRender'],
    };
    var MAX_PRIMERO = 10;

    var VistaSat = AbstractAction.extend(ReporteSat.mixin, ConsultasSat.mixin, CapturasSat.mixin, {
        template: 'adt_flota_360.Indicadores',
        hasControlPanel: false,

        events: _.extend({}, ReporteSat.events, ConsultasSat.events, CapturasSat.events, {
            'click [data-tab]': '_onTab',
            'click [data-razon]': '_onRazon',
            'click [data-action="refresh"]': '_onRefresh',
            'click [data-lista]': '_onLista',
            'click [data-vehiculo]': '_onVehiculo',
            'click [data-papeleta]': '_onPapeleta',
        }),

        init: function (parent, action) {
            this._super.apply(this, arguments);
            var params = (action && action.params) || {};
            this.tab = SECCIONES[params.tab] ? params.tab : 'reporte';
            this.razon = null;   // null = todas; '' = sin razón social
            this.razones = [];   // opciones pintadas en la sección
            this.ind = null;
            this.novedades = {};  // nuevas por sección
            this._listas = [];
            this._repIniciar();
            this._conIniciar();
            this._capIniciar();
        },

        start: function () {
            if (!document.getElementById('adt_fcrm_fuentes')) {
                $('<link>', {id: 'adt_fcrm_fuentes', rel: 'stylesheet', href: FUENTES}).appendTo('head');
            }
            this._tema(true);
            this._abrirSeccion();
            this._cargarNovedades();
            return this._super.apply(this, arguments);
        },
        on_attach_callback: function () {
            this._super.apply(this, arguments);
            this._tema(true);
        },
        on_detach_callback: function () {
            this._super.apply(this, arguments);
            this._tema(false);
        },
        destroy: function () {
            this._capCerrar();
            this._tema(false);
            return this._super.apply(this, arguments);
        },

        /** La barra de Odoo toma los colores del CRM solo en esta pantalla. */
        _tema: function (activo) {
            $('body').toggleClass('adt_fcrm--tema', activo);
        },
        _ref: function (name) {
            return this.$('[data-ref="' + name + '"]');
        },

        // ------------------------------------------------------------ secciones

        /** Menú lateral: cantidad de nuevas en Reporte y Capturas, y de placas que fallaron en Sin consultar. */
        _renderMenu: function () {
            var self = this;
            this._ref('menu').html(_.map(SECCIONES, function (x, clave) {
                var n = self.novedades[clave];
                var fallas = clave === 'consultas';
                var texto = !n ? '' : (fallas ? n + ' sin consultar' : u.plural(n, 'nueva', 'nuevas'));
                return '<button type="button" class="adt_fcrm__nav" data-tab="' + clave + '"' + (self.tab === clave ? ' aria-current="page"' : '') + '>' +
                    u.svg(clave, 20) + x[0] + (n ? '<span class="adt_rep__marca' + (fallas ? ' is-fallas' : '') + '" title="' + texto + '" aria-label="' + texto + '">' + n + '</span>' : '') + '</button>';
            }).join(''));
        },
        _cargarNovedades: function () {
            var self = this;
            return this._rpc({model: 'adt.flota360', method: 'sat_novedades'}, {shadow: true}).then(function (n) {
                self.novedades = n;
                self._renderMenu();
            });
        },

        _abrirSeccion: function () {
            var s = SECCIONES[this.tab];
            this._capCerrar();
            this._renderMenu();
            this.$('.adt_fcrm__scroll').scrollTop(0);
            this._ref('seccion').removeClass('is-cargando').html('<div class="adt_fcrm__cargando">Cargando…</div>');
            return this[s[2]] ? this[s[3]]() : this[s[1]]();
        },

        /** Pide los datos de Indicadores o Capturas y los pinta si su sección sigue abierta. */
        _cargarSeccion: function (tab, metodo) {
            var self = this;
            var s = SECCIONES[tab];
            this._ref('seccion').addClass('is-cargando');
            return this._rpc({model: 'adt.flota360', method: metodo}).then(function (d) {
                self[s[2]] = d;
                if (self.tab === tab) {
                    self[s[3]]();
                }
            }).guardedCatch(function () {
                if (self.tab === tab) {
                    self._ref('seccion').removeClass('is-cargando');
                }
            });
        },

        _cabecera: function (titulo, detalle, botones) {
            return '<div class="adt_fcrm__head"><div><span class="adt_fcrm__kicker">Papeletas SAT</span><h1>' + esc(titulo) + '</h1><p>' + detalle + '</p></div>' +
                '<div class="adt_fcrm__row">' + (botones || '') +
                '<button type="button" class="adt_fcrm__btn" data-action="refresh">' + u.svg('actualizar') + 'Actualizar</button></div></div>';
        },

        _noDisponible: function (modulo) {
            this._ref('seccion').removeClass('is-cargando').html('<div class="adt_fcrm__vacio"><b>Sin datos</b>El módulo ' + modulo +
                ' no está instalado o no tienes acceso.</div>');
        },

        /** Enlace que abre en Odoo los registros detrás de una cifra. */
        _enlaceLista: function (texto, titulo, ids, modelo) {
            if (!ids.length) {
                return '';
            }
            this._listas.push({titulo: titulo, ids: ids, modelo: modelo});
            return '<button type="button" class="adt_fcrm__link" data-lista="' + (this._listas.length - 1) + '">' + esc(texto) + '</button>';
        },

        // ------------------------------------------------------------ indicadores

        _indCargar: function () {
            return this._cargarSeccion('papeletas', 'indicadores');
        },

        _indRender: function () {
            var self = this;
            var d = this.ind;
            if (!d.disponible) {
                return this._noDisponible('de papeletas SAT (adt_papeletas)');
            }
            var deRazon = function (lista) {
                return self.razon === null ? lista : _.where(lista, {razon: self.razon});
            };
            var pendientes = deRazon(d.pendientes);
            var pagadas = deRazon(d.pagadas);
            var riesgo = pendientes.filter(u.enRiesgo);
            var nuevas = _.where(pendientes, {nueva: true});
            this._listas = [];
            this.razones = u.opcionesRazon(d.razones, d.pendientes, this.razon);
            var tarjeta = function (titulo, valor, detalle, lista, clase) {
                return u.cifra(titulo, valor, detalle, lista.length ? clase : '', self._enlaceLista('Ver papeletas', titulo, _.pluck(lista, 'id'), 'adt.papeleta.sat'));
            };
            this._ref('seccion').removeClass('is-cargando').html(
                this._cabecera('Indicadores', 'Lo que se debe hoy y qué conviene pagar primero') +
                u.htmlRazones(this.razones, this.razon) +
                '<section class="adt_fcrm__kpis" aria-label="Indicadores">' +
                    tarjeta('Deuda pendiente', u.soles(u.suma(pendientes, 'monto')), u.plural(pendientes.length, 'papeleta', 'papeletas'), pendientes) +
                    tarjeta('En riesgo de captura', u.soles(u.suma(riesgo, 'monto')), u.plural(riesgo.length, 'papeleta', 'papeletas') + ' en coactiva o medida cautelar', riesgo, 'is-crit') +
                    tarjeta('Nuevas · 7 días', nuevas.length, u.soles(u.suma(nuevas, 'monto')), nuevas) +
                    tarjeta('Pagadas este mes', pagadas.length, u.soles(u.suma(pagadas, 'monto')), pagadas, 'is-ok') + '</section>' +
                '<section class="adt_fcrm__panel adt_rep__seccion"><header class="adt_fcrm__panel-head"><h2 class="adt_fcrm__h2">Qué pagar primero</h2>' +
                    '<p>Las que ya están en coactiva o con medida cautelar y, después, las más antiguas</p></header>' + this._indTabla(pendientes) + '</section>');
        },

        _indTabla: function (pendientes) {
            if (!pendientes.length) {
                return '<p class="adt_fcrm__small">No hay papeletas pendientes de pago.</p>';
            }
            return '<div class="adt_fcrm__table-wrap"><table class="adt_fcrm__table"><thead><tr><th scope="col">Placa</th><th scope="col">Cliente</th><th scope="col">Papeleta</th>' +
                '<th scope="col">Estado en el SAT</th><th scope="col" class="is-num">Días</th><th scope="col" class="is-num">Monto</th></tr></thead><tbody>' +
                pendientes.slice(0, MAX_PRIMERO).map(function (p) {
                    return '<tr><th scope="row">' + (p.vehicle_id ? '<button type="button" class="adt_rep__placa-n" data-vehiculo="' + p.vehicle_id +
                                '" title="Abrir la ficha del vehículo">' + esc(p.placa) + '</button>' : '<span class="adt_rep__placa-n">' + esc(p.placa || '—') + '</span>') + '</th>' +
                        '<td>' + esc(p.cliente || (p.vehicle_id ? 'Sin cliente' : 'Fuera de la flota')) + '</td>' +
                        '<td><button type="button" class="adt_fcrm__link" data-papeleta="' + p.id + '" data-papeleta-tipo="sat">' + esc(p.numero) + '</button>' +
                            (p.marca ? ' <span class="adt_fcrm__pill is-crit-solido" title="Apareció en el último reporte">Nueva</span>' : '') + '</td>' +
                        '<td><span class="adt_fcrm__pill is-' + (p.nivel === 'critico' ? 'crit' : 'warn') + '">' + esc(p.estado) + '</span></td>' +
                        '<td class="is-num">' + p.dias.toLocaleString('es-PE') + '</td><td class="is-monto">' + u.soles(p.monto) + '</td></tr>';
                }).join('') + '</tbody></table></div>';
        },

        // ------------------------------------------------------------ acciones

        _onTab: function (ev) {
            var tab = ev.currentTarget.getAttribute('data-tab');
            if (tab !== this.tab) {
                this.tab = tab;
                this._abrirSeccion();
            }
        },
        _onRazon: function (ev) {
            this.razon = this.razones[parseInt(ev.currentTarget.getAttribute('data-razon'), 10)].id;
            this[SECCIONES[this.tab][3]]();
        },
        _onRefresh: function () {
            this._cargarNovedades();
            if (this.tab === 'reporte' || this.tab === 'consultas') {
                return this._repCargar(this.rep && this.rep.fecha !== this.rep.ultimo ? this.rep.fecha : null);
            }
            return this[SECCIONES[this.tab][1]]();
        },
        _onLista: function (ev) {
            var l = this._listas[parseInt(ev.currentTarget.getAttribute('data-lista'), 10)];
            this.do_action({
                type: 'ir.actions.act_window', name: l.titulo, res_model: l.modelo,
                views: [[false, 'list'], [false, 'form']], domain: [['id', 'in', l.ids]], target: 'current',
            });
        },
        /** Ficha del vehículo en Flota 360 (en la pestaña Papeleta SAT, salvo desde Capturas). */
        _onVehiculo: function (ev) {
            ev.stopPropagation();
            this.do_action({
                type: 'ir.actions.client', tag: 'adt_flota_360', name: 'Flota 360',
                params: {vehicle_id: parseInt(ev.currentTarget.getAttribute('data-vehiculo'), 10), tab: this.tab === 'capturas' ? null : 'papeletas'},
            });
        },
        _onPapeleta: function (ev) {
            ev.stopPropagation();
            var sat = ev.currentTarget.getAttribute('data-papeleta-tipo') === 'sat';
            this.do_action({
                type: 'ir.actions.act_window', name: sat ? 'Papeleta SAT' : 'Papeleta', res_model: sat ? 'adt.papeleta.sat' : 'adt.papeleta',
                res_id: parseInt(ev.currentTarget.getAttribute('data-papeleta'), 10), views: [[false, 'form']], target: 'current',
            });
        },
    });

    core.action_registry.add('adt_flota_360_indicadores', VistaSat);
    return VistaSat;
});
