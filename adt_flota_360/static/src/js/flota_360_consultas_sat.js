odoo.define('adt_flota_360.ConsultasSat', function (require) {
    'use strict';

    /**
     * «Sin consultar» de la vista SAT (mezcla para adt_flota_360.Indicadores).
     *
     * Por cada día, las placas que el monitor no pudo consultar (captcha, SAT sin respuesta, corrida
     * cortada…) para buscarlas a mano, y los avisos del monitor. Comparte el día elegido y los datos con
     * «Reporte placa» (this.rep, adt_flota_360.ReporteSat).
     */
    var u = require('adt_flota_360.ReporteSat').util;
    var esc = _.escape;
    var URL_SAT = 'https://www.sat.gob.pe/VirtualSAT/principal.aspx?tri=T';

    var events = {
        'input [data-ref="con-buscar"]': '_conOnBuscar',
        'click [data-action="con-limpiar"]': '_conOnLimpiar',
        'click [data-action="con-pdf"]': '_conOnPdf',
        'click [data-copiar]': '_conOnCopiar',
    };

    var mixin = {
        _conIniciar: function () {
            this.conBusqueda = '';
        },

        _conRender: function () {
            var d = this.rep;
            var $s = this._ref('seccion').removeClass('is-cargando');
            if (!d.disponible) {
                return this._noDisponible('de papeletas SAT (adt_papeletas)');
            }
            if (!this._ref('con-lista').length) {  // armazón: la búsqueda no pierde el foco al cambiar de día
                $s.html('<div class="adt_fcrm__head" data-ref="rep-head"></div>' +
                    '<nav class="adt_rep__dias" data-ref="rep-dias" aria-label="Días anteriores"></nav>' +
                    '<div class="adt_rep__avisos" data-ref="con-avisos"></div>' +
                    '<div data-ref="con-razones"></div>' +
                    '<div class="adt_fcrm__toolbar"><h2>Placas <span data-ref="con-n"></span></h2>' +
                        '<div class="adt_fcrm__search">' + u.svg('buscar') + '<input type="search" class="adt_fcrm__input" data-ref="con-buscar" autocomplete="off" ' +
                            'aria-label="Buscar placas sin consultar" placeholder="Buscar placa o cliente"/></div></div>' +
                    '<div class="adt_rep__lista" data-ref="con-lista" aria-live="polite"></div>');
                this._ref('con-buscar').val(this.conBusqueda);
            }
            this._repRenderCabecera('Placas sin consultar', 'Las que el monitor no pudo revisar en el SAT, para buscarlas a mano', 'con-pdf', function (h) {
                return h.sin_consultar ? [h.sin_consultar + ' sin consultar', 'is-fallas'] : (h.hubo ? ['Todo consultado', ''] : ['Sin consulta', 'is-vacio']);
            });
            this._ref('con-avisos').html(this._conHtmlAvisos());
            this._conRenderCuerpo();
        },

        _conHtmlAvisos: function () {
            var c = this.rep.consulta;
            var avisos = [];
            if (c.en_curso) {
                avisos.push(['', 'El monitor está consultando: ' + c.en_curso.procesadas + ' de ' + u.plural(c.en_curso.total, 'placa', 'placas') + '. Actualiza para ver el avance.']);
            }
            if (!c.hubo) {
                avisos.push([' is-warn', c.fin ? 'Ninguna placa se consultó este día. La última consulta al SAT fue el ' + u.fechaHora(c.fin) + '.'
                    : 'Todavía no hay consultas del SAT registradas hasta esta fecha.']);
            }
            if (c.primera) {
                avisos.push(['', 'Es la primera consulta registrada: en el reporte, todas las papeletas figuran como nuevas.']);
            }
            return avisos.map(function (a) {
                return '<p class="adt_fcrm__aviso' + a[0] + '">' + esc(a[1]) + '</p>';
            }).join('') + this._conHtmlProblemas();
        },

        _conRenderCuerpo: function () {
            this.razones = u.opcionesRazon(this.rep.razones, this.rep.sin_consultar, this.razon);
            this._ref('con-razones').html(u.htmlRazones(this.razones, this.razon));
            this._ref('con-n').text('· ' + this._conFiltradas().length);
            this._ref('con-lista').html(this._conHtmlLista());
        },

        /** Cuántas fallaron y por qué; el error técnico va plegado. */
        _conHtmlProblemas: function () {
            var n = this.rep.sin_consultar.length;
            var problemas = this.rep.consulta.problemas;
            if (!n && !problemas.length) {
                return '';
            }
            return '<div class="adt_rep__problema' + (n ? '' : ' is-resuelto') + '"><div><b>' + (n
                    ? u.plural(n, 'placa no se pudo consultar', 'placas no se pudieron consultar') + ' en el SAT este día'
                    : (this.rep.consulta.hubo ? 'El monitor tuvo un problema, pero las placas de este día sí se consultaron' : 'El monitor tuvo un problema este día')) + '</b>' +
                    (n ? '<span>' + esc(this._conMotivos(this.rep.sin_consultar)) + '</span>' : '') + '</div>' +
                (problemas.length ? '<details><summary>Ver el error del monitor</summary><ul>' + problemas.map(function (p) {
                    return '<li><b>' + esc(p.name) + ' · ' + u.fechaHora(p.hora) + '</b> · ' + (p.cancelada ? 'cancelada, ' : '') + 'consultó ' + p.consultadas + ' de ' +
                        u.plural(p.total, 'placa', 'placas') + '<br/>' + esc(p.error) + '</li>';
                }).join('') + '</ul></details>' : '') + '</div>';
        },
        /** «8 · No se pudo resolver el captcha  |  2 · El SAT no respondió»: de la causa más frecuente a la menos. */
        _conMotivos: function (filas) {
            return _.sortBy(_.pairs(_.countBy(filas, 'motivo')), function (m) { return -m[1]; }).map(function (m) {
                return m[0] + ' (' + m[1] + ')';
            }).join(' · ');
        },

        /** Placas sin consultar de la empresa y la búsqueda. */
        _conFiltradas: function () {
            var self = this;
            var q = u.clave(this.conBusqueda);
            return this.rep.sin_consultar.filter(function (f) {
                return (self.razon === null || f.razon === self.razon) &&
                    (!q || u.clave(f.placa).indexOf(q) !== -1 || u.clave(f.cliente).indexOf(q) !== -1);
            });
        },

        _conHtmlLista: function () {
            var self = this;
            var filas = this._conFiltradas();
            if (!filas.length) {
                return '<section class="adt_fcrm__panel adt_rep__seccion"><h2 class="adt_fcrm__h2">Placas sin consultar</h2><p class="adt_fcrm__small">' +
                    (this.rep.sin_consultar.length ? 'Ninguna coincide con los filtros. <button type="button" class="adt_fcrm__link" data-action="con-limpiar">Quitar filtros</button>'
                        : (this.rep.consulta.hubo ? 'Todas las placas de este día se consultaron bien.' : 'No hubo consulta al SAT para este día.')) + '</p></section>';
            }
            return '<section class="adt_fcrm__panel adt_rep__seccion"><header class="adt_fcrm__panel-head"><div><h2 class="adt_fcrm__h2">Placas sin consultar ' +
                    '<span class="adt_fcrm__pill is-warn">' + filas.length + '</span></h2></div>' +
                    '<p>Búscalas a mano en el SAT. Si ya tenían papeletas, el reporte conserva las de su última consulta correcta</p></header>' +
                '<div class="adt_fcrm__row adt_rep__herramientas"><a class="adt_fcrm__btn" href="' + URL_SAT + '" target="_blank" rel="noopener noreferrer">Abrir la web del SAT</a>' +
                    '<button type="button" class="adt_fcrm__btn" data-copiar="' + esc(_.pluck(filas, 'placa').join('\n')) + '">Copiar todas las placas</button></div>' +
                '<div class="adt_fcrm__table-wrap"><table class="adt_fcrm__table adt_rep__motos adt_rep__fallidas"><thead><tr><th scope="col" style="width:22%">Placa</th>' +
                    '<th scope="col" style="width:26%">Cliente</th><th scope="col" style="width:32%">Motivo</th><th scope="col" style="width:20%">Última consulta correcta</th></tr></thead><tbody>' +
                filas.map(function (f) {
                    var razon = (_.findWhere(self.rep.razones, {id: f.razon}) || {}).name || 'Sin razón social';
                    return '<tr><th scope="row">' + (f.vehicle_id ? '<button type="button" class="adt_rep__placa-n" data-vehiculo="' + f.vehicle_id + '" title="Abrir la ficha del vehículo">' +
                                esc(f.placa) + '</button>' : '<span class="adt_rep__placa-n">' + esc(f.placa) + '</span>') +
                            '<button type="button" class="adt_fcrm__link" data-copiar="' + esc(f.placa) + '">Copiar</button></th>' +
                        '<td>' + esc(f.cliente || (f.vehicle_id ? 'Sin cliente' : 'Fuera de la flota')) + '<span class="adt_rep__sub">' + esc([razon, f.financiera].filter(Boolean).join(' · ')) + '</span></td>' +
                        '<td>' + esc(f.motivo) + (f.motivo.indexOf('No se llegó') === 0 ? '' : '<span class="adt_rep__sub">' + esc(f.mensaje) + '</span>') + '</td>' +
                        '<td>' + (f.ultima ? u.fechaHora(f.ultima) + '<span class="adt_rep__sub">' + (f.papeletas ? u.plural(f.papeletas, 'papeleta pendiente', 'papeletas pendientes') : 'Sin papeletas') + '</span>'
                            : 'Nunca') + '</td></tr>';
                }).join('') + '</tbody></table></div></section>';
        },

        // ------------------------------------------------------------ acciones

        _conOnBuscar: function (ev) {
            this.conBusqueda = ev.currentTarget.value;
            this._conRenderCuerpo();
        },
        _conOnLimpiar: function () {
            this.razon = null;
            this.conBusqueda = '';
            this._ref('con-buscar').val('');
            this._conRenderCuerpo();
        },
        /** Con un textarea y no con navigator.clipboard, que no existe si Odoo se abre por http. */
        _conOnCopiar: function (ev) {
            var $b = $(ev.currentTarget);
            var $t = $('<textarea readonly="readonly" style="position:fixed;opacity:0">').val($b.attr('data-copiar')).appendTo('body').select();
            var copiado = document.execCommand('copy');
            $t.remove();
            $b.focus();
            this.displayNotification({type: copiado ? 'success' : 'warning', message: copiado ? 'Copiado: pégalo en la web del SAT.' : 'El navegador no permitió copiar.'});
        },
        /** PDF con las placas en pantalla y una columna vacía para anotar lo encontrado a mano. */
        _conOnPdf: function () {
            this.do_action({
                type: 'ir.actions.report', report_type: 'qweb-pdf', name: 'Placas sin consultar en el SAT',
                report_name: 'adt_flota_360.report_papeletas_diario', report_file: 'adt_flota_360.report_papeletas_diario',
                data: {
                    fecha: this.rep.fecha, razon: this.razon, solo: 'sin_consultar', placas: _.pluck(this._conFiltradas(), 'placa'),
                    filtro: this.conBusqueda ? '«' + this.conBusqueda + '»' : '',
                },
            });
        },
    };

    return {mixin: mixin, events: events};
});
