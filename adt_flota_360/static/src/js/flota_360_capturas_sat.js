odoo.define('adt_flota_360.CapturasSat', function (require) {
    'use strict';

    /**
     * Capturas de la vista SAT (mezcla para adt_flota_360.Indicadores).
     *
     * Cada moto con orden de captura aparece una sola vez, en el grupo que dice qué hacer con ella
     * (lo decide el servidor: `situacion`). «Nueva» marca las que aparecieron en la última consulta. Los cuadros filtran por grupo y la fila abre el detalle.
     */
    var u = require('adt_flota_360.ReporteSat').util;
    var esc = _.escape;

    // Situación: cuadro, título del grupo, qué hacer y color.
    var SITUACIONES = {
        riesgo: ['En la calle con cliente', 'Motos con cliente: las pueden capturar en la calle', 'Avisa al cliente y coordina el pago de la deuda.', 'vencidas'],
        levantar: ['Pedir levantamiento', 'Ya se pagó, pero la orden sigue vigente', 'Pide al SAT que levante la orden con el comprobante de pago.', 'ok'],
        stock: ['En stock', 'Motos en stock con orden de captura', 'Regulariza la deuda antes de entregar la moto.', 'hoy'],
        revisar: ['Revisar placa', 'Placas que no están en la flota', 'Corrige la placa del vehículo o confirma que ya no es de la empresa.', 'hoy'],
        retenida: ['Retenidas por ADT', 'Motos que ADT ya tiene retenidas', 'Sin riesgo en la calle: paga la deuda antes de liberarlas.', 'cero'],
    };

    var MARCA_NUEVA = '<span class="adt_fcrm__pill is-crit-solido" title="Apareció en la última consulta al SAT">Nueva</span>';

    var events = {
        'click [data-cap-situacion]': '_capOnSituacion',
        'input [data-ref="cap-buscar"]': '_capOnBuscar',
        'click [data-action="cap-limpiar"]': '_capOnLimpiar',
        'click [data-action="cap-programar"]': '_capOnProgramar',
        'click tr[data-cap-fila]': '_capOnFila',
        'keydown tr[data-cap-fila]': '_capOnFilaTecla',
        'click [data-orden]': '_capOnOrden',
        'click [data-action="cap-cerrar"]': '_capCerrar',
    };

    var mixin = {
        _capIniciar: function () {
            this.cap = null;
            this.capSituacion = null;
            this.capBusqueda = '';
            this._capTecla = this._capTecla.bind(this);
        },

        _capCargar: function () {
            return this._cargarSeccion('capturas', 'capturas_sat');
        },

        _capBase: function () {
            var self = this;
            var q = u.clave(this.capBusqueda);
            return this.cap.filas.filter(function (f) {
                var v = f.vehiculo || {};
                return (self.razon === null || f.razon === self.razon) &&
                    (!q || _.some([f.placa, f.placa_original, v.cliente, v.documento, v.financiera].concat(_.pluck(f.ordenes, 'documento')), function (t) {
                        return u.clave(t).indexOf(q) !== -1;
                    }));
            });
        },

        _capRender: function () {
            var c = this.cap;
            var $s = this._ref('seccion').removeClass('is-cargando');
            if (!c.disponible) {
                return this._noDisponible('de capturas SAT (adt_captura_sat)');
            }
            this._listas = [];
            $s.html(this._cabecera('Capturas',
                    (c.ultima ? 'Última consulta al SAT: ' + u.fechaHora(c.ultima) : 'Aún no se consultan placas en el SAT') +
                        (c.levantadas.length ? ' · ' + this._enlaceLista(u.plural(c.levantadas.length, 'orden levantada', 'órdenes levantadas') + ' en 30 días',
                            'Órdenes levantadas', c.levantadas, 'adt.captura.sat') : ''),
                    '<button type="button" class="adt_fcrm__btn" data-action="cap-programar" title="Qué placas se consultan, a qué hora y qué días">' +
                        u.svg('reloj') + 'Programar consultas</button>') +
                (c.sin_consultar.length ? '<p class="adt_fcrm__aviso is-warn">' + u.plural(c.sin_consultar.length, 'vehículo nunca se consultó', 'vehículos nunca se consultaron') +
                    ' en el SAT: podrían tener orden de captura. ' + this._enlaceLista('Ver cuáles', 'Vehículos sin consultar', c.sin_consultar, 'fleet.vehicle') + '</p>' : '') +
                '<div data-ref="cap-razones"></div>' +
                '<div class="adt_fcrm__cols"><section class="adt_fcrm__kpis" aria-label="Resumen" data-ref="cap-kpis"></section>' +
                    '<section class="adt_fcrm__atender"><h2>Qué hay que hacer · toca para filtrar</h2><div data-ref="cap-cuadros"></div></section></div>' +
                '<div class="adt_fcrm__toolbar"><h2>Motos <span data-ref="cap-n"></span></h2><span data-ref="cap-filtro"></span>' +
                    '<div class="adt_fcrm__search">' + u.svg('buscar') + '<input type="search" class="adt_fcrm__input" data-ref="cap-buscar" autocomplete="off" ' +
                        'aria-label="Buscar en capturas" placeholder="Buscar placa, cliente o N° de documento"/></div></div>' +
                '<div class="adt_rep__lista" data-ref="cap-lista" aria-live="polite"></div>');
            this._ref('cap-buscar').val(this.capBusqueda);
            this._capRenderCuerpo();
        },

        _capRenderCuerpo: function () {
            var self = this;
            var base = this._capBase();
            var porSituacion = _.groupBy(base, 'situacion');
            var nuevas = _.where(base, {nueva: true});
            var visibles = this.capSituacion === 'nueva' ? nuevas : (this.capSituacion ? porSituacion[this.capSituacion] || [] : base);
            var cuadro = function (clave, n, texto, color) {
                return '<button type="button" class="adt_fcrm__tile is-' + (n ? color : 'cero') + '" data-cap-situacion="' + clave + '" aria-pressed="' +
                    (self.capSituacion === clave) + '"><b>' + n + '</b><span>' + texto + '</span></button>';
            };
            this.razones = u.opcionesRazon(this.cap.razones, this.cap.filas, this.razon);
            this._ref('cap-razones').html(u.htmlRazones(this.razones, this.razon));
            this._ref('cap-kpis').html(
                u.cifra('Motos con orden de captura', base.length, u.plural(_.flatten(_.pluck(base, 'ordenes'), true).length, 'orden vigente', 'órdenes vigentes'), base.length ? 'is-crit' : '') +
                u.cifra('Deuda en captura', u.soles(u.suma(base, 'monto')), 'según el SAT'));
            this._ref('cap-cuadros').html(cuadro('nueva', nuevas.length, 'Nuevas capturas', 'vencidas') + _.map(SITUACIONES, function (s, clave) {
                return cuadro(clave, (porSituacion[clave] || []).length, s[0], s[3]);
            }).join(''));
            this._ref('cap-filtro').html(this.capSituacion ? '<button type="button" class="adt_fcrm__filtro" title="Quitar filtro" data-cap-situacion="' + this.capSituacion + '">' +
                (this.capSituacion === 'nueva' ? 'Nuevas capturas' : SITUACIONES[this.capSituacion][0]) + u.svg('cerrar', 14, 2.4) + '</button>' : '');
            this._ref('cap-n').text('· ' + visibles.length);

            var grupos = _.map(SITUACIONES, function (s, clave) {
                var filas = _.where(visibles, {situacion: clave});
                return filas.length ? self._capHtmlGrupo(s, filas) : '';
            }).join('');
            var filtrado = this.capSituacion || this.capBusqueda || this.razon !== null;
            this._ref('cap-lista').html(grupos || '<div class="adt_fcrm__panel"><div class="adt_fcrm__vacio">' + (filtrado
                ? '<b>Sin resultados</b>Ninguna moto coincide con los filtros. <button type="button" class="adt_fcrm__link" data-action="cap-limpiar">Quitar filtros</button>'
                : '<b>Ninguna moto con orden de captura</b>Cuando el SAT publique una, aparecerá aquí con lo que hay que hacer.') + '</div></div>');
        },

        _capHtmlGrupo: function (s, filas) {
            var self = this;
            return '<section class="adt_fcrm__panel adt_rep__seccion"><header class="adt_fcrm__panel-head"><div><h2 class="adt_fcrm__h2">' + s[1] +
                    ' <span class="adt_fcrm__pill">' + filas.length + '</span></h2><b class="adt_rep__monto">' + u.soles(u.suma(filas, 'monto')) + '</b></div></header>' +
                '<p class="adt_rep__paso">' + s[2] + '</p>' +
                '<div class="adt_fcrm__table-wrap"><table class="adt_fcrm__table adt_rep__motos"><thead><tr><th scope="col" style="width:20%">Moto</th><th scope="col" style="width:27%">Cliente</th>' +
                    '<th scope="col" style="width:20%">Motivo</th><th scope="col" class="is-num" style="width:8%">Días</th><th scope="col" style="width:12%">Seguimiento</th>' +
                    '<th scope="col" class="is-num" style="width:13%">Monto</th></tr></thead><tbody>' +
                filas.map(function (f) { return self._capHtmlFila(f); }).join('') + '</tbody></table></div></section>';
        },

        _capHtmlFila: function (f) {
            var v = f.vehiculo;
            var sub = function (t) { return t ? '<span class="adt_rep__sub">' + esc(t) + '</span>' : ''; };
            return '<tr data-cap-fila="' + this.cap.filas.indexOf(f) + '" tabindex="0" title="Ver el detalle"><th scope="row"><b class="adt_rep__placa-n">' + esc(f.placa) + '</b>' +
                    (f.nueva ? MARCA_NUEVA : '') + sub([v && v.nombre, f.placa_original && 'antes ' + f.placa_original].filter(Boolean).join(' · ')) + '</th>' +
                '<td>' + esc(v ? v.cliente || 'Sin cliente' : '—') + sub(v && [v.telefono, v.razon_social].filter(Boolean).join(' · ')) + '</td>' +
                '<td>' + esc(_.uniq(_.compact(_.pluck(f.ordenes, 'concepto'))).join(', ') || 'Sin concepto') + sub(u.plural(f.ordenes.length, 'orden', 'órdenes')) + '</td>' +
                '<td class="is-num">' + f.dias + '</td><td>' + this._capGestion(f.ordenes) + '</td><td class="is-monto">' + u.soles(f.monto) + '</td></tr>';
        },

        _capGestion: function (ordenes) {
            if (_.some(ordenes, function (o) { return o.gestion === 'nueva'; })) {
                return '<span class="adt_fcrm__pill is-warn">Sin atender</span>';
            }
            var quien = _.uniq(_.compact(_.pluck(ordenes, 'responsable'))).join(', ');
            return '<span class="adt_fcrm__pill is-azul" title="' + esc(quien) + '">' +
                (_.every(ordenes, function (o) { return o.gestion === 'resuelta'; }) ? 'Resuelta' : 'En gestión') + '</span>';
        },

        // ------------------------------------------------------------ detalle

        _capHtmlMoto: function (titulo, placa, v) {
            var dato = function (k, valor) { return valor ? '<dt>' + k + '</dt><dd>' + esc(valor) + '</dd>' : ''; };
            return '<section class="adt_fcrm__panel"><header class="adt_fcrm__row"><h2 class="adt_fcrm__h2">' + titulo + '</h2>' +
                (v ? '<button type="button" class="adt_fcrm__link" data-vehiculo="' + v.id + '">Abrir ficha del vehículo</button>' : '') + '</header>' +
                (v ? '<dl class="adt_rep__datos">' + dato('Placa', v.placa || placa) + dato('Moto', [v.nombre, v.anio, v.color].filter(Boolean).join(' · ')) +
                        dato('Cliente', v.cliente || 'Sin cliente') + dato('Documento', v.documento) + dato('Teléfono', v.telefono) +
                        dato('Empresa', v.razon_social) + dato('Financiera', v.financiera) + '</dl>'
                    : '<p class="adt_fcrm__small">La placa ' + esc(placa) + ' no está en la flota.</p>') + '</section>';
        },

        _capHtmlPapeleta: function (p) {
            return p ? 'Papeleta <button type="button" class="adt_fcrm__link" data-papeleta="' + p.id + '" data-papeleta-tipo="' + p.tipo + '">' + esc(p.numero) + '</button> · ' +
                esc([p.estado, p.deuda && u.soles(p.deuda)].filter(Boolean).join(' · ')) : 'Sin papeleta relacionada';
        },

        _capHtmlDetalle: function (f) {
            var self = this;
            var s = SITUACIONES[f.situacion];
            var notas = f.hallazgos.filter(function (h) { return h.nivel !== 'info' && !h.situacion; });
            return '<div class="adt_fcrm__drawer-backdrop" data-action="cap-cerrar"></div>' +
                '<aside class="adt_fcrm__drawer adt_rep__detalle" role="dialog" aria-modal="true" aria-label="Detalle de la captura">' +
                '<header class="adt_fcrm__ficha-head"><div class="adt_fcrm__ficha-id"><div class="adt_fcrm__ficha-nombre"><div><h1>' + esc(f.placa) + '</h1>' + (f.nueva ? MARCA_NUEVA : '') + this._capGestion(f.ordenes) + '</div>' +
                    '<span>' + u.plural(f.ordenes.length, 'orden', 'órdenes') + ' · ' + u.soles(f.monto) + ' · ' + u.plural(f.dias, 'día', 'días') + '</span></div>' +
                    '<button type="button" class="adt_fcrm__icon-btn" data-action="cap-cerrar" aria-label="Cerrar" title="Cerrar (Esc)">' + u.svg('cerrar', 20) + '</button></div></header>' +
                '<div class="adt_rep__detalle-cuerpo">' +
                    '<div class="adt_fcrm__proxima"><div><small>Qué hacer</small><b>' + s[2] + '</b></div></div>' +
                    (notas.length ? '<section class="adt_fcrm__panel"><h2 class="adt_fcrm__h2">Para tener en cuenta</h2><ul class="adt_rep__notas">' + notas.map(function (h) {
                        return '<li class="is-' + h.nivel + '">' + esc(h.texto) + '</li>';
                    }).join('') + '</ul></section>' : '') +
                    this._capHtmlMoto(f.placa_original ? 'Placa actual' : 'Vehículo', f.placa, f.vehiculo_actual) +
                    (f.placa_original ? this._capHtmlMoto('Placa original', f.placa_original, f.vehiculo_original) : '') +
                    '<section class="adt_fcrm__panel"><h2 class="adt_fcrm__h2">Órdenes del SAT</h2><ul>' + f.ordenes.map(function (o) {
                        return '<li class="adt_rep__orden"><div><button type="button" class="adt_fcrm__link" data-orden="' + o.id + '" title="Abrir para registrar el seguimiento">' +
                            esc(o.documento) + '</button>' + (o.nueva && f.ordenes.length > 1 ? MARCA_NUEVA : '') + '<b>' + u.soles(o.monto) + '</b></div>' +
                            '<span class="adt_fcrm__small">' + esc([o.concepto, o.anio, o.detectada && 'detectada el ' + u.fechaHora(o.detectada)].filter(Boolean).join(' · ')) + '</span>' +
                            '<span class="adt_fcrm__small">' + self._capHtmlPapeleta(o.papeleta) + '</span>' +
                            (o.responsable ? '<span class="adt_fcrm__small">Responsable: ' + esc(o.responsable) + '</span>' : '') + '</li>';
                    }).join('') + '</ul></section></div></aside>';
        },

        _capOnFila: function (ev) {
            var f = this.cap.filas[parseInt(ev.currentTarget.getAttribute('data-cap-fila'), 10)];
            this._ref('detalle').addClass('is-open').html(this._capHtmlDetalle(f)).find('.adt_fcrm__icon-btn').focus();
            document.addEventListener('keydown', this._capTecla);
        },
        _capOnFilaTecla: function (ev) {
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                this._capOnFila(ev);
            }
        },
        _capCerrar: function () {
            document.removeEventListener('keydown', this._capTecla);
            if (this.$el) {
                this._ref('detalle').removeClass('is-open').empty();
            }
        },
        _capTecla: function (ev) {
            if (ev.key === 'Escape') {
                this._capCerrar();
            }
        },

        // ------------------------------------------------------------ acciones

        _capOnSituacion: function (ev) {
            var s = ev.currentTarget.getAttribute('data-cap-situacion');
            this.capSituacion = this.capSituacion === s ? null : s;
            this._capRenderCuerpo();
        },
        _capOnBuscar: function (ev) {
            this.capBusqueda = ev.currentTarget.value;
            this._capRenderCuerpo();
        },
        _capOnLimpiar: function () {
            this.razon = null;
            this.capSituacion = null;
            this.capBusqueda = '';
            this._ref('cap-buscar').val('');
            this._capRenderCuerpo();
        },
        _capOnProgramar: function () {
            this.do_action('adt_captura_sat.action_adt_captura_sat_programa');
        },
        _capOnOrden: function (ev) {
            this.do_action({
                type: 'ir.actions.act_window', name: 'Orden de captura SAT', res_model: 'adt.captura.sat',
                res_id: parseInt(ev.currentTarget.getAttribute('data-orden'), 10), views: [[false, 'form']], target: 'current',
            });
        },
    };

    return {mixin: mixin, events: events};
});
