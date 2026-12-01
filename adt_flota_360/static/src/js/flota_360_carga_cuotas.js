odoo.define('adt_flota_360.CargaCuotas', function (require) {
    'use strict';

    /**
     * Carga masiva de cuotas desde el extracto bancario (Excel).
     *
     * «Subir»: se suelta el Excel. Cada fila se aplica en el servidor con una sola regla:
     * cuotas vencidas → moras → cuotas futuras → excedente, y se abre el informe de la carga.
     *
     * Informe: qué se cobró en cuotas y en mora, quién aún debe, qué filas tuvieron problema
     * (con su motivo), buscador y filtros, notas por fila y de la carga, reintento con el
     * DNI/placa corregido, clientes atrasados que no pagaron y un resumen listo para enviar a
     * la jefa de cobranzas por la mañana.
     *
     * «Historial»: todas las cargas, con las que faltan revisar resaltadas.
     */
    var AbstractAction = require('web.AbstractAction');
    var core = require('web.core');

    var esc = _.escape;

    var ESTADO = {
        pagado: {texto: 'Al día', tono: 'ok', icono: 'fa-check-circle'},
        debe: {texto: 'Aún debe', tono: 'atencion', icono: 'fa-clock-o'},
        problema: {texto: 'Con problema', tono: 'critico', icono: 'fa-exclamation-circle'},
        egreso: {texto: 'Egreso', tono: 'neutral', icono: 'fa-arrow-circle-o-up'},
        omitido: {texto: 'Omitido', tono: 'neutral', icono: 'fa-minus-circle'},
        pendiente_proceso: {texto: 'Por procesar', tono: 'neutral', icono: 'fa-hourglass-o'},
    };
    var FILTROS = [
        {k: 'atencion', texto: 'Por atender', icono: 'fa-flag'},
        {k: 'problema', texto: 'Con problema'},
        {k: 'debe', texto: 'Aún deben'},
        {k: 'excedente', texto: 'Con excedente'},
        {k: 'pagado', texto: 'Al día'},
        {k: 'egreso', texto: 'Egresos'},
        {k: 'omitido', texto: 'Omitidas'},
        {k: 'todos', texto: 'Todas'},
        {k: 'sin_pago', texto: 'Atrasados sin pago', icono: 'fa-user-times'},
    ];
    var CONCEPTO = {capital: 'Cuota', mora: 'Mora', adelanto: 'Adelanto'};
    var CABECERA = ['Fecha', 'Descripcion', 'Moneda', 'Monto', 'Numero de Operacion'];

    // ------------------------------------------------------------ utilidades

    function soles(n) {
        return 'S/ ' + (n || 0).toLocaleString('es-PE', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    }

    function entero(n) {
        return (n || 0).toLocaleString('es-PE');
    }

    function fecha(f) {
        return f ? moment(f, 'YYYY-MM-DD').format('DD/MM/YYYY') : '';
    }

    function fechaHora(f) {
        return f ? moment.utc(f).local().format('DD/MM/YYYY HH:mm') : '—';
    }

    function mensajeError(err, porDefecto) {
        if (err && err.event && err.event.preventDefault) {
            err.event.preventDefault();
        }
        var m = err && err.message;
        return (m && m.data && m.data.message) || (typeof m === 'string' ? m : '') || porDefecto;
    }

    function normal(s) {
        return (s || '').toString().toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '');
    }

    function csvCelda(v) {
        var s = v === null || v === undefined ? '' : String(v);
        return /[";\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    }

    function descargar(nombre, contenido, tipo) {
        var blob = new Blob(['﻿' + contenido], {type: tipo || 'text/csv;charset=utf-8'});
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = nombre;
        document.body.appendChild(a);
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
    }

    function badge(estado) {
        var e = ESTADO[estado] || ESTADO.pendiente_proceso;
        return '<span class="adt_ccu__badge is-' + e.tono + '"><i class="fa ' + e.icono + '" aria-hidden="true"></i> ' +
            esc(e.texto) + '</span>';
    }

    // ------------------------------------------------------------ acción

    var CargaCuotas = AbstractAction.extend({
        template: 'adt_flota_360.CargaCuotas',
        hasControlPanel: false,

        events: {
            'click [data-vista]': '_onVista',
            'click [data-action="elegir"]': '_onElegir',
            'click [data-action="plantilla"]': '_onPlantilla',
            'change [data-ref="archivo"]': '_onArchivo',
            'click [data-drop]': '_onElegir',
            'keydown [data-drop]': '_onDropTecla',
            'dragenter [data-drop]': '_onDragOver',
            'dragover [data-drop]': '_onDragOver',
            'dragleave [data-drop]': '_onDragLeave',
            'drop [data-drop]': '_onDrop',
            'click [data-carga]': '_onAbrirCarga',
            'keydown [data-carga]': '_onCargaTecla',
            'click [data-filtro]': '_onFiltro',
            'input [data-ref="buscar"]': '_onBuscar',
            'change [data-ref="motivo"]': '_onMotivo',
            'click [data-linea]': '_onToggleLinea',
            'change [data-nota]': '_onNota',
            'change [data-resuelto]': '_onResuelto',
            'click [data-reintentar]': '_onReintentar',
            'click [data-vehiculo]': '_onVehiculo',
            'change [data-ref="nota-carga"]': '_onNotaCarga',
            'click [data-action="revisado"]': '_onRevisado',
            'click [data-action="copiar"]': '_onCopiar',
            'click [data-action="exportar"]': '_onExportar',
            'click [data-action="original"]': '_onOriginal',
            'click [data-action="continuar"]': '_onContinuar',
        },

        init: function (parent, action) {
            this._super.apply(this, arguments);
            var params = (action && action.params) || {};
            this.vista = params.carga_id ? 'informe' : 'subir';
            this.cargaId = params.carga_id || null;
            this.carga = null;
            this.historial = null;
            this.filtro = null;
            this.motivo = '';
            this.busqueda = '';
            this.abiertas = {};
            this.sinPago = null;
            this.procesando = false;
            this._filtrarTabla = _.debounce(this._renderTabla.bind(this), 150);
        },

        start: function () {
            var self = this;
            return this._super.apply(this, arguments).then(function () {
                return self._mostrar(self.vista);
            });
        },

        _ref: function (name) {
            return this.$('[data-ref="' + name + '"]');
        },

        _rpcCc: function (method, kwargs) {
            return this._rpc({model: 'adt.flota360', method: method, args: [], kwargs: kwargs || {}});
        },

        _avisar: function (msg, tipo) {
            this.displayNotification({type: tipo || 'info', message: msg, sticky: false});
        },

        // ------------------------------------------------------------ navegación

        _mostrar: function (vista) {
            var self = this;
            this.vista = vista;
            this.$('.adt_ccu__nav [data-vista]').each(function () {
                var activo = this.getAttribute('data-vista') === (vista === 'informe' ? 'historial' : vista);
                $(this).toggleClass('is-active', activo).attr('aria-current', activo ? 'page' : null);
            });
            this._ref('scroll').scrollTop(0);
            if (vista === 'subir') {
                return this._renderSubir();
            }
            if (vista === 'historial') {
                this._ref('main').html(this._cargando('Cargando historial…'));
                return this._rpcCc('cc_historial').then(function (cargas) {
                    self.historial = cargas;
                    self._renderHistorial();
                });
            }
            this._ref('main').html(this._cargando('Cargando informe…'));
            return this._rpcCc('cc_carga', {carga_id: this.cargaId}).then(function (carga) {
                self._abrirCarga(carga);
            }, function (err) {
                self._ref('main').html('<div class="adt_ccu__vacio">' + esc(mensajeError(err, 'No se pudo abrir la carga.')) + '</div>');
            });
        },

        _abrirCarga: function (carga) {
            this.carga = carga;
            this.cargaId = carga.id;
            this.vista = 'informe';
            this.sinPago = null;
            this.abiertas = {};
            this.motivo = '';
            this.busqueda = '';
            this.filtro = carga.totales.atencion ? 'atencion' : 'todos';
            this._renderInforme();
        },

        _cargando: function (texto) {
            return '<div class="adt_ccu__vacio"><i class="fa fa-circle-o-notch fa-spin" aria-hidden="true"></i> ' + esc(texto) + '</div>';
        },

        // ------------------------------------------------------------ subir

        _renderSubir: function () {
            var html = '<section class="adt_ccu__panel">' +
                '<div class="adt_ccu__panel-head"><h3><i class="fa fa-random" aria-hidden="true"></i> Cómo se reparte cada depósito</h3></div>' +
                '<ol class="adt_ccu__orden" aria-label="Orden en que se reparte el dinero">' +
                '<li><b>1</b> Cuotas vencidas <small>la más antigua primero</small></li>' +
                '<li><b>2</b> Moras pendientes</li>' +
                '<li><b>3</b> Cuotas por vencer <small>adelanto</small></li>' +
                '<li><b>4</b> Excedente <small>queda como saldo a favor</small></li></ol>' +
                '</section>';

            if (this.procesando) {
                html += '<div class="adt_ccu__hero is-busy" aria-live="polite">' +
                    '<div class="adt_ccu__hero-icon"><i class="fa fa-circle-o-notch fa-spin" aria-hidden="true"></i></div>' +
                    '<h2>Procesando ' + esc(this.procesando) + '…</h2>' +
                    '<div class="adt_ccu__progreso" data-ref="progreso">' + this._htmlProgreso() + '</div>' +
                    '<p>Se aplica cada fila a su cuenta y se guarda por tandas: si se corta, lo hecho queda guardado ' +
                    'y puedes continuar desde el historial.</p></div>';
            } else {
                html += '<div class="adt_ccu__hero" data-drop tabindex="0" role="button" aria-label="Subir extracto bancario">' +
                    '<div class="adt_ccu__hero-icon"><i class="fa fa-file-excel-o" aria-hidden="true"></i></div>' +
                    '<h2>Sube el extracto bancario</h2>' +
                    '<p>Arrastra el Excel aquí o elígelo. Al terminar se abre el informe de la carga.</p>' +
                    '<div class="adt_ccu__hero-actions">' +
                    '<button type="button" class="adt_cart__btn adt_ccu__btn-lg" data-action="elegir"><i class="fa fa-upload" aria-hidden="true"></i> Elegir archivo</button>' +
                    '<button type="button" class="adt_cart__btn adt_cart__btn--ghost adt_ccu__btn-lg" data-action="plantilla"><i class="fa fa-download" aria-hidden="true"></i> Descargar plantilla</button>' +
                    '</div><p class="adt_cart__muted">.xlsx · .xls · .csv</p></div>';
            }

            html += '<section class="adt_ccu__panel">' +
                '<div class="adt_ccu__panel-head"><h3><i class="fa fa-table" aria-hidden="true"></i> Formato del archivo</h3>' +
                '<span class="adt_cart__muted">La fila 1 es la cabecera; las columnas se leen por posición (A–E).</span></div>' +
                '<div class="adt_ccu__tablewrap"><table class="adt_cart__table"><thead><tr>' +
                CABECERA.map(function (c, i) { return '<th>' + 'ABCDE'[i] + ' · ' + esc(c) + '</th>'; }).join('') +
                '</tr></thead><tbody><tr><td>16/03/2026</td><td>EFECTIVO00000025854906</td><td>S/</td><td class="num">364.00</td><td>01578020</td></tr>' +
                '<tr><td>16/03/2026</td><td>DEPOSITO PLACA4178PC</td><td>S/</td><td class="num">420.50</td><td>01578021</td></tr></tbody></table></div>' +
                '<ul class="adt_ccu__ayuda">' +
                '<li><b>Descripcion:</b> se usa la placa si dice <code>PLACA…</code>; si no, el DNI (8 dígitos antes de «DNI» o los últimos 8 dígitos).</li>' +
                '<li><b>Monto negativo:</b> se registra como egreso de caja y no paga cuotas.</li>' +
                '<li><b>N° de operación:</b> no puede repetirse; si subes el mismo Excel dos veces, las filas repetidas se marcan como duplicadas.</li>' +
                '</ul></section>';
            this._ref('main').html(html);
        },

        _onElegir: function (ev) {
            ev.stopPropagation();
            if (!this.procesando) {
                this._ref('archivo').val('').click();
            }
        },

        _onDropTecla: function (ev) {
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                this._onElegir(ev);
            }
        },

        _onDragOver: function (ev) {
            ev.preventDefault();
            $(ev.currentTarget).addClass('is-over');
        },

        _onDragLeave: function (ev) {
            if (!ev.currentTarget.contains(ev.originalEvent.relatedTarget)) {
                $(ev.currentTarget).removeClass('is-over');
            }
        },

        _onDrop: function (ev) {
            ev.preventDefault();
            $(ev.currentTarget).removeClass('is-over');
            var files = ev.originalEvent.dataTransfer && ev.originalEvent.dataTransfer.files;
            if (files && files.length) {
                this._subir(files[0]);
            }
        },

        _onArchivo: function (ev) {
            var f = ev.currentTarget.files && ev.currentTarget.files[0];
            if (f) {
                this._subir(f);
            }
        },

        _onPlantilla: function (ev) {
            ev.stopPropagation();
            descargar('plantilla_carga_cuotas.csv', CABECERA.join(';') + '\n16/03/2026;EFECTIVO00000025854906;S/;364.00;01578020\n');
        },

        _subir: function (file) {
            var self = this;
            if (!/\.(xlsx|xls|csv)$/i.test(file.name)) {
                return this._avisar('El archivo debe ser .xlsx, .xls o .csv.', 'warning');
            }
            this.procesando = file.name;
            this._renderSubir();
            new Promise(function (ok, mal) {
                var r = new FileReader();
                r.onload = function () { ok(String(r.result).split(',')[1] || ''); };
                r.onerror = mal;
                r.readAsDataURL(file);
            }).then(function (datos) {
                return self._rpcCc('cc_importar', {nombre: file.name, datos: datos});
            }).then(function (carga) {
                self.cargaId = carga.id;
                self.progreso = {hechas: 0, total: carga.totales.por_procesar};
                self._pintarProgreso();
                return self._procesarCola(carga.id);
            }).then(function () {
                return self._rpcCc('cc_carga', {carga_id: self.cargaId});
            }).then(function (carga) {
                self.procesando = false;
                self._avisar('Carga ' + carga.name + ': ' + entero(carga.totales.filas) + ' filas procesadas.', 'success');
                self._abrirCarga(carga);
            }, function (err) {
                self.procesando = false;
                self._avisar(mensajeError(err, 'No se pudo procesar el archivo.'), 'danger');
                if (self.cargaId && self.progreso) {
                    return self._mostrar('informe');   // lo procesado quedó guardado; se puede continuar
                }
                self._renderSubir();
            });
        },

        // Aplica las filas en cola por tandas. Cada tanda se guarda en el servidor.
        _procesarCola: function (cargaId) {
            var self = this;
            var sinAvance = 0;
            var paso = function () {
                return self._rpcCc('cc_procesar', {carga_id: cargaId, limite: 20}).then(function (res) {
                    var pendientes = res.carga.totales.por_procesar;
                    self.progreso.total = Math.max(self.progreso.total, self.progreso.hechas + res.lineas.length + pendientes);
                    self.progreso.hechas += res.lineas.length;
                    self._pintarProgreso();
                    sinAvance = res.lineas.length ? 0 : sinAvance + 1;
                    if (pendientes > 0 && sinAvance < 3) {
                        return paso();
                    }
                });
            };
            return paso();
        },

        _htmlProgreso: function () {
            var p = this.progreso || {hechas: 0, total: 0};
            var pct = p.total ? Math.min(100, Math.round(p.hechas * 100 / p.total)) : 0;
            return '<div class="adt_ccu__barra" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '">' +
                '<span style="width:' + pct + '%"></span></div>' +
                '<small>' + (p.total ? entero(p.hechas) + ' de ' + entero(p.total) + ' filas · ' + pct + '%' : 'Leyendo el archivo…') + '</small>';
        },

        _pintarProgreso: function () {
            this._ref('progreso').html(this._htmlProgreso());
        },

        _onContinuar: function () {
            var self = this;
            if (this.procesando) { return; }
            this.procesando = this.carga.name;
            this.progreso = {hechas: 0, total: this.carga.totales.por_procesar};
            this._renderInforme();
            this._procesarCola(this.cargaId).then(function () {
                self.procesando = false;
                self._mostrar('informe');
            }, function (err) {
                self.procesando = false;
                self._avisar(mensajeError(err, 'No se pudo continuar.'), 'danger');
                self._mostrar('informe');
            });
        },

        // ------------------------------------------------------------ historial

        _renderHistorial: function () {
            var cargas = this.historial || [];
            if (!cargas.length) {
                return this._ref('main').html('<div class="adt_ccu__vacio"><i class="fa fa-inbox" aria-hidden="true"></i> Aún no hay cargas. ' +
                    '<button type="button" class="adt_ccu__link" data-vista="subir">Sube el primer extracto</button></div>');
            }
            var filas = cargas.map(function (c) {
                var t = c.totales;
                return '<tr class="adt_ccu__fila-carga' + (c.revisado ? '' : ' is-nueva') + '" data-carga="' + c.id + '" tabindex="0">' +
                    '<td><b>' + esc(c.name) + '</b><div class="adt_cart__muted">' + esc(c.archivo) + '</div></td>' +
                    '<td>' + esc(fechaHora(c.fecha)) + '<div class="adt_cart__muted">' + esc(c.autor) + '</div></td>' +
                    '<td>' + esc(c.desde ? fecha(c.desde) + (c.hasta !== c.desde ? ' – ' + fecha(c.hasta) : '') : '—') + '</td>' +
                    '<td class="num">' + entero(t.filas) + '</td>' +
                    '<td class="num">' + soles(t.capital) + '</td>' +
                    '<td class="num">' + soles(t.mora) + '</td>' +
                    '<td class="num">' + (t.problema ? '<span class="adt_ccu__n is-critico">' + entero(t.problema) + '</span>' : '0') + '</td>' +
                    '<td class="num">' + (t.debe ? '<span class="adt_ccu__n is-atencion">' + entero(t.debe) + '</span>' : '0') + '</td>' +
                    '<td>' + (c.revisado ? '<span class="adt_ccu__badge is-ok"><i class="fa fa-check" aria-hidden="true"></i> Revisado</span>'
                        : (t.atencion ? '<span class="adt_ccu__badge is-atencion"><i class="fa fa-flag" aria-hidden="true"></i> ' + entero(t.atencion) + ' por atender</span>'
                            : '<span class="adt_ccu__badge is-neutral">Sin revisar</span>')) + '</td></tr>';
            }).join('');
            this._ref('main').html('<section class="adt_ccu__panel">' +
                '<div class="adt_ccu__panel-head"><h3><i class="fa fa-history" aria-hidden="true"></i> Cargas</h3>' +
                '<span class="adt_cart__muted">Las cargas sin revisar están resaltadas.</span></div>' +
                '<div class="adt_ccu__tablewrap"><table class="adt_cart__table adt_cart__table--detalle"><thead><tr>' +
                '<th>Carga</th><th>Subida</th><th>Pagos del</th><th class="num">Filas</th><th class="num">Cuotas</th>' +
                '<th class="num">Mora</th><th class="num">Problemas</th><th class="num">Aún deben</th><th>Cobranzas</th>' +
                '</tr></thead><tbody>' + filas + '</tbody></table></div></section>');
        },

        _onAbrirCarga: function (ev) {
            this.cargaId = parseInt(ev.currentTarget.getAttribute('data-carga'), 10);
            this._mostrar('informe');
        },

        _onCargaTecla: function (ev) {
            if (ev.key === 'Enter') {
                this._onAbrirCarga(ev);
            }
        },

        _onVista: function (ev) {
            ev.preventDefault();
            if (this.procesando) {
                return this._avisar('Espera a que termine la carga en curso.', 'warning');
            }
            this._mostrar(ev.currentTarget.getAttribute('data-vista'));
        },

        // ------------------------------------------------------------ informe

        _renderInforme: function () {
            var c = this.carga;
            var t = c.totales;
            var aplicados = _.filter(c.lineas, function (l) { return l.estado === 'pagado' || l.estado === 'debe'; });
            var kpi = function (k, valor, etiqueta, sub, tono) {
                return '<button type="button" class="adt_ccu__kpi' + (tono ? ' is-' + tono : '') + '"' + (k ? ' data-filtro="' + k + '"' : ' disabled') + '>' +
                    '<span class="adt_ccu__kpi-label">' + esc(etiqueta) + '</span>' +
                    '<span class="adt_ccu__kpi-valor">' + valor + '</span>' +
                    '<span class="adt_ccu__kpi-sub">' + sub + '</span></button>';
            };
            var html = '<div class="adt_ccu__informe-head">' +
                '<div><button type="button" class="adt_ccu__link" data-vista="historial"><i class="fa fa-arrow-left" aria-hidden="true"></i> Historial</button>' +
                '<h2>' + esc(c.name) + ' ' + (c.revisado ? '<span class="adt_ccu__badge is-ok"><i class="fa fa-check" aria-hidden="true"></i> Revisado por ' + esc(c.revisado_por) + '</span>' : '') + '</h2>' +
                '<p class="adt_cart__muted">' + esc(c.archivo) + ' · subido el ' + esc(fechaHora(c.fecha)) + ' por ' + esc(c.autor) +
                (c.desde ? ' · pagos del ' + esc(fecha(c.desde)) + (c.hasta !== c.desde ? ' al ' + esc(fecha(c.hasta)) : '') : '') + '</p></div>' +
                '<div class="adt_cart__actions">' +
                '<button type="button" class="adt_cart__btn adt_cart__btn--ghost" data-action="copiar"><i class="fa fa-clipboard" aria-hidden="true"></i> Copiar resumen</button>' +
                '<button type="button" class="adt_cart__btn adt_cart__btn--ghost" data-action="exportar"><i class="fa fa-download" aria-hidden="true"></i> Exportar</button>' +
                '<button type="button" class="adt_cart__btn adt_cart__btn--ghost" data-action="original"><i class="fa fa-file-excel-o" aria-hidden="true"></i> Excel original</button>' +
                '<button type="button" class="adt_cart__btn' + (c.revisado ? ' adt_cart__btn--ghost' : '') + '" data-action="revisado">' +
                '<i class="fa ' + (c.revisado ? 'fa-undo' : 'fa-check') + '" aria-hidden="true"></i> ' + (c.revisado ? 'Quitar revisado' : 'Marcar revisado') + '</button>' +
                '</div></div>';

            html += '<div class="adt_ccu__kpis">' +
                kpi('todos', soles(t.depositos), 'Depósitos', entero(t.filas - t.egreso) + ' filas') +
                kpi(null, soles(t.capital), 'Cuotas pagadas', entero(aplicados.length) + ' clientes') +
                kpi(null, soles(t.mora), 'Mora cobrada', 'después del capital') +
                kpi('excedente', soles(t.adelanto + t.excedente), 'Adelantos y excedente', 'adelanto ' + soles(t.adelanto) + ' · excedente ' + soles(t.excedente)) +
                kpi('problema', entero(t.problema), 'Con problema', soles(t.sin_aplicar) + ' sin aplicar', t.problema ? 'critico' : '') +
                kpi('debe', entero(t.debe), 'Pagaron y aún deben', 'cuotas atrasadas o mora', t.debe ? 'atencion' : '') +
                kpi('pagado', entero(t.pagado), 'Quedaron al día', '', 'ok') +
                '</div>';

            if (t.por_procesar) {
                html += '<section class="adt_ccu__panel adt_ccu__cola" aria-live="polite">' + (this.procesando
                    ? '<div><b>Procesando…</b><div class="adt_ccu__progreso" data-ref="progreso">' + this._htmlProgreso() + '</div></div>'
                    : '<div><i class="fa fa-pause-circle" aria-hidden="true"></i> <b>' + entero(t.por_procesar) + ' fila(s) quedaron sin procesar</b> ' +
                      '(se cerró la vista o se cortó la conexión). Lo demás ya está guardado.</div>' +
                      '<button type="button" class="adt_cart__btn" data-action="continuar"><i class="fa fa-play" aria-hidden="true"></i> Continuar</button>') +
                    '</section>';
            }

            html += '<section class="adt_ccu__panel adt_ccu__cobranzas">' +
                '<div class="adt_ccu__cobranzas-txt"><i class="fa fa-bell-o" aria-hidden="true"></i><div>' +
                (t.atencion ? '<b>' + entero(t.atencion) + ' fila(s) por atender.</b> Problemas, clientes que aún deben y excedentes que nadie marcó como atendidos.'
                    : '<b>Nada pendiente.</b> Todas las filas quedaron aplicadas o atendidas.') +
                '</div></div>' +
                '<label class="adt_ccu__nota-carga"><span>Nota para cobranzas</span>' +
                '<textarea data-ref="nota-carga" rows="2" placeholder="Ej.: el banco envió el extracto incompleto; falta el BBVA del sábado.">' + esc(c.nota) + '</textarea></label>' +
                '</section>';

            html += '<div class="adt_ccu__filtros" role="tablist">' + FILTROS.map(function (f) {
                var n = this._contar(f.k);
                return '<button type="button" class="adt_ccu__fchip' + (this.filtro === f.k ? ' is-active' : '') + '" data-filtro="' + f.k + '" role="tab" aria-selected="' + (this.filtro === f.k) + '">' +
                    (f.icono ? '<i class="fa ' + f.icono + '" aria-hidden="true"></i> ' : '') + esc(f.texto) +
                    (n === null ? '' : ' <span class="adt_ccu__fchip-n">' + entero(n) + '</span>') + '</button>';
            }, this).join('') + '</div>';

            html += '<div class="adt_ccu__toolbar">' +
                '<div class="adt_cart__searchbox"><i class="fa fa-search adt_cart__search-icon" aria-hidden="true"></i>' +
                '<input type="search" class="adt_cart__search" data-ref="buscar" autocomplete="off" value="' + esc(this.busqueda) + '"' +
                ' aria-label="Buscar en la carga" placeholder="Buscar por cliente, DNI, placa, operación, cuenta o descripción…"/></div>' +
                '<select class="adt_ccu__select" data-ref="motivo" aria-label="Motivo del problema">' + this._opcionesMotivo() + '</select>' +
                '</div>';
            html += '<div data-ref="tabla"></div>';
            this._ref('main').html(html);
            this._renderTabla();
        },

        _opcionesMotivo: function () {
            var motivos = {};
            _.each(this.carga.lineas, function (l) {
                if (l.motivo) { motivos[l.motivo] = l.motivo_txt; }
            });
            var self = this;
            return '<option value="">Todos los motivos</option>' + _.map(motivos, function (txt, k) {
                return '<option value="' + esc(k) + '"' + (self.motivo === k ? ' selected' : '') + '>' + esc(txt) + '</option>';
            }).join('');
        },

        _pasaFiltro: function (l, filtro) {
            switch (filtro) {
                case 'atencion': return l.atencion && !l.resuelto;
                case 'problema': return l.estado === 'problema';
                case 'debe': return l.estado === 'debe';
                case 'excedente': return l.excedente > 0 || l.adelanto > 0;
                case 'pagado': return l.estado === 'pagado';
                case 'egreso': return l.estado === 'egreso';
                case 'omitido': return l.estado === 'omitido';
                default: return true;
            }
        },

        _contar: function (filtro) {
            if (filtro === 'sin_pago') {
                return this.sinPago ? this.sinPago.total : null;
            }
            var self = this;
            return _.filter(this.carga.lineas, function (l) { return self._pasaFiltro(l, filtro); }).length;
        },

        _lineasVisibles: function () {
            var self = this;
            var q = normal(this.busqueda).trim();
            return _.filter(this.carga.lineas, function (l) {
                if (!self._pasaFiltro(l, self.filtro)) { return false; }
                if (self.motivo && l.motivo !== self.motivo) { return false; }
                if (!q) { return true; }
                return normal([l.cliente, l.documento, l.placa, l.vehiculo, l.operacion, l.cuenta, l.descripcion, l.nota].join(' ')).indexOf(q) >= 0;
            });
        },

        _renderTabla: function () {
            var $t = this._ref('tabla');
            if (this.filtro === 'sin_pago') {
                return this._renderSinPago($t);
            }
            var lineas = this._lineasVisibles();
            if (!lineas.length) {
                return $t.html('<div class="adt_ccu__vacio">' + (this.filtro === 'atencion' && !this.busqueda
                    ? '<i class="fa fa-check-circle" aria-hidden="true"></i> No queda nada por atender en esta carga.'
                    : 'No hay filas con estos filtros.') + '</div>');
            }
            var tot = {monto: 0, capital: 0, mora: 0, otros: 0};
            var self = this;
            var filas = lineas.map(function (l) {
                tot.monto += l.monto; tot.capital += l.capital; tot.mora += l.mora; tot.otros += l.adelanto + l.excedente;
                var abierta = !!self.abiertas[l.id];
                var quien = l.cliente ? '<b>' + esc(l.cliente) + '</b>' : '<span class="adt_cart__muted">' + esc(l.descripcion || '—') + '</span>';
                var ident = _.compact([l.documento && 'DNI ' + l.documento, l.placa && 'Placa ' + l.placa, l.cuenta]).join(' · ');
                var resumen = l.estado === 'problema' ? esc(l.motivo_txt)
                    : (l.estado === 'debe' ? 'Debe ' + soles(l.deuda_vencida + l.mora_pendiente) : esc(l.mensaje && l.estado !== 'pagado' ? l.mensaje : ''));
                return '<tr class="adt_ccu__fila' + (abierta ? ' is-open' : '') + (l.resuelto ? ' is-resuelta' : '') + '" data-linea="' + l.id + '" tabindex="0" aria-expanded="' + abierta + '">' +
                    '<td class="adt_cart__muted">' + l.fila + '</td>' +
                    '<td>' + esc(fecha(l.fecha) || l.fecha_texto || '—') + '</td>' +
                    '<td class="adt_ccu__quien">' + quien + (ident ? '<div class="adt_cart__muted">' + esc(ident) + '</div>' : '') + '</td>' +
                    '<td>' + esc(l.operacion || '—') + '</td>' +
                    '<td class="num' + (l.monto < 0 ? ' neg' : '') + '">' + (l.motivo === 'monto_invalido' && !l.monto
                        ? '<span class="adt_cart__muted" title="Valor en el Excel">' + esc(l.monto_texto || 'vacío') + '</span>' : soles(l.monto)) + '</td>' +
                    '<td class="num">' + (l.capital ? soles(l.capital) : '<span class="adt_cart__muted">—</span>') + '</td>' +
                    '<td class="num">' + (l.mora ? soles(l.mora) : '<span class="adt_cart__muted">—</span>') + '</td>' +
                    '<td class="num">' + (l.adelanto + l.excedente ? soles(l.adelanto + l.excedente) : '<span class="adt_cart__muted">—</span>') + '</td>' +
                    '<td>' + badge(l.estado) + (l.resuelto ? ' <i class="fa fa-check adt_ccu__ok" title="Atendido" aria-label="Atendido"></i>' : '') +
                    (l.nota ? ' <i class="fa fa-sticky-note-o adt_cart__muted" title="' + esc(l.nota) + '" aria-label="Tiene nota"></i>' : '') +
                    (resumen ? '<div class="adt_ccu__resumen">' + resumen + '</div>' : '') + '</td>' +
                    '<td class="adt_ccu__chev"><i class="fa ' + (abierta ? 'fa-chevron-up' : 'fa-chevron-down') + '" aria-hidden="true"></i></td></tr>' +
                    (abierta ? '<tr class="adt_ccu__detalle-row"><td colspan="10">' + self._detalle(l) + '</td></tr>' : '');
            }).join('');
            $t.html('<div class="adt_ccu__tablewrap"><table class="adt_cart__table adt_ccu__tabla"><thead><tr>' +
                '<th>Fila</th><th>Fecha</th><th>Cliente</th><th>Operación</th><th class="num">Depósito</th><th class="num">Cuotas</th>' +
                '<th class="num">Mora</th><th class="num">Adelanto / exc.</th><th>Estado</th><th></th></tr></thead><tbody>' + filas +
                '</tbody><tfoot><tr><td colspan="4">' + entero(lineas.length) + ' fila(s)</td><td class="num">' + soles(tot.monto) +
                '</td><td class="num">' + soles(tot.capital) + '</td><td class="num">' + soles(tot.mora) + '</td><td class="num">' + soles(tot.otros) +
                '</td><td colspan="2"></td></tr></tfoot></table></div>');
        },

        _detalle: function (l) {
            var reparto = l.detalle.length ? '<ul class="adt_ccu__reparto">' + l.detalle.map(function (d) {
                return '<li><span>' + esc(CONCEPTO[d.concepto] || d.concepto) + ' ' + esc(d.cuota) + (d.parcial ? ' <em>(parcial)</em>' : '') +
                    (d.mora_generada ? ' <small class="adt_cart__muted">· generó mora ' + soles(d.mora_generada) + '</small>' : '') + '</span>' +
                    '<b>' + soles(d.monto) + '</b></li>';
            }).join('') + (l.excedente ? '<li><span>Excedente sin aplicar</span><b>' + soles(l.excedente) + '</b></li>' : '') + '</ul>'
                : '<p class="adt_cart__muted">No se aplicó a ninguna cuota.</p>';
            var despues = (l.estado === 'pagado' || l.estado === 'debe')
                ? '<div class="adt_ccu__despues"><span>Después del pago</span>' +
                  '<b>' + (l.cuotas_vencidas ? entero(l.cuotas_vencidas) + ' cuota(s) atrasada(s) · ' + soles(l.deuda_vencida) : 'Sin cuotas atrasadas') + '</b>' +
                  '<b>' + (l.mora_pendiente ? 'Mora pendiente ' + soles(l.mora_pendiente) : 'Sin mora pendiente') + '</b></div>' : '';
            var reintento = l.reintentable ? '<div class="adt_ccu__reintento">' +
                (l.motivo === 'fecha_invalida'
                    ? '<label><span>Fecha de pago correcta</span><input type="date" data-fecha="' + l.id + '" value="' + esc(l.fecha || '') + '"/></label>'
                    : '<label><span>DNI o placa correcta</span><input type="text" data-doc="' + l.id + '" value="" placeholder="' + esc(l.documento || l.placa || 'Ej. 45678912 o 4178PC') + '"/></label>') +
                '<button type="button" class="adt_cart__btn" data-reintentar="' + l.id + '"><i class="fa fa-refresh" aria-hidden="true"></i> Reintentar</button>' +
                '</div>' : '';
            return '<div class="adt_ccu__detalle">' +
                '<div class="adt_ccu__detalle-col">' +
                '<dl><dt>Descripción del banco</dt><dd><code>' + esc(l.descripcion || '—') + '</code></dd>' +
                (l.mensaje ? '<dt>' + (l.estado === 'problema' ? 'Problema' : 'Observaciones') + '</dt><dd class="' + (l.estado === 'problema' ? 'is-critico' : '') + '">' + esc(l.mensaje) + '</dd>' : '') +
                (l.intentos > 1 ? '<dt>Intentos</dt><dd>' + entero(l.intentos) + '</dd>' : '') + '</dl>' +
                '<h4>Reparto del depósito</h4>' + reparto + despues +
                (l.vehiculo_id ? '<button type="button" class="adt_ccu__link" data-vehiculo="' + l.vehiculo_id + '"><i class="fa fa-car" aria-hidden="true"></i> Ver ' + esc(l.vehiculo) + ' en Flota 360</button>' : '') +
                '</div>' +
                '<div class="adt_ccu__detalle-col">' + reintento +
                '<label class="adt_ccu__nota"><span>Nota</span><textarea rows="3" data-nota="' + l.id + '" placeholder="Qué se hizo o qué falta (ej.: se llamó al cliente, pagará el viernes).">' + esc(l.nota) + '</textarea></label>' +
                '<label class="adt_ccu__check"><input type="checkbox" data-resuelto="' + l.id + '"' + (l.resuelto ? ' checked' : '') + '/> Atendido' +
                (l.resuelto && l.resuelto_por ? ' <small class="adt_cart__muted">por ' + esc(l.resuelto_por) + '</small>' : '') + '</label>' +
                '</div></div>';
        },

        _renderSinPago: function ($t) {
            var self = this;
            if (!this.sinPago) {
                $t.html(this._cargando('Buscando clientes con cuotas atrasadas que no pagaron…'));
                return this._rpcCc('cc_sin_pago', {carga_id: this.cargaId}).then(function (res) {
                    self.sinPago = res;
                    self.$('[data-filtro="sin_pago"]').html('<i class="fa fa-user-times" aria-hidden="true"></i> Atrasados sin pago <span class="adt_ccu__fchip-n">' + entero(res.total) + '</span>');
                    if (self.filtro === 'sin_pago') { self._renderTabla(); }
                });
            }
            var q = normal(this.busqueda).trim();
            var filas = _.filter(this.sinPago.filas, function (f) {
                return !q || normal([f.cliente, f.documento, f.placa, f.cuenta, f.telefono].join(' ')).indexOf(q) >= 0;
            });
            if (!filas.length) {
                return $t.html('<div class="adt_ccu__vacio">No hay clientes atrasados sin pago' + (q ? ' con esa búsqueda' : '') + '.</div>');
            }
            var total = 0;
            $t.html('<p class="adt_cart__muted adt_ccu__nota-sinpago">Cuentas en curso con cuotas vencidas a hoy que no aparecen en esta carga' +
                (this.sinPago.total > this.sinPago.filas.length ? ' (se muestran las ' + entero(this.sinPago.filas.length) + ' más antiguas de ' + entero(this.sinPago.total) + ')' : '') + '.</p>' +
                '<div class="adt_ccu__tablewrap"><table class="adt_cart__table"><thead><tr><th>Cliente</th><th>Teléfono</th><th>Placa</th><th>Cuenta</th>' +
                '<th class="num">Cuotas atrasadas</th><th class="num">Deuda</th><th>Vence desde</th><th class="num">Días</th></tr></thead><tbody>' +
                filas.map(function (f) {
                    total += f.deuda;
                    return '<tr><td><b>' + esc(f.cliente) + '</b><div class="adt_cart__muted">' + esc(f.documento) + '</div></td>' +
                        '<td>' + esc(f.telefono || '—') + '</td>' +
                        '<td>' + (f.vehiculo_id ? '<button type="button" class="adt_ccu__link" data-vehiculo="' + f.vehiculo_id + '">' + esc(f.placa || 'Ver') + '</button>' : '—') + '</td>' +
                        '<td>' + esc(f.cuenta) + '</td><td class="num">' + entero(f.cuotas) + '</td><td class="num">' + soles(f.deuda) + '</td>' +
                        '<td>' + esc(fecha(f.desde)) + '</td><td class="num">' + entero(f.dias) + '</td></tr>';
                }).join('') + '</tbody><tfoot><tr><td colspan="5">' + entero(filas.length) + ' cuenta(s)</td><td class="num">' + soles(total) +
                '</td><td colspan="2"></td></tr></tfoot></table></div>');
        },

        // ------------------------------------------------------------ eventos del informe

        _onFiltro: function (ev) {
            this.filtro = ev.currentTarget.getAttribute('data-filtro');
            this.$('.adt_ccu__fchip').each(function () {
                var on = this.getAttribute('data-filtro') === ev.currentTarget.getAttribute('data-filtro');
                $(this).toggleClass('is-active', on).attr('aria-selected', on);
            });
            this._renderTabla();
        },

        _onBuscar: function (ev) {
            this.busqueda = ev.currentTarget.value;
            this._filtrarTabla();
        },

        _onMotivo: function (ev) {
            this.motivo = ev.currentTarget.value;
            this._renderTabla();
        },

        _onToggleLinea: function (ev) {
            if ($(ev.target).closest('button, a, input, textarea, label').length) { return; }
            var id = parseInt(ev.currentTarget.getAttribute('data-linea'), 10);
            this.abiertas[id] = !this.abiertas[id];
            this._renderTabla();
        },

        _reemplazarLinea: function (res) {
            var c = this.carga;
            var i = _.findIndex(c.lineas, {id: res.linea.id});
            if (i >= 0) { c.lineas[i] = res.linea; }
            var lineas = c.lineas;
            this.carga = _.extend(res.carga, {lineas: lineas});
        },

        _guardarLinea: function (id, kwargs, rerender) {
            var self = this;
            return this._rpcCc('cc_nota', _.extend({linea_id: id}, kwargs)).then(function (res) {
                self._reemplazarLinea(res);
                if (rerender) { self._renderInforme(); }
            }, function (err) {
                self._avisar(mensajeError(err, 'No se pudo guardar.'), 'danger');
            });
        },

        _onNota: function (ev) {
            this._guardarLinea(parseInt(ev.currentTarget.getAttribute('data-nota'), 10), {nota: ev.currentTarget.value}, false);
        },

        _onResuelto: function (ev) {
            this._guardarLinea(parseInt(ev.currentTarget.getAttribute('data-resuelto'), 10), {resuelto: ev.currentTarget.checked}, true);
        },

        _onReintentar: function (ev) {
            var self = this;
            var btn = ev.currentTarget;
            var id = parseInt(btn.getAttribute('data-reintentar'), 10);
            var doc = this.$('[data-doc="' + id + '"]').val() || '';
            var fechaPago = this.$('[data-fecha="' + id + '"]').val() || '';
            if (this.$('[data-fecha="' + id + '"]').length && !fechaPago) {
                return this._avisar('Indica la fecha de pago correcta.', 'warning');
            }
            this.$('[data-reintentar="' + id + '"]').prop('disabled', true);
            $(btn).find('.fa').addClass('fa-spin');
            this._rpcCc('cc_reintentar', {linea_id: id, documento: doc, fecha: fechaPago}).then(function (res) {
                self._reemplazarLinea(res);
                var l = res.linea;
                self._avisar(l.estado === 'problema' ? 'Sigue con problema: ' + (l.mensaje || l.motivo_txt) : 'Fila ' + l.fila + ' aplicada.', l.estado === 'problema' ? 'warning' : 'success');
                self._renderInforme();
            }, function (err) {
                self._avisar(mensajeError(err, 'No se pudo reintentar.'), 'danger');
                self.$('[data-reintentar="' + id + '"]').prop('disabled', false);
                $(btn).find('.fa').removeClass('fa-spin');
            });
        },

        _onVehiculo: function (ev) {
            ev.stopPropagation();
            this.do_action({
                type: 'ir.actions.client', tag: 'adt_flota_360', name: 'Flota 360',
                params: {vehicle_id: parseInt(ev.currentTarget.getAttribute('data-vehiculo'), 10), tab: 'financiera'},
            });
        },

        _onNotaCarga: function (ev) {
            var self = this;
            this._rpcCc('cc_revisar', {carga_id: this.cargaId, revisado: this.carga.revisado, nota: ev.currentTarget.value}).then(function (c) {
                self.carga = _.extend(c, {lineas: self.carga.lineas});
                self._avisar('Nota guardada.', 'success');
            });
        },

        _onRevisado: function () {
            var self = this;
            var nota = this._ref('nota-carga').val();
            this._rpcCc('cc_revisar', {carga_id: this.cargaId, revisado: !this.carga.revisado, nota: nota}).then(function (c) {
                self.carga = _.extend(c, {lineas: self.carga.lineas});
                self._renderInforme();
            });
        },

        _onOriginal: function () {
            var self = this;
            this._rpcCc('cc_excel', {carga_id: this.cargaId}).then(function (url) {
                if (url) { window.location.href = url; } else { self._avisar('Esta carga no guardó el archivo original.', 'warning'); }
            });
        },

        _onExportar: function () {
            var lineas = this.filtro === 'sin_pago' ? [] : this._lineasVisibles();
            var cab = ['Fila', 'Fecha', 'Descripcion', 'Monto', 'Operacion', 'Cliente', 'DNI', 'Placa', 'Cuenta', 'Estado', 'Motivo',
                'Cuotas', 'Mora', 'Adelanto', 'Excedente', 'Cuotas atrasadas despues', 'Deuda atrasada despues', 'Mora pendiente despues',
                'Mensaje', 'Nota', 'Atendido'];
            var filas = lineas.map(function (l) {
                return [l.fila, fecha(l.fecha) || l.fecha_texto, l.descripcion, l.monto.toFixed(2), l.operacion, l.cliente, l.documento, l.placa,
                    l.cuenta, (ESTADO[l.estado] || {}).texto, l.motivo_txt, l.capital.toFixed(2), l.mora.toFixed(2), l.adelanto.toFixed(2),
                    l.excedente.toFixed(2), l.cuotas_vencidas, l.deuda_vencida.toFixed(2), l.mora_pendiente.toFixed(2), l.mensaje, l.nota,
                    l.resuelto ? 'Sí' : 'No'].map(csvCelda).join(';');
            });
            if (this.filtro === 'sin_pago' && this.sinPago) {
                cab = ['Cliente', 'DNI', 'Telefono', 'Placa', 'Cuenta', 'Cuotas atrasadas', 'Deuda', 'Vence desde', 'Dias'];
                filas = this.sinPago.filas.map(function (f) {
                    return [f.cliente, f.documento, f.telefono, f.placa, f.cuenta, f.cuotas, f.deuda.toFixed(2), fecha(f.desde), f.dias].map(csvCelda).join(';');
                });
            }
            descargar(this.carga.name + '_' + this.filtro + '.csv', cab.join(';') + '\n' + filas.join('\n') + '\n');
        },

        _resumenTexto: function () {
            var c = this.carga;
            var t = c.totales;
            var pend = _.filter(c.lineas, function (l) { return l.atencion && !l.resuelto; });
            var problemas = _.where(pend, {estado: 'problema'});
            var deben = _.where(pend, {estado: 'debe'});
            var exced = _.filter(pend, function (l) { return l.estado !== 'problema' && l.estado !== 'debe'; });
            var lineas = [
                'Carga masiva de cuotas ' + c.name + ' (subida el ' + fechaHora(c.fecha) + ' por ' + c.autor + ')' +
                    (c.desde ? ' — pagos del ' + fecha(c.desde) + (c.hasta !== c.desde ? ' al ' + fecha(c.hasta) : '') : ''),
                '',
                '• Depósitos: ' + entero(t.filas - t.egreso) + ' por ' + soles(t.depositos),
                '• Cuotas pagadas: ' + soles(t.capital) + ' | Mora cobrada: ' + soles(t.mora) +
                    (t.adelanto ? ' | Adelantos: ' + soles(t.adelanto) : '') + (t.excedente ? ' | Excedente: ' + soles(t.excedente) : ''),
                '• Al día: ' + entero(t.pagado) + ' | Aún deben: ' + entero(t.debe) + ' | Con problema: ' + entero(t.problema) +
                    (t.sin_aplicar ? ' (' + soles(t.sin_aplicar) + ' sin aplicar)' : ''),
            ];
            if (t.egreso) { lineas.push('• Egresos de caja: ' + entero(t.egreso) + ' por ' + soles(t.egresos)); }
            if (c.nota) { lineas.push('', 'Nota: ' + c.nota); }
            if (problemas.length) {
                lineas.push('', 'PROBLEMAS (' + problemas.length + '):');
                problemas.forEach(function (l) {
                    lineas.push('- Fila ' + l.fila + ' · ' + (l.cliente || l.descripcion) + ' · ' + soles(l.monto) + ' · op ' + (l.operacion || '—') +
                        ' · ' + l.motivo_txt + (l.nota ? ' · Nota: ' + l.nota : ''));
                });
            }
            if (deben.length) {
                lineas.push('', 'PAGARON Y AÚN DEBEN (' + deben.length + '):');
                deben.forEach(function (l) {
                    lineas.push('- ' + l.cliente + (l.documento ? ' (DNI ' + l.documento + ')' : '') + (l.placa ? ' · ' + l.placa : '') +
                        ' · pagó ' + soles(l.monto) + ' · debe ' + (l.cuotas_vencidas ? entero(l.cuotas_vencidas) + ' cuota(s) ' + soles(l.deuda_vencida) : '') +
                        (l.mora_pendiente ? (l.cuotas_vencidas ? ' + ' : '') + 'mora ' + soles(l.mora_pendiente) : ''));
                });
            }
            if (exced.length) {
                lineas.push('', 'CON EXCEDENTE (' + exced.length + '):');
                exced.forEach(function (l) {
                    lineas.push('- ' + l.cliente + ' · excedente ' + soles(l.excedente) + ' · op ' + (l.operacion || '—'));
                });
            }
            if (!pend.length) { lineas.push('', 'No hay nada pendiente de atender.'); }
            return lineas.join('\n');
        },

        _onCopiar: function () {
            var self = this;
            var texto = this._resumenTexto();
            var ok = function () { self._avisar('Resumen copiado. Pégalo en el chat o correo de cobranzas.', 'success'); };
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(texto).then(ok, function () { self._copiarRespaldo(texto); ok(); });
            } else {
                this._copiarRespaldo(texto);
                ok();
            }
        },

        _copiarRespaldo: function (texto) {
            var ta = document.createElement('textarea');
            ta.value = texto;
            ta.style.position = 'fixed';
            ta.style.opacity = '0';
            document.body.appendChild(ta);
            ta.select();
            document.execCommand('copy');
            ta.remove();
        },
    });

    core.action_registry.add('adt_flota_360_carga_cuotas', CargaCuotas);
    return CargaCuotas;
});
