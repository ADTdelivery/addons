odoo.define('adt_flota_360.Planilla', function (require) {
    'use strict';

    /**
     * Planilla de pagos en dos bloques (sueldo fijo; básico y comisiones).
     *
     * «Planilla»: siempre abre el periodo de hoy (se crea solo) y se navega con ‹ ›. Días,
     * sueldo y comisión se escriben en la fila (Enter baja a la siguiente); los descuentos se
     * abren con un clic en su celda. Se paga fila por fila o a todos con la barra inferior; lo
     * pagado queda fijo y se puede deshacer.
     *
     * «Adelantos y préstamos»: dinero entregado antes del sueldo. Se elige el trabajador, el
     * monto, desde qué periodo se descuenta y en cuántas partes (1 = adelanto).
     *
     * «Trabajadores»: alta y edición en línea. «Reportes»: pagos por periodo, descuentos por
     * concepto y por trabajador, acumulados.
     *
     * Toda la lógica está en el servidor (models/planilla.py); cada cambio devuelve la planilla.
     */
    var AbstractAction = require('web.AbstractAction');
    var core = require('web.core');
    var Dialog = require('web.Dialog');

    var esc = _.escape;

    var FRECUENCIA = {semanal: 'Semanal', quincenal: 'Quincenal', mensual: 'Mensual'};
    var UNIDAD = {semanal: ['semana', 'semanas'], quincenal: ['quincena', 'quincenas'], mensual: ['mes', 'meses']};
    var BLOQUE = {fijo: 'Sueldo fijo', comision: 'Básico y comisiones'};
    var ESTADO = {
        borrador: {texto: 'Por pagar', tono: 'atencion', icono: 'fa-clock-o'},
        cerrada: {texto: 'Pago parcial', tono: 'atencion', icono: 'fa-adjust'},
        pagada: {texto: 'Pagada', tono: 'ok', icono: 'fa-check-circle'},
    };
    var ENTREGA = {
        activo: {texto: 'Por descontar', tono: 'atencion', icono: 'fa-clock-o'},
        pausado: {texto: 'Pausado', tono: 'neutral', icono: 'fa-pause-circle'},
        terminado: {texto: 'Descontado', tono: 'ok', icono: 'fa-check-circle'},
    };
    var CONCEPTO = {
        adelanto: {texto: 'Adelanto', icono: 'fa-money'},
        prestamo: {texto: 'Préstamo', icono: 'fa-handshake-o'},
        falta: {texto: 'Faltas', icono: 'fa-calendar-times-o'},
        otro: {texto: 'Otro', icono: 'fa-tag'},
    };

    // ------------------------------------------------------------ utilidades

    function num(n) {
        return (n || 0).toLocaleString('es-PE', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    }

    function soles(n) {
        return 'S/ ' + num(n);
    }

    function guion(n) {
        return Math.abs(n || 0) < 0.005 ? '—' : num(n);
    }

    function fecha(f) {
        return f ? moment(f, 'YYYY-MM-DD').format('DD/MM/YYYY') : '';
    }

    var MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];

    /** «Diciembre 2026» sin depender del idioma del usuario. */
    function nombreMes(f) {
        var m = moment(f, 'YYYY-MM-DD');
        var t = MESES[m.month()] + ' ' + m.year();
        return t.charAt(0).toUpperCase() + t.slice(1);
    }

    function plural(n, unidad) {
        return n + ' ' + (n === 1 ? unidad[0] : unidad[1]);
    }

    function mensajeError(err, porDefecto) {
        if (err && err.event && err.event.preventDefault) {
            err.event.preventDefault();
        }
        var m = err && err.message;
        return (m && m.data && m.data.message) || (typeof m === 'string' ? m : '') || porDefecto;
    }

    function csvCelda(v) {
        var s = v === null || v === undefined ? '' : String(v);
        return /[";\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    }

    function csvNum(n) {
        return (n || 0).toFixed(2);
    }

    function descargar(nombre, filas) {
        var contenido = filas.map(function (f) { return f.map(csvCelda).join(';'); }).join('\n');
        var blob = new Blob(['﻿' + contenido], {type: 'text/csv;charset=utf-8'});
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = nombre;
        document.body.appendChild(a);
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
    }

    function badge(def, texto) {
        return '<span class="adt_pla__badge is-' + def.tono + '"><i class="fa ' + def.icono + '" aria-hidden="true"></i> ' +
            esc(texto || def.texto) + '</span>';
    }

    function icono(nombre) {
        return '<i class="fa ' + nombre + '" aria-hidden="true"></i>';
    }

    function card(titulo, cuerpo, extra) {
        return '<section class="adt_cart__card adt_pla__card"><header><h2>' + titulo + '</h2>' + (extra || '') + '</header>' + cuerpo + '</section>';
    }

    function linea(texto, valor, clase) {
        return '<div class="adt_cart__line ' + (clase || '') + '"><span>' + texto + '</span><b>' + valor + '</b></div>';
    }

    function inputNum(attrs, valor, paso) {
        return '<input type="number" class="adt_pla__in" min="0" step="' + (paso || '0.01') + '" inputmode="decimal" ' +
            attrs + ' value="' + esc(valor) + '"/>';
    }

    function copiar(texto) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
            return navigator.clipboard.writeText(texto);
        }
        var ta = document.createElement('textarea');
        ta.value = texto;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        ta.remove();
        return Promise.resolve();
    }

    // ------------------------------------------------------------ acción

    var Planilla = AbstractAction.extend({
        template: 'adt_flota_360.Planilla',
        hasControlPanel: false,

        events: {
            'click [data-vista]': '_onVista',
            // Planilla
            'click [data-frec]': '_onFrecuencia',
            'click [data-ir]': '_onIr',
            'change [data-ref="dias-periodo"]': '_onDiasPeriodo',
            'change [data-ref="nota"]': '_onNota',
            'change .adt_pla__in[data-linea]': '_onCampo',
            'keydown .adt_pla__in[data-linea]': '_onCampoTecla',
            'focus .adt_pla__in': '_onFocoInput',
            'click [data-desc]': '_onDescuentos',
            'click [data-pagar]': '_onPagarFila',
            'click [data-deshacer]': '_onDeshacer',
            'click [data-action="pagar-todo"]': '_onPagarTodo',
            'click [data-action="pdf"]': '_onPdf',
            'click [data-action="copiar"]': '_onCopiar',
            'click [data-action="csv"]': '_onCsvPlanilla',
            // Trabajadores
            'click [data-action="agregar-trabajador"]': '_onAgregarTrabajador',
            'keydown [data-ref="nuevo-trabajador"] input': '_onNuevoTrabajadorTecla',
            'change [data-trab]': '_onTrabajadorCampo',
            'click [data-action="ver-archivados"]': '_onVerArchivados',
            // Adelantos y préstamos
            'change [data-ref="nueva-entrega"] [name="trabajador_id"]': '_onEntregaTrabajador',
            'click [data-cuando]': '_onEntregaCuando',
            'click [data-partes]': '_onEntregaPartes',
            'input [data-ref="nueva-entrega"] input': '_renderEntregaPreview',
            'keydown [data-ref="nueva-entrega"] input': '_onEntregaTecla',
            'click [data-action="registrar-entrega"]': '_onRegistrarEntrega',
            'click [data-ent-accion]': '_onEntregaAccion',
            'click [data-ent-ver]': '_onEntregaVer',
            'click [data-action="ver-descontados"]': '_onVerDescontados',
            // Reportes
            'change [data-ref="desde"], [data-ref="hasta"]': '_onRangoReporte',
            'click [data-mes]': '_onMesReporte',
            'click [data-ir-mes]': '_onIrMesReporte',
            'click [data-action="rango-libre"]': '_onRangoLibre',
            'click [data-rfrec]': '_onFrecReporte',
            'click [data-abrir-planilla]': '_onAbrirPlanilla',
            'click [data-rtrab]': '_onReporteTrabajador',
            'click [data-action="csv-reporte"]': '_onCsvReporte',
        },

        init: function (parent, action) {
            this._super.apply(this, arguments);
            var params = (action && action.params) || {};
            this.vista = params.vista || 'periodo';
            this.inicio = null;
            this.frec = null;
            this.fechaPeriodo = null;
            this.planilla = null;
            this.trabajadores = null;
            this.verArchivados = false;
            this.entregas = null;
            this.entregaAbierta = null;
            this.verDescontados = false;
            this.form = {trabajador_id: '', cuando: 0, partes: 1};
            this.reporte = null;
            this.reporteTrab = null;
            // Por defecto el mes actual completo (siempre hay un reporte sin tocar filtros).
            this.filtro = {frecuencia: ''};
            this._ponerMes(moment());
        },

        start: function () {
            var self = this;
            return this._super.apply(this, arguments).then(function () {
                return self._rpcPl('pl_inicio');
            }).then(function (inicio) {
                self.inicio = inicio;
                var conGente = _.find(inicio.frecuencias, function (f) { return f.trabajadores; });
                self.frec = conGente ? conGente.k : 'semanal';
                if (!conGente && self.vista === 'periodo') {
                    self.vista = 'trabajadores';
                }
                return self._mostrar(self.vista);
            });
        },

        _ref: function (name) {
            return this.$('[data-ref="' + name + '"]');
        },

        _rpcPl: function (method, kwargs) {
            return this._rpc({model: 'adt.flota360', method: method, args: [], kwargs: kwargs || {}});
        },

        _avisar: function (msg, tipo) {
            this.displayNotification({type: tipo || 'info', message: msg, sticky: false});
        },

        _falla: function (porDefecto) {
            var self = this;
            return function (err) {
                self._avisar(mensajeError(err, porDefecto || 'No se pudo guardar.'), 'danger');
            };
        },

        _cargando: function (texto) {
            return '<div class="adt_pla__vacio">' + icono('fa-circle-o-notch fa-spin') + ' ' + esc(texto) + '</div>';
        },

        _frecuencia: function (k) {
            return _.findWhere(this.inicio.frecuencias, {k: k});
        },

        // ------------------------------------------------------------ navegación

        _onVista: function (ev) {
            this._mostrar(ev.currentTarget.getAttribute('data-vista'));
        },

        _mostrar: function (vista) {
            var self = this;
            this.vista = vista;
            this.$('.adt_pla__nav [data-vista]').each(function () {
                var activo = this.getAttribute('data-vista') === vista;
                $(this).toggleClass('is-active', activo).attr('aria-current', activo ? 'page' : null);
            });
            this._ref('scroll').scrollTop(0);
            var main = this._ref('main');
            if (vista === 'trabajadores') {
                main.html(this._cargando('Cargando trabajadores…'));
                return this._rpcPl('pl_trabajadores').then(function (t) {
                    self.trabajadores = t;
                    self._renderTrabajadores();
                });
            }
            if (vista === 'adelantos') {
                main.html(this._cargando('Cargando adelantos y préstamos…'));
                return Promise.all([this._rpcPl('pl_entregas'), this._rpcPl('pl_trabajadores'), this._rpcPl('pl_inicio')]).then(function (r) {
                    self.entregas = r[0];
                    self.trabajadores = r[1];
                    self.inicio = r[2];
                    self._renderAdelantos();
                });
            }
            if (vista === 'reportes') {
                return this._cargarReporte(true);
            }
            return this._abrirPeriodo(this.fechaPeriodo);
        },

        // ------------------------------------------------------------ planilla: periodo

        _abrirPeriodo: function (fechaPeriodo) {
            var self = this;
            if (!this.planilla) {
                this._ref('main').html(this._cargando('Abriendo planilla…'));
            }
            return this._rpcPl('pl_periodo', {frecuencia: this.frec, fecha: fechaPeriodo || null}).then(function (p) {
                self.planilla = p;
                self.fechaPeriodo = p.inicio;
                self._renderPeriodo();
            }, this._falla('No se pudo abrir la planilla.'));
        },

        _onFrecuencia: function (ev) {
            this.frec = ev.currentTarget.getAttribute('data-frec');
            this.fechaPeriodo = null;
            this._abrirPeriodo(null);
        },

        _onIr: function (ev) {
            var destino = ev.currentTarget.getAttribute('data-ir');
            var f = destino === 'hoy' ? null : (this.planilla[destino] || destino);
            this._abrirPeriodo(f);
        },

        _renderPeriodo: function () {
            var p = this.planilla;
            var self = this;
            var frecs = _.filter(this.inicio.frecuencias, function (f) { return f.trabajadores || f.k === self.frec; });
            var pagadas = p.indicadores.pagados;
            var estadoTxt = p.estado === 'cerrada' ? 'Pago parcial · ' + pagadas + ' de ' + p.indicadores.trabajadores : null;
            var momento = {actual: 'Periodo actual', futuro: 'Periodo futuro', pasado: 'Periodo anterior'}[p.momento];

            var html = '<section class="adt_pla__per">';
            if (frecs.length > 1) {
                html += '<div class="adt_pla__seg adt_pla__frec-tabs" role="tablist">' + frecs.map(function (f) {
                    var on = f.k === self.frec;
                    return '<button type="button" role="tab" aria-selected="' + on + '" class="' + (on ? 'is-active' : '') + '" data-frec="' + f.k + '">' +
                        esc(f.texto) + ' <small>' + f.trabajadores + '</small></button>';
                }).join('') + '</div>';
            }
            html += '<div class="adt_pla__per-nav">' +
                '<button type="button" class="adt_pla__flecha" data-ir="anterior" title="Periodo anterior" aria-label="Periodo anterior">' + icono('fa-chevron-left') + '</button>' +
                '<div class="adt_pla__per-tit"><h2>' + esc(p.nombre) + '</h2>' +
                '<p>' + esc(momento) + ' · ' + fecha(p.inicio) + ' al ' + fecha(p.fin) + ' · ' + badge(ESTADO[p.estado], estadoTxt) + '</p></div>' +
                '<button type="button" class="adt_pla__flecha" data-ir="siguiente" title="Periodo siguiente" aria-label="Periodo siguiente">' + icono('fa-chevron-right') + '</button>' +
                (p.momento === 'actual' ? '' : '<button type="button" class="adt_cart__btn adt_cart__btn--ghost" data-ir="hoy">' + icono('fa-dot-circle-o') + ' Ir al periodo actual</button>') +
                '</div>' +
                '<div class="adt_cart__actions">' +
                '<button type="button" class="adt_cart__btn adt_cart__btn--ghost" data-action="pdf">' + icono('fa-file-pdf-o') + ' PDF</button>' +
                '<button type="button" class="adt_cart__btn adt_cart__btn--ghost" data-action="csv">' + icono('fa-file-excel-o') + ' Excel</button>' +
                '<button type="button" class="adt_cart__btn adt_cart__btn--ghost" data-action="copiar">' + icono('fa-clipboard') + ' Copiar resumen</button>' +
                '</div></section>';

            if (p.atrasadas.length) {
                html += '<div class="adt_cart__note adt_cart__note--warn adt_pla__atrasadas">' + icono('fa-exclamation-circle') + ' Falta pagar: ' +
                    p.atrasadas.map(function (a) {
                        return '<button type="button" class="adt_pla__link" data-ir="' + a.inicio + '">' + esc(a.nombre) + ' (' + soles(a.pendiente) + ')</button>';
                    }).join(' · ') + '</div>';
            }
            if (!p.lineas.length) {
                html += '<div class="adt_pla__vacio">' + icono('fa-users') + ' No hay trabajadores con pago ' + esc(p.frecuencia_txt.toLowerCase()) + '. ' +
                    '<button type="button" class="adt_pla__link" data-vista="trabajadores">Agrégalos aquí</button></div>';
                this._ref('main').html(html);
                return;
            }
            if (!pagadas) {
                html += '<p class="adt_pla__tip">' + icono('fa-lightbulb-o') + ' Ajusta lo que cambió esta vez: días trabajados, comisiones o descuentos (Enter baja a la siguiente fila). ' +
                    'Los adelantos registrados ya aparecen descontados. Al final paga a todos con el botón de abajo, o uno por uno.' +
                    ' <label class="adt_pla__dias">· Días del periodo ' + inputNum('data-ref="dias-periodo" max="31"', p.dias_periodo, '1') + '</label></p>';
            }
            html += card('1. Personal con sueldo fijo', this._htmlBloque('fijo'));
            html += card('2. Personal con sueldo básico y comisiones', this._htmlBloque('comision'));
            html += '<div data-ref="resumen">' + this._htmlResumen() + '</div>';
            html += card('Nota', '<textarea class="adt_pla__nota" data-ref="nota" rows="2" placeholder="Opcional: algo que deba constar en la planilla">' + esc(p.nota) + '</textarea>');
            html += '<div class="adt_pla__paybar" data-ref="paybar">' + this._htmlPaybar() + '</div>';
            this._ref('main').html(html);
        },

        _htmlPaybar: function () {
            var p = this.planilla;
            var pend = p.indicadores.trabajadores - p.indicadores.pagados;
            if (!pend) {
                return '<div class="adt_pla__paybar-txt is-ok">' + icono('fa-check-circle') + ' <b>Planilla pagada</b> · ' + soles(p.totales.pagado) + ' a ' +
                    p.indicadores.trabajadores + ' trabajadores</div>';
            }
            return '<div class="adt_pla__paybar-txt"><span>Por pagar</span><b>' + soles(p.totales.pendiente) + '</b>' +
                '<small>' + pend + ' de ' + p.indicadores.trabajadores + ' trabajadores' + (p.indicadores.pagados ? ' · ya pagado ' + soles(p.totales.pagado) : '') + '</small></div>' +
                '<button type="button" class="adt_cart__btn adt_pla__btn-lg" data-action="pagar-todo">' + icono('fa-check') +
                (p.indicadores.pagados ? ' Pagar a los ' + pend + ' pendientes' : ' Pagar a todos') + '</button>';
        },

        _lineasBloque: function (bloque) {
            return _.where(this.planilla.lineas, {bloque: bloque});
        },

        _htmlBloque: function (bloque) {
            var self = this;
            var p = this.planilla;
            var com = bloque === 'comision';
            var lineas = this._lineasBloque(bloque);
            if (!lineas.length) {
                return '<p class="adt_cart__muted adt_pla__sin">Sin trabajadores en este bloque.</p>';
            }
            var cab = '<tr><th class="adt_pla__n">N.º</th><th>Nombre</th><th class="num">Días</th>' +
                (com ? '<th class="num">Básico</th><th class="num">Comisión</th>' : '<th class="num">Sueldo</th>') +
                '<th class="num">Descuentos</th><th class="num">Total a pagar</th><th class="adt_pla__pago">Pago</th></tr>';
            var filas = lineas.map(function (l, i) {
                var libre = !l.pagado;
                var dias = libre
                    ? inputNum('data-linea="' + l.id + '" data-campo="dias" max="' + p.dias_periodo + '" aria-label="Días trabajados de ' + esc(l.nombre) + '"', l.dias, '1')
                    : '<span>' + l.dias + '</span>';
                var celda = function (campo, valor, etiqueta) {
                    return '<td class="num">' + (libre
                        ? inputNum('data-linea="' + l.id + '" data-campo="' + campo + '" aria-label="' + etiqueta + ' de ' + esc(l.nombre) + '"', valor || '')
                        : guion(valor)) + '</td>';
                };
                var pago = l.pagado
                    ? '<span class="adt_pla__pagado">' + icono('fa-check-circle') + ' ' + fecha(l.fecha_pago) + '</span> ' +
                      '<button type="button" class="adt_pla__link adt_pla__deshacer" data-deshacer="' + l.id + '" title="Deshacer el pago">deshacer</button>'
                    : '<button type="button" class="adt_cart__btn adt_cart__btn--ghost adt_pla__btn-sm" data-pagar="' + l.id + '">' + icono('fa-check') + ' Pagar</button>';
                return '<tr data-row="' + l.id + '" class="' + (l.total < -0.004 ? 'is-neg ' : '') + (l.pagado ? 'is-pagado' : '') + '">' +
                    '<td class="adt_pla__n">' + (i + 1) + '</td><td class="adt_pla__nombre">' + esc(l.nombre) + '</td>' +
                    '<td class="num adt_pla__dcell">' + dias + '<small data-cell="faltas">' + self._htmlFaltas(l) + '</small></td>' +
                    celda('monto_base', l.monto_base, com ? 'Básico' : 'Sueldo') +
                    (com ? celda('comision', l.comision, 'Comisión') : '') +
                    '<td class="num" data-cell="desc">' + self._htmlCeldaDesc(l) + '</td>' +
                    '<td class="num adt_pla__total" data-cell="total">' + self._htmlTotal(l) + '</td>' +
                    '<td class="adt_pla__pago">' + pago + '</td></tr>';
            }).join('');
            return '<div class="adt_cart__tablewrap adt_pla__tablewrap"><table class="adt_cart__table adt_pla__table">' +
                '<thead>' + cab + '</thead><tbody>' + filas + '</tbody>' +
                '<tfoot data-foot="' + bloque + '">' + this._htmlPie(bloque) + '</tfoot></table></div>';
        },

        _htmlFaltas: function (l) {
            if (!l.faltas) { return ''; }
            return ' <span class="adt_pla__faltas' + (l.descontar_faltas ? '' : ' is-off') + '" title="' +
                (l.descontar_faltas ? 'Días no trabajados (se descuentan)' : 'Días no trabajados (no se descuentan)') + '">−' + l.faltas + '</span>';
        },

        _htmlCeldaDesc: function (l) {
            var chips = l.descuentos.map(function (d) {
                return '<span class="adt_pla__dchip is-' + d.concepto + '" title="' + esc(d.etiqueta + ' ' + soles(d.monto)) + '">' +
                    icono(CONCEPTO[d.concepto].icono) + '</span>';
            }).join('');
            if (!l.descuentos.length && l.pagado) { return '—'; }
            return '<button type="button" class="adt_pla__desc' + (l.descuentos.length ? ' has' : '') + '" data-desc="' + l.id + '" ' +
                'aria-label="Descuentos de ' + esc(l.nombre) + '">' + chips +
                '<span>' + (l.descuentos.length ? num(l.descuento_total) : '—') + '</span>' +
                (l.pagado ? '' : icono('fa-plus-circle adt_pla__desc-add')) + '</button>';
        },

        _htmlTotal: function (l) {
            if (l.total < -0.004) {
                return '<span class="neg" title="Los descuentos superan el pago">' + icono('fa-exclamation-triangle') + ' ' + num(l.total) + '</span>';
            }
            return '<b>' + num(l.total) + '</b>';
        },

        _htmlPie: function (bloque) {
            var lineas = this._lineasBloque(bloque);
            var suma = function (k) { return lineas.reduce(function (s, l) { return s + (l[k] || 0); }, 0); };
            var com = bloque === 'comision';
            return '<tr><td></td><td>TOTAL</td><td></td><td class="num">' + num(suma('monto_base')) + '</td>' +
                (com ? '<td class="num">' + num(suma('comision')) + '</td>' : '') +
                '<td class="num">' + num(suma('descuento_total')) + '</td><td class="num">' + num(suma('total')) + '</td><td></td></tr>';
        },

        _htmlResumen: function () {
            var p = this.planilla;
            var t = p.totales;
            var ind = p.indicadores;
            var pct = function (v) { return t.neto ? (v * 100 / t.neto) : 0; };
            var resumen = linea('Sueldos fijos', soles(t.fijo)) +
                linea('Sueldos básicos', soles(t.basico)) +
                linea('Comisiones', soles(t.comision)) +
                linea('Descuentos', '− ' + soles(t.descuento), 'is-neg') +
                linea('Total neto a pagar', soles(t.neto), 'is-total');
            var dist = '<div class="adt_pla__dist">' +
                [['Personal con sueldo fijo', t.neto_fijo, 'fijo'], ['Personal con básico y comisiones', t.neto_comision, 'comision']].map(function (x) {
                    var v = pct(x[1]);
                    return '<div class="adt_pla__dist-row"><div class="adt_pla__dist-txt"><span>' + x[0] + '</span><b>' + v.toFixed(2) + ' %</b></div>' +
                        '<div class="adt_pla__bar"><span class="is-' + x[2] + '" style="width:' + Math.max(0, Math.min(100, v)) + '%"></span></div>' +
                        '<small class="adt_cart__muted">' + soles(x[1]) + '</small></div>';
                }).join('') + '</div>';
            var kpi = function (n, txt, tono) {
                return '<div class="adt_pla__kpi' + (tono ? ' is-' + tono : '') + '"><b>' + n + '</b><span>' + txt + '</span></div>';
            };
            var indicadores = '<div class="adt_pla__kpis">' + kpi(ind.trabajadores, 'Total de trabajadores') +
                kpi(ind.con_pago, 'Con pago', 'ok') + kpi(ind.sin_pago, 'Sin pago', ind.sin_pago ? 'neutral' : '') +
                kpi(ind.con_descuento, 'Con descuento', ind.con_descuento ? 'atencion' : '') +
                kpi(ind.pagados + ' / ' + ind.trabajadores, 'Pagados', ind.pagados === ind.trabajadores ? 'ok' : 'atencion') +
                '</div>';
            var obs = p.observaciones.length
                ? '<ul class="adt_pla__obs">' + p.observaciones.map(function (o) { return '<li>' + esc(o) + '</li>'; }).join('') + '</ul>'
                : '<p class="adt_cart__muted">Sin observaciones.</p>';
            return '<div class="adt_pla__grid">' +
                card('3. Resumen general', '<div class="adt_pla__neto"><span>Total de planilla ' + esc(p.frecuencia_txt.toLowerCase()) + '</span><b>' + soles(t.neto) + '</b></div>' + resumen) +
                card('4. Distribución de pagos', dist) +
                card('5. Indicadores de la planilla', indicadores) +
                card('Observaciones', obs) + '</div>';
        },

        /** Repinta lo calculado sin tocar los inputs (el usuario puede estar escribiendo en otro). */
        _refrescar: function () {
            var self = this;
            this.planilla.lineas.forEach(function (l) {
                var $tr = self.$('tr[data-row="' + l.id + '"]');
                $tr.toggleClass('is-neg', l.total < -0.004);
                $tr.find('[data-cell="faltas"]').html(self._htmlFaltas(l));
                $tr.find('[data-cell="desc"]').html(self._htmlCeldaDesc(l));
                $tr.find('[data-cell="total"]').html(self._htmlTotal(l));
                $tr.find('.adt_pla__in[data-campo]').each(function () {
                    if (this !== document.activeElement) {
                        var campo = this.getAttribute('data-campo');
                        this.value = campo === 'dias' ? l.dias : (l[campo] || '');
                    }
                });
            });
            ['fijo', 'comision'].forEach(function (b) {
                self.$('[data-foot="' + b + '"]').html(self._htmlPie(b));
            });
            this._ref('resumen').html(this._htmlResumen());
            this._ref('paybar').html(this._htmlPaybar());
        },

        _onFocoInput: function (ev) {
            ev.currentTarget.select();
        },

        _onCampo: function (ev) {
            var self = this;
            var el = ev.currentTarget;
            this._rpcPl('pl_linea', {linea_id: parseInt(el.getAttribute('data-linea'), 10),
                                     campo: el.getAttribute('data-campo'), valor: el.value}).then(function (p) {
                self.planilla = p;
                self._refrescar();
            }, function (err) {
                self._falla()(err);
                if (document.activeElement === el) { el.blur(); }
                self._refrescar();
            });
        },

        _onCampoTecla: function (ev) {
            if (ev.key === 'Escape') {
                ev.currentTarget.blur();
                this._refrescar();
                return;
            }
            if (ev.key !== 'Enter' && ev.key !== 'ArrowDown' && ev.key !== 'ArrowUp') { return; }
            ev.preventDefault();
            var campo = ev.currentTarget.getAttribute('data-campo');
            var $inputs = this.$('.adt_pla__in[data-linea][data-campo="' + campo + '"]');
            var i = $inputs.index(ev.currentTarget) + (ev.key === 'ArrowUp' ? -1 : 1);
            if (i >= 0 && i < $inputs.length) {
                $inputs.eq(i).focus();
            } else {
                ev.currentTarget.blur();
            }
        },

        _onDiasPeriodo: function (ev) {
            var self = this;
            this._rpcPl('pl_accion', {planilla_id: this.planilla.id, accion: 'dias', valor: ev.currentTarget.value}).then(function (p) {
                self.planilla = p;
                self._renderPeriodo();
            }, function (err) {
                self._falla()(err);
                self._renderPeriodo();
            });
        },

        _onNota: function (ev) {
            var self = this;
            this._rpcPl('pl_accion', {planilla_id: this.planilla.id, accion: 'nota', valor: ev.currentTarget.value}).then(function (p) {
                self.planilla = p;
                self._avisar('Nota guardada.', 'success');
            }, this._falla());
        },

        _pagar: function (lineaId) {
            var self = this;
            return this._rpcPl('pl_pagar', {planilla_id: this.planilla.id, linea_id: lineaId || null}).then(function (p) {
                self.planilla = p;
                self._renderPeriodo();
                if (!lineaId) {
                    self._avisar('Pago registrado para todos.', 'success');
                }
            }, this._falla('No se pudo registrar el pago.'));
        },

        _onPagarFila: function (ev) {
            this._pagar(parseInt(ev.currentTarget.getAttribute('data-pagar'), 10));
        },

        _onPagarTodo: function () {
            var self = this;
            var p = this.planilla;
            var pend = p.indicadores.trabajadores - p.indicadores.pagados;
            Dialog.confirm(this, 'Se registrará el pago de ' + pend + ' trabajador(es) por ' + soles(p.totales.pendiente) +
                ' (' + p.nombre + '). Lo puedes deshacer fila por fila.', {
                title: 'Pagar planilla',
                confirm_callback: function () { self._pagar(null); },
            });
        },

        _onDeshacer: function (ev) {
            var self = this;
            this._rpcPl('pl_deshacer_pago', {linea_id: parseInt(ev.currentTarget.getAttribute('data-deshacer'), 10)}).then(function (p) {
                self.planilla = p;
                self._renderPeriodo();
            }, this._falla());
        },

        _onPdf: function () {
            var self = this;
            this._rpcPl('pl_pdf', {planilla_id: this.planilla.id}).then(function (action) {
                return self.do_action(action);
            }, this._falla('No se pudo generar el PDF.'));
        },

        _textoResumen: function () {
            var p = this.planilla;
            var t = p.totales;
            var self = this;
            var out = ['*Planilla de pagos ' + p.frecuencia_txt.toLowerCase() + '*', p.nombre + ' (' + fecha(p.inicio) + ' al ' + fecha(p.fin) + ')', ''];
            [['fijo', '1. Personal con sueldo fijo'], ['comision', '2. Personal con básico y comisiones']].forEach(function (b) {
                var lineas = self._lineasBloque(b[0]);
                if (!lineas.length) { return; }
                out.push('*' + b[1] + '*');
                lineas.forEach(function (l, i) {
                    var det = b[0] === 'comision' ? ' (básico ' + num(l.monto_base) + (l.comision ? ' + comisión ' + num(l.comision) : '') + ')' : '';
                    out.push((i + 1) + '. ' + l.nombre + ': ' + soles(l.total) + det + (l.descuento_total ? ' − desc. ' + num(l.descuento_total) : ''));
                });
                out.push('');
            });
            out.push('Sueldos fijos: ' + soles(t.fijo), 'Sueldos básicos: ' + soles(t.basico), 'Comisiones: ' + soles(t.comision),
                     'Descuentos: − ' + soles(t.descuento), '*Total neto a pagar: ' + soles(t.neto) + '*');
            if (p.observaciones.length) {
                out.push('', 'Observaciones:');
                p.observaciones.forEach(function (o) { out.push('- ' + o); });
            }
            return out.join('\n');
        },

        _onCopiar: function () {
            var self = this;
            copiar(this._textoResumen()).then(function () {
                self._avisar('Resumen copiado. Pégalo en WhatsApp o en un correo.', 'success');
            });
        },

        _onCsvPlanilla: function () {
            var p = this.planilla;
            var self = this;
            var filas = [['Planilla de pagos ' + p.frecuencia_txt.toLowerCase(), p.nombre, fecha(p.inicio) + ' al ' + fecha(p.fin)], [],
                         ['Bloque', 'N.º', 'Nombre', 'Días', 'Sueldo / básico', 'Comisión', 'Descuento', 'Detalle descuentos', 'Total a pagar', 'Pagado']];
            ['fijo', 'comision'].forEach(function (b) {
                self._lineasBloque(b).forEach(function (l, i) {
                    filas.push([BLOQUE[b], i + 1, l.nombre, l.dias, csvNum(l.monto_base), csvNum(l.comision), csvNum(l.descuento_total),
                                l.descuentos.map(function (d) { return d.etiqueta + ' ' + csvNum(d.monto); }).join(' | '),
                                csvNum(l.total), l.pagado ? fecha(l.fecha_pago) : '']);
                });
            });
            var t = p.totales;
            filas.push([], ['Sueldos fijos', csvNum(t.fijo)], ['Sueldos básicos', csvNum(t.basico)], ['Comisiones', csvNum(t.comision)],
                       ['Descuentos', csvNum(t.descuento)], ['Total neto a pagar', csvNum(t.neto)]);
            descargar('planilla_' + p.frecuencia + '_' + p.inicio + '.csv', filas);
        },

        // ------------------------------------------------------------ planilla: descuentos de una fila (popup)

        _onDescuentos: function (ev) {
            var self = this;
            this.dlgLinea = parseInt(ev.currentTarget.getAttribute('data-desc'), 10);
            var $c = $('<div class="adt_cart adt_pla adt_pla__dlg"/>');
            this.$dlg = $c;
            $c.on('click', '[data-dquitar]', function () { self._dlgRpc('pl_descuento_borrar', {descuento_id: parseInt(this.getAttribute('data-dquitar'), 10)}); });
            $c.on('change', '[data-dmonto]', function () {
                self._dlgRpc('pl_descuento', {linea_id: self.dlgLinea, monto: this.value, descuento_id: parseInt(this.getAttribute('data-dmonto'), 10)});
            });
            $c.on('change', '[data-dnota]', function () {
                var d = _.findWhere(self._dlgLineaDatos().descuentos, {id: parseInt(this.getAttribute('data-dnota'), 10)});
                self._dlgRpc('pl_descuento', {linea_id: self.dlgLinea, monto: d.monto, nota: this.value, descuento_id: d.id});
            });
            $c.on('click', '[data-dreponer]', function () {
                self._dlgRpc('pl_prestamo_reponer', {linea_id: self.dlgLinea, prestamo_id: parseInt(this.getAttribute('data-dreponer'), 10)});
            });
            $c.on('click', '[data-action="faltas-on"]', function () {
                self._dlgRpc('pl_linea', {linea_id: self.dlgLinea, campo: 'descontar_faltas', valor: true});
            });
            $c.on('click', '[data-action="dagregar"]', function () { self._dlgAgregar(); });
            $c.on('keydown', '[data-ref="dform"] input', function (e) {
                if (e.key === 'Enter') { e.preventDefault(); self._dlgAgregar(); }
            });
            $c.on('click', '[data-action="ir-adelantos"]', function () {
                self.form.trabajador_id = String(self._dlgLineaDatos().trabajador_id);
                self.form.cuando = null;
                if (self.dlg) { self.dlg.close(); }
                self._mostrar('adelantos');
            });
            var l = this._dlgLineaDatos();
            this.dlg = new Dialog(this, {
                title: 'Descuentos de ' + l.nombre,
                size: 'medium',
                $content: $c,
                buttons: [{text: 'Listo', classes: 'btn-primary', close: true}],
            });
            this.dlg.on('closed', this, function () { self.dlg = null; self.$dlg = null; });
            this._renderDlg();
            this.dlg.open();
        },

        _dlgLineaDatos: function () {
            return _.findWhere(this.planilla.lineas, {id: this.dlgLinea});
        },

        _dlgRpc: function (method, kwargs) {
            var self = this;
            return this._rpcPl(method, kwargs).then(function (p) {
                self.planilla = p;
                self._refrescar();
                self._renderDlg();
            }, function (err) {
                self._falla()(err);
                self._renderDlg();
            });
        },

        _dlgAgregar: function () {
            var $f = this.$dlg.find('[data-ref="dform"]');
            var monto = $f.find('[name="monto"]').val();
            if (!parseFloat(monto)) {
                return this._avisar('Escribe el monto del descuento.', 'warning');
            }
            this._dlgRpc('pl_descuento', {linea_id: this.dlgLinea, monto: monto, nota: $f.find('[name="nota"]').val()});
        },

        _renderDlg: function () {
            if (!this.$dlg) { return; }
            var l = this._dlgLineaDatos();
            var libre = !l.pagado;
            var unidad = UNIDAD[this.planilla.frecuencia];
            var html = '<div class="adt_pla__dlg-tot"><div><span>Sueldo' + (l.bloque === 'comision' ? ' + comisión' : '') + '</span><b>' + soles(l.ingreso) + '</b></div>' +
                '<div><span>Descuentos</span><b class="neg">− ' + soles(l.descuento_total) + '</b></div>' +
                '<div><span>A pagar</span><b class="' + (l.total < -0.004 ? 'neg' : '') + '">' + soles(l.total) + '</b></div></div>';
            if (l.pagado) {
                html += '<p class="adt_cart__note">' + icono('fa-lock') + ' Ya se pagó el ' + fecha(l.fecha_pago) + '. Deshaz el pago para cambiar sus descuentos.</p>';
            } else if (l.total < -0.004) {
                html += '<p class="adt_cart__note adt_cart__note--warn">' + icono('fa-exclamation-triangle') + ' Los descuentos superan el sueldo: baja un monto o pasa un adelanto a la siguiente ' + unidad[0] + '.</p>';
            }
            if (l.descuentos.length) {
                html += '<ul class="adt_pla__dlist">' + l.descuentos.map(function (d) {
                    var detalle = [];
                    if (d.entregado) { detalle.push('entregado el ' + fecha(d.entregado)); }
                    if (d.nota && d.prestamo_id) { detalle.push(esc(d.nota)); }
                    if (d.prestamo_id && d.saldo > 0.004) { detalle.push('luego quedan ' + soles(d.saldo)); }
                    if (d.automatico) { detalle.push(esc(d.nota) + ' · calculado'); }
                    var monto = libre && !d.automatico
                        ? '<input type="number" class="adt_pla__in" min="0" step="0.01" data-dmonto="' + d.id + '" value="' + d.monto + '" aria-label="Monto"/>'
                        : '<b>' + num(d.monto) + '</b>';
                    var quitar = '';
                    if (libre) {
                        var t = d.automatico ? 'No descontar faltas' : (d.prestamo_id ? 'Pasar a la siguiente ' + unidad[0] : 'Quitar');
                        quitar = '<button type="button" class="adt_pla__x' + (d.prestamo_id ? ' is-txt' : '') + '" data-dquitar="' + d.id + '" title="' + t + '" aria-label="' + t + '">' +
                            (d.prestamo_id ? icono('fa-share') + ' Siguiente ' + unidad[0] : icono('fa-times')) + '</button>';
                    }
                    var nota = libre && d.concepto === 'otro'
                        ? '<input type="text" class="adt_pla__dnota" data-dnota="' + d.id + '" value="' + esc(d.nota) + '" placeholder="Motivo (opcional)"/>'
                        : '<small>' + detalle.join(' · ') + '</small>';
                    return '<li><span class="adt_pla__dchip is-' + d.concepto + '">' + icono(CONCEPTO[d.concepto].icono) + '</span>' +
                        '<div class="adt_pla__dlist-txt"><b>' + esc(d.etiqueta) + '</b>' + nota + '</div>' + monto + quitar + '</li>';
                }).join('') + '</ul>';
            } else {
                html += '<p class="adt_cart__muted adt_pla__sin">Sin descuentos en este periodo.</p>';
            }
            if (libre) {
                l.omitidos.forEach(function (o) {
                    html += '<p class="adt_pla__omit">' + icono('fa-share') + ' ' + (o.cuotas > 1 ? 'Préstamo' : 'Adelanto') + (o.nota ? ' «' + esc(o.nota) + '»' : '') +
                        ' pasado a la siguiente ' + unidad[0] + ' (pendiente ' + soles(o.saldo) + '). ' +
                        '<button type="button" class="adt_pla__link" data-dreponer="' + o.id + '">Descontarlo aquí</button></p>';
                });
                if (l.faltas && !l.descontar_faltas) {
                    html += '<p class="adt_pla__omit">' + icono('fa-calendar-times-o') + ' ' + l.faltas + ' día(s) sin trabajar que no se descuentan. ' +
                        '<button type="button" class="adt_pla__link" data-action="faltas-on">Descontar faltas</button></p>';
                }
                html += '<div class="adt_pla__dform" data-ref="dform"><b>Otro descuento en este periodo</b>' +
                    '<div class="adt_pla__fila"><label>Monto<input type="number" min="0" step="0.01" name="monto" placeholder="0.00"/></label>' +
                    '<label class="is-wide">Motivo<input type="text" name="nota" placeholder="Ej.: daño a la moto"/></label></div>' +
                    '<div class="adt_pla__dform-acc"><button type="button" class="adt_cart__btn" data-action="dagregar">' + icono('fa-plus') + ' Agregar</button>' +
                    '<button type="button" class="adt_pla__link" data-action="ir-adelantos">' + icono('fa-money') + ' ¿Le diste dinero antes? Regístralo como adelanto o préstamo</button></div></div>';
            }
            this.$dlg.html(html);
        },

        // ------------------------------------------------------------ trabajadores

        _selectHtml: function (attrs, opciones, valor) {
            return '<select ' + attrs + '>' + _.map(opciones, function (t, k) {
                return '<option value="' + k + '"' + (k === valor ? ' selected' : '') + '>' + esc(t) + '</option>';
            }).join('') + '</select>';
        },

        _renderTrabajadores: function () {
            var self = this;
            var activos = _.where(this.trabajadores, {activo: true});
            var archivados = _.where(this.trabajadores, {activo: false});
            var lista = this.verArchivados ? this.trabajadores : activos;
            var form = '<div class="adt_pla__alta" data-ref="nuevo-trabajador">' +
                '<label class="is-wide">Nombre<input type="text" name="nombre" placeholder="Nombre del trabajador"/></label>' +
                '<label>Tipo de pago' + this._selectHtml('name="bloque"', BLOQUE, 'fijo') + '</label>' +
                '<label>Se paga' + this._selectHtml('name="frecuencia"', FRECUENCIA, 'semanal') + '</label>' +
                '<label>Sueldo / básico<input type="number" min="0" step="0.01" name="monto" placeholder="0.00"/></label>' +
                '<button type="button" class="adt_cart__btn" data-action="agregar-trabajador">' + icono('fa-user-plus') + ' Agregar</button></div>';
            var filas = lista.map(function (t, i) {
                return '<tr class="' + (t.activo ? '' : 'is-muted') + '">' +
                    '<td class="adt_pla__n">' + (i + 1) + '</td>' +
                    '<td><input type="text" class="adt_pla__tin" data-trab="' + t.id + '" data-tcampo="nombre" value="' + esc(t.nombre) + '" aria-label="Nombre"/></td>' +
                    '<td>' + self._selectHtml('class="adt_pla__tsel" data-trab="' + t.id + '" data-tcampo="bloque" aria-label="Tipo de pago"', BLOQUE, t.bloque) + '</td>' +
                    '<td>' + self._selectHtml('class="adt_pla__tsel" data-trab="' + t.id + '" data-tcampo="frecuencia" aria-label="Frecuencia"', FRECUENCIA, t.frecuencia) + '</td>' +
                    '<td class="num">' + inputNum('data-trab="' + t.id + '" data-tcampo="monto" aria-label="Sueldo o básico"', t.monto || '') + '</td>' +
                    '<td class="num">' + (t.prestamos ? '<span title="Adelantos o préstamos por descontar">' + soles(t.saldo) + '</span>' : '—') + '</td>' +
                    '<td><label class="adt_pla__check"><input type="checkbox" data-trab="' + t.id + '" data-tcampo="activo"' + (t.activo ? ' checked' : '') + '/>' +
                    '<span>' + (t.activo ? 'Activo' : 'Archivado') + '</span></label></td></tr>';
            }).join('');
            var cuerpo = form + (lista.length
                ? '<div class="adt_cart__tablewrap"><table class="adt_cart__table adt_pla__table"><thead><tr><th class="adt_pla__n">N.º</th><th>Nombre</th><th>Tipo de pago</th>' +
                  '<th>Se paga</th><th class="num">Sueldo / básico</th><th class="num">Por descontar</th><th>Estado</th></tr></thead><tbody>' + filas + '</tbody></table></div>'
                : '<p class="adt_cart__muted adt_pla__sin">Aún no hay trabajadores. Agrega el primero arriba.</p>');
            var extra = archivados.length
                ? '<button type="button" class="adt_pla__link" data-action="ver-archivados">' + (this.verArchivados ? 'Ocultar' : 'Ver') + ' archivados (' + archivados.length + ')</button>'
                : '';
            this._ref('main').html(
                '<p class="adt_pla__tip">' + icono('fa-info-circle') + ' <b>Sueldo fijo:</b> total = sueldo − descuentos. <b>Básico y comisiones:</b> total = básico + comisión del periodo − descuentos. ' +
                'Los cambios se guardan solos y se aplican a los sueldos que aún no se pagan.</p>' +
                card(activos.length + ' trabajador' + (activos.length === 1 ? '' : 'es') + ' activo' + (activos.length === 1 ? '' : 's'), cuerpo, extra));
        },

        _onVerArchivados: function () {
            this.verArchivados = !this.verArchivados;
            this._renderTrabajadores();
        },

        _onNuevoTrabajadorTecla: function (ev) {
            if (ev.key === 'Enter') {
                ev.preventDefault();
                this._onAgregarTrabajador();
            }
        },

        _onAgregarTrabajador: function () {
            var self = this;
            var $f = this._ref('nuevo-trabajador');
            var vals = {};
            $f.find('[name]').each(function () { vals[this.name] = this.value; });
            if (!vals.nombre.trim()) {
                $f.find('[name="nombre"]').focus();
                return this._avisar('Escribe el nombre del trabajador.', 'warning');
            }
            this._rpcPl('pl_trabajador_guardar', {vals: vals}).then(function (t) {
                self.trabajadores = t;
                self._renderTrabajadores();
                self._avisar(vals.nombre.trim() + ' agregado.', 'success');
                var $n = self._ref('nuevo-trabajador');
                $n.find('[name="bloque"]').val(vals.bloque);
                $n.find('[name="frecuencia"]').val(vals.frecuencia);
                $n.find('[name="nombre"]').focus();
                return self._rpcPl('pl_inicio').then(function (inicio) { self.inicio = inicio; });
            }, this._falla());
        },

        _onTrabajadorCampo: function (ev) {
            var self = this;
            var el = ev.currentTarget;
            var campo = el.getAttribute('data-tcampo');
            var vals = {};
            vals[campo] = el.type === 'checkbox' ? el.checked : el.value;
            this._rpcPl('pl_trabajador_guardar', {vals: vals, trabajador_id: parseInt(el.getAttribute('data-trab'), 10)}).then(function (t) {
                self.trabajadores = t;
                if (campo === 'activo' || campo === 'bloque') {
                    self._renderTrabajadores();
                }
                self._avisar('Guardado.', 'success');
                return self._rpcPl('pl_inicio').then(function (inicio) { self.inicio = inicio; });
            }, function (err) {
                self._falla()(err);
                self._renderTrabajadores();
            });
        },

        // ------------------------------------------------------------ adelantos y préstamos

        _trabajadorForm: function () {
            return _.findWhere(this.trabajadores, {id: parseInt(this.form.trabajador_id, 10)});
        },

        _renderAdelantos: function () {
            var self = this;
            var activos = _.where(this.trabajadores, {activo: true});
            var f = this.form;
            if (f.cuando === null) {
                f.cuando = this._primerCuando();
            }
            var form = '<div class="adt_pla__entrega" data-ref="nueva-entrega">' +
                '<div class="adt_pla__paso"><span class="adt_pla__paso-n">1</span><div><b>¿A quién y cuánto?</b><div class="adt_pla__fila">' +
                '<label class="is-wide">Trabajador<select name="trabajador_id"><option value="">Elegir…</option>' +
                activos.map(function (t) {
                    return '<option value="' + t.id + '"' + (String(t.id) === String(f.trabajador_id) ? ' selected' : '') + '>' + esc(t.nombre) + ' · ' + FRECUENCIA[t.frecuencia] + '</option>';
                }).join('') + '</select></label>' +
                '<label>Monto entregado<input type="number" min="0" step="0.01" name="monto" placeholder="0.00"/></label>' +
                '<label>Entregado el<input type="date" name="fecha" value="' + this.inicio.hoy + '"/></label>' +
                '<label class="is-wide">Nota<input type="text" name="nota" placeholder="Opcional: para qué fue"/></label></div></div></div>' +
                '<div class="adt_pla__paso"><span class="adt_pla__paso-n">2</span><div><b>¿Cuándo se descuenta?</b><div data-ref="cuando">' + this._htmlCuando() + '</div></div></div>' +
                '<div class="adt_pla__paso"><span class="adt_pla__paso-n">3</span><div><b>¿En cuántas partes?</b><div data-ref="partes">' + this._htmlPartes() + '</div></div></div>' +
                '<div class="adt_pla__nueva-foot"><button type="button" class="adt_cart__btn adt_pla__btn-lg" data-action="registrar-entrega">' + icono('fa-check') + ' Registrar</button>' +
                '<span class="adt_pla__preview" data-ref="entrega-prev"></span></div></div>';

            var vivos = _.filter(this.entregas, function (e) { return e.estado !== 'terminado'; });
            var hechos = _.where(this.entregas, {estado: 'terminado'});
            var porDescontar = vivos.reduce(function (s, e) { return s + e.saldo; }, 0);
            var tabla = function (lista) {
                return '<div class="adt_cart__tablewrap"><table class="adt_cart__table adt_pla__table"><thead><tr><th>Trabajador</th><th>Entregado</th><th class="num">Monto</th>' +
                    '<th>Cómo se descuenta</th><th class="num">Descontado</th><th class="num">Falta</th><th>Estado</th><th></th></tr></thead><tbody>' +
                    lista.map(function (e) { return self._htmlFilaEntrega(e); }).join('') + '</tbody></table></div>';
            };
            var html = card('Registrar dinero entregado antes del sueldo', form,
                '<p>Adelantos, préstamos o cualquier dinero que luego se descuenta del sueldo</p>');
            html += card('Por descontar', vivos.length ? tabla(vivos) : '<p class="adt_cart__muted adt_pla__sin">No hay nada pendiente de descontar.</p>',
                '<p>Total pendiente: <b>' + soles(porDescontar) + '</b></p>');
            if (hechos.length) {
                html += card('Ya descontados (' + hechos.length + ')', this.verDescontados ? tabla(hechos) : '',
                    '<button type="button" class="adt_pla__link" data-action="ver-descontados">' + (this.verDescontados ? 'Ocultar' : 'Ver') + '</button>');
            }
            this._ref('main').html(html);
            this._renderEntregaPreview();
        },

        _htmlFilaEntrega: function (e) {
            var u = UNIDAD[e.frecuencia];
            var como = (e.cuotas === 1 ? '<b>Adelanto</b> · todo de una vez' : '<b>Préstamo</b> · ' + e.cuotas + ' partes de ' + soles(e.cuota)) +
                (e.proximo ? '<br/><small>' + icono('fa-calendar') + ' ' + (e.partes_hechas && e.cuotas > 1 ? 'Próxima parte' : 'Se descuenta') + ': <b>' + esc(e.proximo) + '</b></small>' : '');
            var acciones = '';
            if (e.estado !== 'terminado') {
                acciones += '<button type="button" class="adt_cart__btn adt_cart__btn--ghost adt_pla__btn-sm" data-ent-accion="' + (e.estado === 'pausado' ? 'reanudar' : 'pausar') + '" data-id="' + e.id + '" ' +
                    'title="' + (e.estado === 'pausado' ? 'Volver a descontar' : 'No descontar hasta reanudar') + '">' +
                    icono(e.estado === 'pausado' ? 'fa-play' : 'fa-pause') + ' ' + (e.estado === 'pausado' ? 'Reanudar' : 'Pausar') + '</button>';
            }
            if (e.borrable) {
                acciones += '<button type="button" class="adt_cart__btn adt_cart__btn--ghost adt_pla__btn-sm" data-ent-accion="borrar" data-id="' + e.id + '" title="Eliminar (fue un error)">' + icono('fa-trash') + '</button>';
            }
            var abierto = this.entregaAbierta === e.id;
            var fila = '<tr class="' + (e.estado === 'terminado' ? 'is-muted' : '') + '">' +
                '<td><button type="button" class="adt_pla__link" data-ent-ver="' + e.id + '" aria-expanded="' + abierto + '">' + icono(abierto ? 'fa-caret-down' : 'fa-caret-right') + ' ' + esc(e.trabajador) + '</button>' +
                (e.nota ? '<small class="adt_cart__muted"> ' + esc(e.nota) + '</small>' : '') + '</td>' +
                '<td>' + fecha(e.fecha) + '</td><td class="num">' + num(e.total) + '</td><td>' + como + '</td>' +
                '<td class="num">' + guion(e.descontado) + (e.cuotas > 1 ? '<small class="adt_cart__muted"> (' + e.partes_hechas + '/' + e.cuotas + ')</small>' : '') + '</td>' +
                '<td class="num"><b>' + guion(e.saldo) + '</b></td><td>' + badge(ENTREGA[e.estado]) + '</td><td class="adt_pla__acc">' + acciones + '</td></tr>';
            if (abierto) {
                fila += '<tr class="adt_pla__det"><td colspan="8">' + (e.historial.length
                    ? '<ul>' + e.historial.map(function (h) {
                        return '<li>' + esc(h.planilla) + ' · <b>' + soles(h.monto) + '</b> · ' + (h.pagado ? 'sueldo pagado' : 'sueldo por pagar') + '</li>';
                    }).join('') + '</ul>'
                    : '<span class="adt_cart__muted">Aún no se descuenta. Aparecerá en la planilla de la ' + u[0] + ' elegida.</span>') + '</td></tr>';
            }
            return fila;
        },

        _htmlCuando: function () {
            var t = this._trabajadorForm();
            if (!t) {
                return '<p class="adt_cart__muted">Elige primero al trabajador.</p>';
            }
            var f = this.form;
            var periodos = this._frecuencia(t.frecuencia).periodos;
            return '<div class="adt_pla__frecs">' + periodos.map(function (per, i) {
                var on = i === f.cuando;
                if (_.contains(t.pagados, per.inicio)) {
                    // Ese sueldo ya se le pagó: no se puede descontar ahí.
                    return '<button type="button" class="adt_pla__frec is-off" disabled>' +
                        '<b>' + esc(per.relativo) + '</b><small>' + esc(per.etiqueta) + '</small>' +
                        '<small class="adt_pla__frec-pagado">' + icono('fa-check') + ' Ya se le pagó</small></button>';
                }
                return '<button type="button" role="radio" aria-checked="' + on + '" class="adt_pla__frec' + (on ? ' is-active' : '') + '" data-cuando="' + i + '">' +
                    '<b>' + esc(per.relativo) + '</b><small>' + esc(per.etiqueta) + '</small></button>';
            }).join('') + '</div>';
        },

        _htmlPartes: function () {
            var t = this._trabajadorForm();
            var u = UNIDAD[t ? t.frecuencia : 'semanal'];
            var partes = this.form.partes;
            var opciones = [[1, 'Todo de una vez'], [2, '2 ' + u[1]], [3, '3 ' + u[1]], [4, '4 ' + u[1]]];
            return '<div class="adt_pla__seg">' + opciones.map(function (o) {
                return '<button type="button" class="' + (o[0] === partes ? 'is-active' : '') + '" data-partes="' + o[0] + '">' + o[1] + '</button>';
            }).join('') + '</div> <label class="adt_pla__otras">u otro número <input type="number" min="1" step="1" name="partes" value="' + (partes > 4 ? partes : '') + '" placeholder="—"/></label>';
        },

        _leerPartes: function () {
            var otro = parseInt(this._ref('nueva-entrega').find('[name="partes"]').val(), 10);
            return otro > 0 ? otro : this.form.partes;
        },

        _renderEntregaPreview: function () {
            var $f = this._ref('nueva-entrega');
            var $prev = this._ref('entrega-prev');
            var t = this._trabajadorForm();
            var monto = parseFloat($f.find('[name="monto"]').val()) || 0;
            if (!t || !monto) {
                $prev.text('');
                return;
            }
            var per = this._frecuencia(t.frecuencia).periodos[this.form.cuando];
            var partes = this._leerPartes();
            var u = UNIDAD[t.frecuencia];
            var cuota = Math.ceil(Math.round(monto * 100 / partes * 1e6) / 1e6) / 100;
            $prev.html(partes === 1
                ? 'Se descontará <b>' + soles(monto) + '</b> del sueldo de ' + esc(t.nombre) + ' en la planilla: <b>' + esc(per.etiqueta) + '</b>.'
                : 'Se descontará <b>' + soles(cuota) + '</b> por ' + u[0] + ' durante ' + plural(partes, u) + ', desde: <b>' + esc(per.etiqueta) + '</b>.');
        },

        /** Primer periodo ofrecido cuyo sueldo aún no se le paga al trabajador. */
        _primerCuando: function () {
            var t = this._trabajadorForm();
            if (!t) { return 0; }
            var i = _.findIndex(this._frecuencia(t.frecuencia).periodos, function (per) { return !_.contains(t.pagados, per.inicio); });
            return i < 0 ? 0 : i;
        },

        _onEntregaTrabajador: function (ev) {
            this.form.trabajador_id = ev.currentTarget.value;
            this.form.cuando = this._primerCuando();
            this._ref('cuando').html(this._htmlCuando());
            this._ref('partes').html(this._htmlPartes());
            this._renderEntregaPreview();
        },

        _onEntregaCuando: function (ev) {
            this.form.cuando = parseInt(ev.currentTarget.getAttribute('data-cuando'), 10);
            this._ref('cuando').html(this._htmlCuando());
            this._renderEntregaPreview();
        },

        _onEntregaPartes: function (ev) {
            this.form.partes = parseInt(ev.currentTarget.getAttribute('data-partes'), 10);
            this._ref('partes').html(this._htmlPartes());
            this._renderEntregaPreview();
        },

        _onEntregaTecla: function (ev) {
            if (ev.key === 'Enter') {
                ev.preventDefault();
                this._onRegistrarEntrega();
            }
        },

        _onRegistrarEntrega: function () {
            var self = this;
            var $f = this._ref('nueva-entrega');
            var t = this._trabajadorForm();
            var monto = $f.find('[name="monto"]').val();
            if (!t) {
                return this._avisar('Elige al trabajador.', 'warning');
            }
            if (!parseFloat(monto)) {
                $f.find('[name="monto"]').focus();
                return this._avisar('Escribe el monto entregado.', 'warning');
            }
            var per = this._frecuencia(t.frecuencia).periodos[this.form.cuando];
            this._rpcPl('pl_entrega_crear', {trabajador_id: t.id, monto: monto, desde: per.inicio, cuotas: this._leerPartes(),
                                             nota: $f.find('[name="nota"]').val(), fecha: $f.find('[name="fecha"]').val()}).then(function (e) {
                self._avisar('Registrado: ' + soles(parseFloat(monto)) + ' a ' + t.nombre + '. Se descuenta en la planilla: ' + e.proximo + '.', 'success');
                self.form = {trabajador_id: '', cuando: 0, partes: 1};
                self.planilla = null;
                return self._rpcPl('pl_entregas').then(function (e) {
                    self.entregas = e;
                    self._renderAdelantos();
                });
            }, this._falla());
        },

        _recargarEntregas: function () {
            var self = this;
            return this._rpcPl('pl_entregas').then(function (e) {
                self.entregas = e;
                self._renderAdelantos();
            });
        },

        _onEntregaAccion: function (ev) {
            var self = this;
            var accion = ev.currentTarget.getAttribute('data-ent-accion');
            var id = parseInt(ev.currentTarget.getAttribute('data-id'), 10);
            this.planilla = null;
            if (accion === 'borrar') {
                return Dialog.confirm(this, '¿Eliminar este registro? Úsalo solo si fue un error: se quita de los sueldos que aún no se pagan.', {
                    confirm_callback: function () {
                        self._rpcPl('pl_entrega_borrar', {prestamo_id: id}).then(function () {
                            return self._recargarEntregas();
                        }, self._falla());
                    },
                });
            }
            this._rpcPl('pl_entrega_editar', {prestamo_id: id, vals: {pausado: accion === 'pausar'}}).then(function () {
                self._avisar(accion === 'pausar' ? 'Pausado: no se descontará hasta reanudarlo.' : 'Reanudado.', 'success');
                return self._recargarEntregas();
            }, this._falla());
        },

        _onEntregaVer: function (ev) {
            var id = parseInt(ev.currentTarget.getAttribute('data-ent-ver'), 10);
            this.entregaAbierta = this.entregaAbierta === id ? null : id;
            this._renderAdelantos();
        },

        _onVerDescontados: function () {
            this.verDescontados = !this.verDescontados;
            this._renderAdelantos();
        },

        // ------------------------------------------------------------ reportes

        _ponerMes: function (m) {
            this.filtro.modo = 'mes';
            this.filtro.desde = m.clone().startOf('month').format('YYYY-MM-DD');
            this.filtro.hasta = m.clone().endOf('month').format('YYYY-MM-DD');
        },

        /** Carga el reporte. Con «auto», si el mes está vacío salta al último mes que tiene planillas. */
        _cargarReporte: function (auto) {
            var self = this;
            this.reporteAviso = null;
            this._ref('main').html(this._htmlFiltrosReporte() + '<div data-ref="reporte">' + this._cargando('Calculando…') + '</div>');
            var kwargs = {desde: this.filtro.desde, hasta: this.filtro.hasta, frecuencia: this.filtro.frecuencia};
            return this._rpcPl('pl_reporte', kwargs).then(function (r) {
                if (auto && !r.periodos.length && r.anterior_con_datos && self.filtro.modo === 'mes') {
                    var vacio = nombreMes(self.filtro.desde);
                    self._ponerMes(moment(r.anterior_con_datos, 'YYYY-MM-DD'));
                    return self._cargarReporte(false).then(function () {
                        self.reporteAviso = vacio;
                        self._renderReporte();
                    });
                }
                self.reporte = r;
                self._renderReporte();
            }, this._falla('No se pudo generar el reporte.'));
        },

        _htmlFiltrosReporte: function () {
            var f = this.filtro;
            var frecs = [['', 'Todas']].concat(_.pairs(FRECUENCIA));
            var mes = moment(f.desde, 'YYYY-MM-DD');
            var esActual = f.modo === 'mes' && mes.isSame(moment(), 'month');
            var periodo = f.modo === 'mes'
                ? '<div class="adt_pla__per-nav adt_pla__mes">' +
                  '<button type="button" class="adt_pla__flecha" data-mes="-1" title="Mes anterior" aria-label="Mes anterior">' + icono('fa-chevron-left') + '</button>' +
                  '<div class="adt_pla__per-tit"><h2>' + esc(nombreMes(f.desde)) + '</h2>' +
                  '<p>Planillas que terminan este mes (pagadas o por pagar)</p></div>' +
                  '<button type="button" class="adt_pla__flecha" data-mes="1" title="Mes siguiente" aria-label="Mes siguiente">' + icono('fa-chevron-right') + '</button>' +
                  (esActual ? '' : '<button type="button" class="adt_cart__btn adt_cart__btn--ghost" data-mes="0">' + icono('fa-dot-circle-o') + ' Este mes</button>') +
                  '</div>'
                : '<div class="adt_pla__rango-libre"><label>Desde<input type="date" data-ref="desde" value="' + f.desde + '"/></label>' +
                  '<label>Hasta<input type="date" data-ref="hasta" value="' + f.hasta + '"/></label>' +
                  '<button type="button" class="adt_pla__link" data-mes="0">Volver a ver por mes</button></div>';
            return '<div class="adt_pla__filtros">' + periodo +
                '<div class="adt_pla__filtros-der"><div class="adt_pla__seg">' + frecs.map(function (x) {
                    return '<button type="button" class="' + (f.frecuencia === x[0] ? 'is-active' : '') + '" data-rfrec="' + x[0] + '">' + x[1] + '</button>';
                }).join('') + '</div>' +
                (f.modo === 'mes' ? '<button type="button" class="adt_pla__link" data-action="rango-libre">Otras fechas</button>' : '') +
                '<button type="button" class="adt_cart__btn adt_cart__btn--ghost" data-action="csv-reporte">' + icono('fa-file-excel-o') + ' Excel</button></div></div>';
        },

        _onRangoReporte: function () {
            this.filtro.desde = this._ref('desde').val();
            this.filtro.hasta = this._ref('hasta').val();
            if (this.filtro.desde && this.filtro.hasta) {
                this._cargarReporte(false);
            }
        },

        _onMesReporte: function (ev) {
            var paso = parseInt(ev.currentTarget.getAttribute('data-mes'), 10);
            this._ponerMes(paso ? moment(this.filtro.desde, 'YYYY-MM-DD').add(paso, 'months') : moment());
            this._cargarReporte(false);
        },

        _onIrMesReporte: function (ev) {
            this._ponerMes(moment(ev.currentTarget.getAttribute('data-ir-mes'), 'YYYY-MM-DD'));
            this._cargarReporte(false);
        },

        _onRangoLibre: function () {
            this.filtro.modo = 'rango';
            this._cargarReporte(false);
        },

        _onFrecReporte: function (ev) {
            this.filtro.frecuencia = ev.currentTarget.getAttribute('data-rfrec');
            this._cargarReporte(false);
        },

        _onAbrirPlanilla: function (ev) {
            var p = _.findWhere(this.reporte.periodos, {id: parseInt(ev.currentTarget.getAttribute('data-abrir-planilla'), 10)});
            this.frec = p.frecuencia;
            this.fechaPeriodo = p.inicio;
            this._mostrar('periodo');
        },

        _onReporteTrabajador: function (ev) {
            var id = parseInt(ev.currentTarget.getAttribute('data-rtrab'), 10);
            this.reporteTrab = this.reporteTrab === id ? null : id;
            this._renderReporte();
        },

        _renderReporte: function () {
            var self = this;
            var r = this.reporte;
            var t = r.totales;
            if (!r.periodos.length) {
                this._ref('reporte').html('<div class="adt_pla__vacio">' + icono('fa-calendar-o') + ' No hay planillas que terminen entre el ' +
                    fecha(this.filtro.desde) + ' y el ' + fecha(this.filtro.hasta) + '.' +
                    (r.anterior_con_datos ? ' <button type="button" class="adt_pla__link" data-ir-mes="' + r.anterior_con_datos + '">Ver ' +
                        esc(nombreMes(r.anterior_con_datos)) + '</button>' : '') + '</div>');
                return;
            }
            var kpi = function (v, txt, sub) {
                return '<div class="adt_pla__kpi adt_pla__kpi--big"><b>' + v + '</b><span>' + txt + '</span>' + (sub ? '<small>' + sub + '</small>' : '') + '</div>';
            };
            var html = (this.reporteAviso
                ? '<p class="adt_cart__note adt_cart__note--warn">' + icono('fa-info-circle') + ' ' + esc(this.reporteAviso) +
                  ' aún no tiene planillas; se muestra el último mes con datos.</p>'
                : '') + '<div class="adt_pla__kpis adt_pla__kpis--top">' +
                kpi(soles(t.neto), 'Total neto', 'Pagado: ' + soles(t.pagado)) +
                kpi(soles(t.fijo + t.basico + t.comision), 'Bruto', 'Fijos ' + num(t.fijo) + ' · Básicos ' + num(t.basico) + ' · Comisiones ' + num(t.comision)) +
                kpi('− ' + soles(t.descuento), 'Descuentos') +
                kpi(t.periodos, 'Planilla' + (t.periodos === 1 ? '' : 's'), r.por_frecuencia.map(function (f) { return f.frecuencia_txt + ' ' + f.periodos; }).join(' · ')) +
                '</div>';

            html += card('Pago por periodo', '<div class="adt_cart__tablewrap"><table class="adt_cart__table adt_cart__table--detalle adt_pla__table"><thead><tr>' +
                '<th>Periodo</th><th>Estado</th><th class="num">Trab.</th><th class="num">Sueldos fijos</th><th class="num">Básicos</th><th class="num">Comisiones</th>' +
                '<th class="num">Descuentos</th><th class="num">Neto</th><th class="num">Pagado</th></tr></thead><tbody>' +
                r.periodos.map(function (p) {
                    return '<tr data-abrir-planilla="' + p.id + '" title="Abrir planilla"><td><b>' + esc(p.nombre) + '</b> <small class="adt_cart__muted">' + FRECUENCIA[p.frecuencia] + '</small></td>' +
                        '<td>' + badge(ESTADO[p.estado]) + '</td><td class="num">' + p.trabajadores + '</td>' +
                        '<td class="num">' + num(p.fijo) + '</td><td class="num">' + num(p.basico) + '</td><td class="num">' + num(p.comision) + '</td>' +
                        '<td class="num">' + guion(p.descuento) + '</td><td class="num"><b>' + num(p.neto) + '</b></td><td class="num">' + guion(p.pagado) + '</td></tr>';
                }).join('') + '</tbody><tfoot><tr><td>TOTAL</td><td></td><td></td><td class="num">' + num(t.fijo) + '</td><td class="num">' + num(t.basico) +
                '</td><td class="num">' + num(t.comision) + '</td><td class="num">' + num(t.descuento) + '</td><td class="num">' + num(t.neto) + '</td><td class="num">' + num(t.pagado) +
                '</td></tr></tfoot></table></div>');

            var conceptos = r.por_concepto.length
                ? r.por_concepto.map(function (c) { return linea(icono(CONCEPTO[c.concepto].icono) + ' ' + esc(c.texto), soles(c.monto)); }).join('') +
                  linea('Total descuentos', soles(t.descuento), 'is-total')
                : '<p class="adt_cart__muted">Sin descuentos en el rango.</p>';
            var frecs = r.por_frecuencia.map(function (f) {
                return linea(esc(f.frecuencia_txt) + ' <small class="adt_cart__muted">(' + f.periodos + ' planilla' + (f.periodos === 1 ? '' : 's') + ')</small>', soles(f.neto));
            }).join('') + linea('Total neto', soles(t.neto), 'is-total');
            var prest = r.prestamos.length
                ? r.prestamos.map(function (p) { return linea(esc(p.trabajador) + ' <small class="adt_cart__muted">' + (p.cuotas > 1 ? 'préstamo' : 'adelanto') + '</small>', soles(p.saldo)); }).join('') +
                  linea('Pendiente de descontar', soles(r.prestamos.reduce(function (s, p) { return s + p.saldo; }, 0)), 'is-total')
                : '<p class="adt_cart__muted">No hay adelantos ni préstamos pendientes.</p>';
            html += '<div class="adt_pla__grid">' + card('Descuentos por concepto', conceptos) + card('Neto por frecuencia', frecs) +
                card('Adelantos y préstamos por descontar (hoy)', prest) + '</div>';

            var filas = r.trabajadores.map(function (w) {
                var c = w.conceptos;
                var fila = '<tr data-rtrab="' + w.id + '"><td><b>' + esc(w.nombre) + '</b><small class="adt_cart__muted"> ' + BLOQUE[w.bloque] + '</small></td>' +
                    '<td class="num">' + w.periodos + '</td><td class="num">' + num(w.ingreso) + '</td>' +
                    '<td class="num">' + guion(c.adelanto) + '</td><td class="num">' + guion(c.prestamo) + '</td><td class="num">' + guion(c.falta) +
                    '</td><td class="num">' + guion(c.otro) + '</td><td class="num">' + guion(w.descuento) + '</td><td class="num"><b>' + num(w.neto) + '</b></td></tr>';
                if (self.reporteTrab === w.id) {
                    var det = _.where(r.descuentos, {trabajador_id: w.id});
                    fila += '<tr class="adt_pla__det"><td colspan="9">' + (det.length
                        ? '<ul>' + det.map(function (d) {
                            return '<li>' + esc(d.periodo) + ' · ' + esc(d.concepto_txt) + (d.nota ? ' (' + esc(d.nota) + ')' : '') + ' · <b>' + soles(d.monto) + '</b></li>';
                        }).join('') + '</ul>'
                        : '<span class="adt_cart__muted">Sin descuentos en el rango.</span>') + (w.faltas ? '<p>' + w.faltas + ' día(s) sin trabajar.</p>' : '') + '</td></tr>';
                }
                return fila;
            }).join('');
            html += card('Por trabajador', '<div class="adt_cart__tablewrap"><table class="adt_cart__table adt_cart__table--detalle adt_pla__table"><thead><tr>' +
                '<th>Trabajador</th><th class="num">Periodos</th><th class="num">Sueldo + comisión</th><th class="num">Adelantos</th><th class="num">Préstamos</th>' +
                '<th class="num">Faltas</th><th class="num">Otros</th><th class="num">Descuento total</th><th class="num">Neto</th></tr></thead><tbody>' + filas + '</tbody></table></div>',
                '<p>Clic en un trabajador para ver el detalle de sus descuentos</p>');
            this._ref('reporte').html(html);
        },

        _onCsvReporte: function () {
            var r = this.reporte;
            if (!r || !r.periodos.length) {
                return this._avisar('No hay datos para exportar.', 'warning');
            }
            var filas = [['Reporte de planilla', fecha(this.filtro.desde) + ' al ' + fecha(this.filtro.hasta)], [],
                         ['PAGO POR PERIODO'], ['Periodo', 'Frecuencia', 'Desde', 'Hasta', 'Estado', 'Trabajadores', 'Sueldos fijos', 'Básicos', 'Comisiones', 'Descuentos', 'Neto', 'Pagado']];
            r.periodos.forEach(function (p) {
                filas.push([p.nombre, FRECUENCIA[p.frecuencia], fecha(p.inicio), fecha(p.fin), ESTADO[p.estado].texto, p.trabajadores,
                            csvNum(p.fijo), csvNum(p.basico), csvNum(p.comision), csvNum(p.descuento), csvNum(p.neto), csvNum(p.pagado)]);
            });
            filas.push([], ['POR TRABAJADOR'], ['Trabajador', 'Tipo de pago', 'Periodos', 'Sueldo + comisión', 'Adelantos', 'Préstamos', 'Faltas', 'Otros', 'Descuento total', 'Neto']);
            r.trabajadores.forEach(function (w) {
                var c = w.conceptos;
                filas.push([w.nombre, BLOQUE[w.bloque], w.periodos, csvNum(w.ingreso), csvNum(c.adelanto), csvNum(c.prestamo), csvNum(c.falta),
                            csvNum(c.otro), csvNum(w.descuento), csvNum(w.neto)]);
            });
            filas.push([], ['DETALLE DE DESCUENTOS'], ['Periodo', 'Trabajador', 'Concepto', 'Detalle', 'Monto']);
            r.descuentos.forEach(function (d) {
                filas.push([d.periodo, d.trabajador, d.concepto_txt, d.nota, csvNum(d.monto)]);
            });
            descargar('reporte_planilla_' + this.filtro.desde + '_' + this.filtro.hasta + '.csv', filas);
        },
    });

    core.action_registry.add('adt_flota_360_planilla', Planilla);
    return Planilla;
});
