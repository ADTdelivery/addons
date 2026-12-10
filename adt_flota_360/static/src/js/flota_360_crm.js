odoo.define('adt_flota_360.Crm', function (require) {
    'use strict';

    /**
     * CRM comercial.
     *
     * Embudo de ventas de motos sobre las oportunidades de adt_crm:
     *
     *   Nuevo → Contactado → Simulado → Evaluación → Expediente en curso → Aprobado → Ganado   (o Perdida)
     *
     * Arriba los indicadores (cada uno filtra) y las etapas; debajo el tablero por etapa, donde las
     * tarjetas se arrastran de una columna a otra, o la lista. Cada oportunidad abre una ficha lateral:
     * datos del prospecto (editables), su avance en el proceso (simulaciones, Sentinel, expediente y
     * cuenta), actividades y bitácora. Las etapas también avanzan solas desde adt_crm (simulación,
     * Sentinel, expediente y cuenta); «Ganado» lo pone la cuenta al pasar a «en curso».
     */
    var AbstractAction = require('web.AbstractAction');
    var core = require('web.core');

    var esc = _.escape;
    var MODELO = 'adt.flota360';

    var ICONO_ETAPA = {
        abiertas: 'fa-filter', nuevo: 'fa-user-plus', contactado: 'fa-comments-o', simulado: 'fa-calculator',
        evaluacion: 'fa-search', expediente: 'fa-folder-open-o', aprobado: 'fa-thumbs-o-up', ganado: 'fa-trophy',
        ganadas: 'fa-trophy', perdidas: 'fa-times-circle',
    };
    var ICONO_CANAL = {
        whatsapp: 'fa-whatsapp', llamada: 'fa-phone', tienda: 'fa-building-o', referido: 'fa-users',
        facebook: 'fa-facebook-square', web: 'fa-globe', app: 'fa-mobile', recompra: 'fa-refresh',
    };
    var SENTINEL = {
        vigente: {texto: 'Sentinel vigente', tono: 'ok'},
        vencido: {texto: 'Sentinel vencido', tono: 'atencion'},
        sin_reporte: {texto: 'Sin Sentinel', tono: 'neutral'},
    };
    var FILTROS = [
        ['sin_contactar', 'Sin contactar'], ['estancadas', 'Estancadas'], ['vencidas', 'Actividad vencida'],
        ['sin_actividad', 'Sin próxima acción'], ['recompra', 'Recompra'],
    ];
    var TIPOS_NOTA = [['nota', 'Nota', 'fa-sticky-note-o'], ['llamada', 'Llamada', 'fa-phone'],
        ['whatsapp', 'WhatsApp', 'fa-whatsapp'], ['visita', 'Visita', 'fa-map-marker']];
    var ICONO_EVENTO = {etapa: 'fa-flag', nota: 'fa-sticky-note-o', llamada: 'fa-phone', whatsapp: 'fa-whatsapp',
        visita: 'fa-map-marker', sistema: 'fa-cog'};

    // ------------------------------------------------------------ utilidades

    function fecha(f) {
        return f ? moment(f, 'YYYY-MM-DD').format('DD/MM/YYYY') : '—';
    }
    function fechaHora(f) {
        return f ? moment.utc(f).local().format('DD/MM/YYYY HH:mm') : '';
    }
    function hace(f) {
        return f ? moment.utc(f).local().fromNow() : '';
    }
    function dinero(v) {
        return 'S/ ' + (v || 0).toLocaleString('es-PE', {minimumFractionDigits: 0, maximumFractionDigits: 0});
    }
    function dineroExacto(v) {
        return 'S/ ' + (v || 0).toLocaleString('es-PE', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    }
    function iniciales(nombre) {
        var p = (nombre || '?').trim().split(/\s+/);
        return ((p[0] || '')[0] || '?').toUpperCase() + ((p[1] || '')[0] || '').toUpperCase();
    }
    function mensajeError(err, porDefecto) {
        if (err && err.event && err.event.preventDefault) {
            err.event.preventDefault();
        }
        var m = err && err.message;
        return (m && m.data && m.data.message) || (typeof m === 'string' ? m : '') || porDefecto;
    }
    function plural(n, uno, varios) {
        return n + ' ' + (n === 1 ? uno : varios);
    }
    function dato(etiqueta, valor) {
        return '<div class="adt_fcrm__kv"><dt>' + esc(etiqueta) + '</dt><dd>' +
            (valor === '' || valor === null || valor === undefined || valor === false ? '<span class="adt_fcrm__muted">—</span>' : valor) + '</dd></div>';
    }
    function whatsapp(telefono) {
        return 'https://wa.me/51' + String(telefono || '').replace(/\D/g, '').replace(/^51(?=\d{9}$)/, '');
    }
    function opciones(lista, actual, vacio) {
        return (vacio ? '<option value="">' + esc(vacio) + '</option>' : '') + lista.map(function (o) {
            var v = Array.isArray(o) ? o[0] : o.id;
            var t = Array.isArray(o) ? o[1] : o.nombre;
            return '<option value="' + esc(v) + '"' + (String(v) === String(actual) ? ' selected' : '') + '>' + esc(t) + '</option>';
        }).join('');
    }

    // ------------------------------------------------------------ acción

    var Crm = AbstractAction.extend({
        template: 'adt_flota_360.Crm',
        hasControlPanel: false,

        events: {
            'click [data-vista]': '_onVista',
            'click [data-modo]': '_onModo',
            'click [data-filtro]': '_onFiltro',
            'click [data-kpi]': '_onKpi',
            'input [data-ref="buscar"]': '_onBuscar',
            'change [data-ref="asesora"]': '_onAsesora',
            'change [data-ref="canal"]': '_onCanal',
            'click [data-action="recargar"]': '_onRecargar',
            'click [data-action="nueva"]': '_onNueva',
            'click [data-action="mas"]': '_onMas',
            'click [data-abrir]': '_onAbrir',
            'keydown [data-abrir]': '_onAbrirTecla',
            // arrastrar y soltar en el tablero
            'dragstart [data-card]': '_onDragStart',
            'dragend [data-card]': '_onDragEnd',
            'dragover [data-col]': '_onDragOver',
            'dragleave [data-col]': '_onDragLeave',
            'drop [data-col]': '_onDrop',
            // ficha
            'click [data-action="cerrar-ficha"]': '_cerrarFicha',
            'click .adt_fcrm__drawer-backdrop': '_cerrarFicha',
            'click [data-tab]': '_onTab',
            'click [data-mover]': '_onMover',
            'click [data-lead-accion]': '_onLeadAccion',
            'click [data-action="perder"]': '_onPerder',
            'click [data-action="reabrir"]': '_onReabrir',
            'click [data-action="duplicado"]': '_onAbrirDuplicado',
            'click [data-prioridad]': '_onPrioridad',
            'input [data-campo]': '_onCampo',
            'change [data-campo]': '_onCampo',
            'click [data-action="guardar"]': '_onGuardar',
            'submit [data-form="nota"]': '_onNota',
            'click [data-nota-tipo]': '_onNotaTipo',
            'submit [data-form="actividad"]': '_onActividad',
            'change [data-ref="act-tipo"]': '_onActividadTipo',
            'click [data-hecha]': '_onHecha',
            // modal
            'click [data-modal-close]': '_cerrarModal',
            'click [data-action="confirmar"]': '_onConfirmar',
        },

        init: function () {
            this._super.apply(this, arguments);
            this.vista = 'abiertas';
            this.modo = 'tablero';
            this.filtro = '';
            this.busqueda = '';
            this.asesora = '';
            this.canal = '';
            this.data = null;
            this.kpis = null;
            this.items = [];
            this.cat = null;            // catálogos de los formularios
            this.ficha = null;          // {id, data, tab}
            this.cambios = {};          // datos del prospecto modificados y sin guardar
            this.notaTipo = 'nota';
            this.modal = null;
            this.arrastrando = null;
            this._onTeclaGlobal = this._onTecla.bind(this);
            this._buscarDiferido = _.debounce(this._cargar.bind(this, false), 300);
        },

        start: function () {
            document.addEventListener('keydown', this._onTeclaGlobal);
            return Promise.all([this._super.apply(this, arguments), this._cargar(false)]);
        },

        destroy: function () {
            document.removeEventListener('keydown', this._onTeclaGlobal);
            $('body').removeClass('adt_fcrm--lock');
            this._super.apply(this, arguments);
        },

        // ------------------------------------------------------------ datos

        _llamar: function (method, kwargs) {
            return this._rpc({model: MODELO, method: method, kwargs: kwargs || {}}, {shadow: true});
        },
        _ref: function (n) {
            return this.$('[data-ref="' + n + '"]');
        },
        _avisar: function (msg, tipo) {
            this.displayNotification({type: tipo || 'info', message: msg, sticky: false});
        },
        _esTablero: function () {
            return this.modo === 'tablero' && this.vista === 'abiertas';
        },
        _catalogos: function () {
            var self = this;
            if (this.cat) {
                return Promise.resolve(this.cat);
            }
            return this._llamar('crm_catalogos').then(function (c) {
                self.cat = c;
                return c;
            });
        },

        _cargar: function (masItems) {
            var self = this;
            var kw = {vista: this.vista, modo: this.modo, busqueda: this.busqueda, asesora: this.asesora || null,
                canal: this.canal || null, filtro: this.filtro || null, offset: masItems ? this.items.length : 0};
            if (!masItems) {
                this._ref('lista').addClass('is-loading');
            }
            var tablero = this._llamar('crm_tablero', kw);
            var kpis = masItems ? Promise.resolve(this.kpis) : this._llamar('crm_indicadores', {asesora: this.asesora || null});
            return Promise.all([tablero, kpis]).then(function (r) {
                var data = r[0];
                if (!data.instalado) {
                    self._renderNoInstalado();
                    return;
                }
                self.data = data;
                self.kpis = r[1];
                self.items = masItems ? self.items.concat(data.items || []) : (data.items || []);
                self._renderCabecera();
                self._renderLista();
            }).guardedCatch(function (err) {
                self._ref('lista').removeClass('is-loading').html(self._htmlVacio('fa-exclamation-triangle',
                    'No se pudo cargar', mensajeError(err, 'Intenta de nuevo.')));
            });
        },

        _recargarTodo: function () {
            var self = this;
            return this._cargar(false).then(function () {
                if (self.ficha) {
                    return self._abrirFicha(self.ficha.id, self.ficha.tab);
                }
            });
        },

        _renderNoInstalado: function () {
            this.$('.adt_fcrm__top').addClass('is-empty');
            this._ref('kpis').empty();
            this._ref('etapas').empty();
            this.$('.adt_fcrm__toolbar, [data-action="nueva"], .adt_fcrm__modes').addClass('d-none');
            this._ref('lista').removeClass('is-loading').html(this._htmlVacio('fa-plug', 'El CRM comercial no está disponible',
                'Instala el módulo adt_crm y pide acceso a Ventas para ver las oportunidades.'));
        },

        // ------------------------------------------------------------ cabecera

        _renderCabecera: function () {
            var self = this;
            var d = this.data;
            var k = this.kpis || {};
            this.$('[data-action="nueva"]').toggleClass('d-none', !d.puede_crear);
            this.$('[data-modo]').each(function () {
                this.classList.toggle('is-active', this.getAttribute('data-modo') === self.modo);
            });
            var kpi = function (clave, icono, valor, texto, tono, detalle) {
                return '<button type="button" class="adt_fcrm__kpi is-' + tono + '" data-kpi="' + clave + '">' +
                    '<span class="adt_fcrm__kpi-icon"><i class="fa ' + icono + '"></i></span>' +
                    '<span class="adt_fcrm__kpi-body"><b>' + valor + '</b><span>' + esc(texto) + '</span>' +
                    (detalle ? '<em>' + esc(detalle) + '</em>' : '') + '</span></button>';
            };
            var vencidas = k.actividades_vencidas || 0;
            this._ref('kpis').html(
                kpi('abiertas', 'fa-filter', k.abiertas || 0, 'Oportunidades abiertas', 'primary', dinero(k.monto_abierto) + ' en simulaciones') +
                kpi('nuevas', 'fa-user-plus', k.nuevas_30 || 0, 'Nuevas (30 días)', 'info', '') +
                kpi('ganadas', 'fa-trophy', k.ganadas_30 || 0, 'Ganadas (30 días)', 'ok', (k.perdidas_30 || 0) + ' perdidas') +
                kpi('conversion', 'fa-line-chart', (k.conversion_90 || 0) + '%', 'Conversión (90 días)', 'neutral', 'ganadas / cerradas') +
                kpi('sin_contactar', 'fa-phone', k.sin_contactar || 0, 'Sin contactar', k.sin_contactar ? 'atencion' : 'neutral', (k.estancadas || 0) + ' estancadas') +
                kpi('vencidas', 'fa-clock-o', vencidas, 'Actividades vencidas', vencidas ? 'critico' : 'neutral', (k.actividades_hoy || 0) + ' para hoy'));

            var tab = function (v, texto, n, extra) {
                return '<button type="button" role="tab" class="adt_fcrm__stage' + (self.vista === v ? ' is-active' : '') +
                    (extra ? ' ' + extra : '') + '" data-vista="' + v + '"><i class="fa ' + (ICONO_ETAPA[v] || 'fa-circle') + '"></i>' +
                    '<span>' + esc(texto) + '</span><b>' + n + '</b></button>';
            };
            var abiertas = d.etapas.filter(function (e) { return !e.ganada; });
            this._ref('etapas').html(
                tab('abiertas', 'Todas abiertas', d.conteos.abiertas) +
                '<span class="adt_fcrm__stage-sep"></span>' +
                abiertas.map(function (e, i) {
                    return (i ? '<span class="adt_fcrm__stage-arrow"><i class="fa fa-angle-right"></i></span>' : '') +
                        tab(e.clave, (i + 1) + '. ' + e.nombre, e.n);
                }).join('') +
                '<span class="adt_fcrm__stage-sep"></span>' +
                tab('ganadas', 'Ganadas', d.conteos.ganadas, 'is-ok') +
                tab('perdidas', 'Perdidas', d.conteos.perdidas, 'is-muted'));

            var $a = this._ref('asesora');
            $a.toggleClass('d-none', !d.ve_todo);
            if (d.ve_todo) {
                this._catalogos().then(function (c) {
                    $a.html('<option value="">Todas las asesoras</option><option value="yo">Mis oportunidades</option>' +
                        '<option value="ninguna">Sin asesora</option>' + opciones(c.usuarios, ''));
                    $a.val(self.asesora);
                });
            }
            var $c = this._ref('canal');
            $c.html(opciones(d.canales, this.canal, 'Todos los canales'));

            var cerradas = this.vista === 'ganadas' || this.vista === 'perdidas';
            this._ref('filtros').html(cerradas ? '' : FILTROS.map(function (f) {
                return '<button type="button" class="adt_fcrm__chip' + (self.filtro === f[0] ? ' is-active' : '') + '" data-filtro="' + f[0] + '">' +
                    esc(f[1]) + '</button>';
            }).join(''));
        },

        // ------------------------------------------------------------ tablero y lista

        _htmlVacio: function (icono, titulo, texto) {
            return '<div class="adt_fcrm__empty"><span class="adt_fcrm__empty-icon"><i class="fa ' + icono + '"></i></span>' +
                '<div class="adt_fcrm__empty-title">' + esc(titulo) + '</div><div class="adt_fcrm__muted">' + esc(texto) + '</div></div>';
        },

        _renderLista: function () {
            var $l = this._ref('lista').removeClass('is-loading');
            if (this._esTablero() && this.data.columnas) {
                $l.html(this._htmlTablero());
                return;
            }
            if (!this.items.length) {
                $l.html(this.busqueda
                    ? this._htmlVacio('fa-search', 'Sin resultados', 'Nada coincide con «' + this.busqueda + '».')
                    : this._htmlVacio('fa-inbox', 'No hay oportunidades aquí', 'Cambia de etapa o de filtro.'));
                return;
            }
            var self = this;
            var cerradas = this.vista === 'ganadas' || this.vista === 'perdidas';
            $l.html(
                '<div class="adt_fcrm__list-meta">' + plural(this.data.total, 'oportunidad', 'oportunidades') + '</div>' +
                '<div class="adt_fcrm__table-wrap"><table class="adt_fcrm__table"><thead><tr>' +
                    '<th>Prospecto</th><th>Moto</th><th>Etapa</th><th>Canal</th><th>Asesora</th>' +
                    (cerradas ? '<th>Cerrada</th>' + (this.vista === 'perdidas' ? '<th>Motivo</th>' : '') : '<th>Próxima acción</th><th>Alertas</th>') +
                    '<th class="is-num">Monto</th><th></th></tr></thead><tbody>' +
                    this.items.map(function (i) { return self._htmlFila(i, cerradas); }).join('') +
                '</tbody></table></div>' +
                (this.data.hay_mas ? '<button type="button" class="adt_fcrm__btn is-ghost is-block" data-action="mas">Cargar más</button>' : ''));
        },

        _htmlTablero: function () {
            var self = this;
            var editable = this.data.puede_editar;
            return '<div class="adt_fcrm__board">' + this.data.columnas.map(function (c) {
                return '<section class="adt_fcrm__col" data-col="' + c.clave + '">' +
                    '<header class="adt_fcrm__col-head"><i class="fa ' + (ICONO_ETAPA[c.clave] || 'fa-circle') + '"></i>' +
                        '<b>' + esc(c.nombre) + '</b><span class="adt_fcrm__col-n">' + c.n + '</span>' +
                        '<span class="adt_fcrm__col-monto">' + (c.monto ? dinero(c.monto) : '') + '</span></header>' +
                    '<div class="adt_fcrm__col-body">' +
                        (c.items.length ? c.items.map(function (i) { return self._htmlTarjeta(i, editable); }).join('')
                            : '<div class="adt_fcrm__col-empty">Sin oportunidades</div>') +
                        (c.hay_mas ? '<button type="button" class="adt_fcrm__link adt_fcrm__col-more" data-vista="' + c.clave + '">' +
                            'Ver las ' + c.n + ' en lista</button>' : '') +
                    '</div></section>';
            }).join('') + '</div>';
        },

        _htmlTarjeta: function (i, editable) {
            var a = i.actividad;
            return '<article class="adt_fcrm__card' + (i.prioridad !== '0' ? ' is-prioritaria' : '') + '" tabindex="0" data-abrir="' + i.id + '"' +
                    (editable ? ' draggable="true" data-card="' + i.id + '"' : '') + '>' +
                '<div class="adt_fcrm__card-top"><span class="adt_fcrm__card-name">' + esc(i.cliente) + '</span>' +
                    (i.prioridad !== '0' ? '<i class="fa fa-star adt_fcrm__star" title="Prioritaria"></i>' : '') + '</div>' +
                '<div class="adt_fcrm__card-moto"><i class="fa fa-motorcycle"></i> ' + esc(i.moto || 'Moto por definir') + '</div>' +
                '<div class="adt_fcrm__card-tags">' + this._htmlCanal(i) +
                    (i.tipo === 'recompra' ? '<span class="adt_fcrm__tag is-info"><i class="fa fa-refresh"></i> Recompra</span>' : '') +
                    (i.sentinel !== 'sin_reporte' ? '<span class="adt_fcrm__tag is-' + SENTINEL[i.sentinel].tono + '">' + SENTINEL[i.sentinel].texto + '</span>' : '') +
                '</div>' +
                (i.alertas.length ? '<div class="adt_fcrm__card-alerts">' + this._htmlAlertas(i.alertas, 2) + '</div>' : '') +
                '<footer class="adt_fcrm__card-foot">' +
                    (a ? '<span class="adt_fcrm__card-act' + (a.vencida ? ' is-vencida' : (a.hoy ? ' is-hoy' : '')) + '" title="' + esc(a.resumen) + '">' +
                        '<i class="fa ' + esc(a.icono) + '"></i> ' + (a.hoy ? 'Hoy' : fecha(a.fecha)) + '</span>'
                        : '<span class="adt_fcrm__muted">' + i.dias_etapa + ' d en la etapa</span>') +
                    (i.monto ? '<span class="adt_fcrm__card-monto">' + dinero(i.monto) + '</span>' : '') +
                    (i.asesora ? '<span class="adt_fcrm__avatar is-xs" title="' + esc(i.asesora) + '">' + esc(iniciales(i.asesora)) + '</span>'
                        : '<span class="adt_fcrm__avatar is-xs is-none" title="Sin asesora"><i class="fa fa-user-times"></i></span>') +
                '</footer></article>';
        },

        _htmlCanal: function (i) {
            return i.canal ? '<span class="adt_fcrm__tag is-canal is-' + i.canal + '"><i class="fa ' + (ICONO_CANAL[i.canal] || 'fa-circle') + '"></i> ' +
                esc(i.canal_texto) + '</span>' : '';
        },

        _htmlAlertas: function (alertas, max) {
            if (!alertas || !alertas.length) {
                return '<span class="adt_fcrm__muted">—</span>';
            }
            var vis = alertas.slice(0, max || 3);
            return '<div class="adt_fcrm__alerts">' + vis.map(function (a) {
                return '<span class="adt_fcrm__tag is-' + a.nivel + '">' + esc(a.texto) + '</span>';
            }).join('') + (alertas.length > vis.length ? '<span class="adt_fcrm__tag">+' + (alertas.length - vis.length) + '</span>' : '') + '</div>';
        },

        _htmlFila: function (i, cerradas) {
            var abrir = ' data-abrir="' + i.id + '"';
            var a = i.actividad;
            return '<tr' + abrir + ' tabindex="0">' +
                '<td><div class="adt_fcrm__who"><span class="adt_fcrm__avatar">' + esc(iniciales(i.cliente)) + '</span><div>' +
                    '<div class="adt_fcrm__who-name">' + esc(i.cliente) + (i.prioridad !== '0' ? ' <i class="fa fa-star adt_fcrm__star"></i>' : '') + '</div>' +
                    '<div class="adt_fcrm__muted">' + esc([i.documento, i.telefono].filter(Boolean).join(' · ') || '—') + '</div></div></div></td>' +
                '<td>' + esc(i.moto || '—') + '</td>' +
                '<td>' + this._htmlEtapaBadge(i) + (cerradas ? '' : '<div class="adt_fcrm__muted">' + i.dias_etapa + ' d en la etapa</div>') + '</td>' +
                '<td>' + (this._htmlCanal(i) || '<span class="adt_fcrm__muted">—</span>') + '</td>' +
                '<td>' + (i.asesora ? '<span class="adt_fcrm__person"><span class="adt_fcrm__avatar is-xs">' + esc(iniciales(i.asesora)) + '</span>' + esc(i.asesora) + '</span>'
                    : '<span class="adt_fcrm__warn"><i class="fa fa-user-times"></i> Sin asesora</span>') + '</td>' +
                (cerradas
                    ? '<td>' + (i.cerrado ? fechaHora(i.cerrado) : '—') + '</td>' + (this.vista === 'perdidas' ? '<td>' + esc(i.motivo_perdida || '—') + '</td>' : '')
                    : '<td>' + (a ? '<div class="' + (a.vencida ? 'adt_fcrm__crit' : '') + '"><i class="fa ' + esc(a.icono) + '"></i> ' + esc(a.resumen) + '</div>' +
                        '<div class="adt_fcrm__muted">' + (a.hoy ? 'hoy' : fecha(a.fecha)) + '</div>' : '<span class="adt_fcrm__muted">—</span>') + '</td>' +
                      '<td>' + this._htmlAlertas(i.alertas, 2) + '</td>') +
                '<td class="is-num">' + (i.monto ? dinero(i.monto) : '<span class="adt_fcrm__muted">—</span>') + '</td>' +
                '<td class="is-actions"><i class="fa fa-chevron-right adt_fcrm__muted"></i></td></tr>';
        },

        _htmlEtapaBadge: function (i) {
            if (i.perdida) {
                return '<span class="adt_fcrm__badge is-critico"><i class="fa fa-times-circle"></i> Perdida</span>';
            }
            var tono = i.etapa === 'ganado' ? 'ok' : (i.etapa === 'aprobado' ? 'ok' : (i.etapa === 'nuevo' ? 'atencion' : 'info'));
            return '<span class="adt_fcrm__badge is-' + tono + '"><i class="fa ' + (ICONO_ETAPA[i.etapa] || 'fa-circle') + '"></i> ' + esc(i.etapa_texto) + '</span>';
        },

        // ------------------------------------------------------------ arrastrar y soltar

        _onDragStart: function (ev) {
            var e = ev.originalEvent;
            this.arrastrando = parseInt(ev.currentTarget.getAttribute('data-card'), 10);
            e.dataTransfer.effectAllowed = 'move';
            e.dataTransfer.setData('text/plain', String(this.arrastrando));
            ev.currentTarget.classList.add('is-dragging');
        },
        _onDragEnd: function (ev) {
            ev.currentTarget.classList.remove('is-dragging');
            this.$('.adt_fcrm__col.is-over').removeClass('is-over');
            this.arrastrando = null;
        },
        _onDragOver: function (ev) {
            if (!this.arrastrando) {
                return;
            }
            ev.preventDefault();
            ev.originalEvent.dataTransfer.dropEffect = 'move';
            ev.currentTarget.classList.add('is-over');
        },
        _onDragLeave: function (ev) {
            if (!ev.currentTarget.contains(ev.originalEvent.relatedTarget)) {
                ev.currentTarget.classList.remove('is-over');
            }
        },
        _onDrop: function (ev) {
            ev.preventDefault();
            var id = this.arrastrando;
            var clave = ev.currentTarget.getAttribute('data-col');
            ev.currentTarget.classList.remove('is-over');
            this.arrastrando = null;
            if (!id) {
                return;
            }
            var col = _.find(this.data.columnas, function (c) { return _.findWhere(c.items, {id: id}); });
            if (col && col.clave === clave) {
                return;
            }
            // Movimiento optimista: la tarjeta pasa a la columna y luego se recarga con los datos reales.
            var $card = this.$('[data-card="' + id + '"]');
            $(ev.currentTarget).find('.adt_fcrm__col-body').prepend($card);
            this._mover([id], clave);
        },

        _mover: function (ids, clave) {
            var self = this;
            return this._llamar('crm_mover', {ids: ids, clave: clave}).then(function () {
                var etapa = _.findWhere(self.data.etapas, {clave: clave});
                self._avisar('Movida a «' + (etapa ? etapa.nombre : clave) + '».', 'success');
                return self._recargarTodo();
            }).guardedCatch(function (err) {
                self._avisar(mensajeError(err, 'No se pudo mover.'), 'danger');
                return self._recargarTodo();
            });
        },

        // ------------------------------------------------------------ ficha lateral

        _abrirFicha: function (id, tab) {
            var self = this;
            var misma = this.ficha && this.ficha.id === id;
            this.ficha = {id: id, data: misma ? this.ficha.data : null, tab: tab || 'resumen'};
            if (!misma) {
                this.cambios = {};
            }
            $('body').addClass('adt_fcrm--lock');
            this._renderFicha();
            return Promise.all([this._llamar('crm_detalle', {lead_id: id}), this._catalogos()]).then(function (r) {
                if (!self.ficha || self.ficha.id !== id) {
                    return;
                }
                self.ficha.data = r[0];
                self._renderFicha();
            }).guardedCatch(function (err) {
                self._ref('drawer').find('.adt_fcrm__drawer-body').html(self._htmlVacio('fa-exclamation-triangle', 'No se pudo abrir', mensajeError(err, '')));
            });
        },

        _cerrarFicha: function () {
            if (Object.keys(this.cambios).length && !window.confirm('Hay cambios sin guardar en el prospecto. ¿Cerrar igual?')) {
                return;
            }
            this.ficha = null;
            this.cambios = {};
            $('body').removeClass('adt_fcrm--lock');
            this._ref('drawer').removeClass('is-open').empty();
        },

        _renderFicha: function () {
            var f = this.ficha;
            var $w = this._ref('drawer').addClass('is-open');
            if (!f.data) {
                $w.html('<div class="adt_fcrm__drawer-backdrop"></div><aside class="adt_fcrm__drawer"><div class="adt_fcrm__drawer-body">' +
                    '<div class="adt_fcrm__skeleton"><span class="is-title"></span><span></span><span></span><span></span></div></div></aside>');
                return;
            }
            var d = f.data;
            var tabs = [['resumen', 'Resumen', 'fa-id-card-o'], ['prospecto', 'Datos del prospecto', 'fa-user'],
                ['actividades', 'Actividades', 'fa-calendar-check-o'], ['bitacora', 'Bitácora', 'fa-history']];
            var cuerpo = {
                resumen: this._htmlResumen.bind(this), prospecto: this._htmlProspecto.bind(this),
                actividades: this._htmlActividades.bind(this), bitacora: this._htmlBitacora.bind(this),
            }[f.tab](d);
            var scroll = $w.find('.adt_fcrm__drawer-body').scrollTop() || 0;
            var avisos = (d.alerta_cliente ? '<div class="adt_fcrm__note is-critico adt_fcrm__note--band"><i class="fa fa-exclamation-triangle"></i> ' + esc(d.alerta_cliente) + '</div>' : '') +
                (d.duplicado ? '<div class="adt_fcrm__note is-atencion adt_fcrm__note--band"><i class="fa fa-clone"></i> Hay otra oportunidad abierta con el mismo documento o celular: ' +
                    '<button type="button" class="adt_fcrm__link" data-action="duplicado" data-id="' + d.duplicado.id + '">' + esc(d.duplicado.nombre) + '</button>' +
                    (d.duplicado.asesora ? ' (' + esc(d.duplicado.asesora) + ')' : '') + '</div>' : '') +
                (d.perdida ? '<div class="adt_fcrm__note is-critico adt_fcrm__note--band"><i class="fa fa-times-circle"></i> Perdida: ' + esc(d.motivo_perdida || 'sin motivo') + '</div>' : '');
            $w.html(
                '<div class="adt_fcrm__drawer-backdrop"></div>' +
                '<aside class="adt_fcrm__drawer" role="dialog" aria-modal="true">' +
                    '<header class="adt_fcrm__drawer-head">' +
                        '<span class="adt_fcrm__avatar is-lg">' + esc(iniciales(d.cliente)) + '</span>' +
                        '<div class="adt_fcrm__drawer-id">' +
                            '<div class="adt_fcrm__kicker">' + esc(d.nombre) + ' · creada ' + esc(hace(d.creado)) + '</div>' +
                            '<h2>' + esc(d.cliente) + this._htmlEstrella(d) + '</h2>' +
                            '<div class="adt_fcrm__chips-row">' + this._htmlEtapaBadge(d) + this._htmlCanal(d) +
                                (d.tipo === 'recompra' ? '<span class="adt_fcrm__tag is-info"><i class="fa fa-refresh"></i> Recompra</span>' : '') +
                                (d.telefono ? '<a class="adt_fcrm__chip" href="tel:' + esc(d.telefono) + '"><i class="fa fa-phone"></i>' + esc(d.telefono) + '</a>' +
                                    '<a class="adt_fcrm__chip is-wa" target="_blank" rel="noopener" href="' + whatsapp(d.telefono) + '"><i class="fa fa-whatsapp"></i>WhatsApp</a>' : '') +
                            '</div>' +
                        '</div>' +
                        '<div class="adt_fcrm__drawer-actions">' + this._htmlAccionesFicha(d) +
                            '<button type="button" class="adt_fcrm__icon-btn" data-action="cerrar-ficha" title="Cerrar (Esc)"><i class="fa fa-times"></i></button>' +
                        '</div>' +
                    '</header>' +
                    this._htmlPasos(d) + avisos +
                    '<nav class="adt_fcrm__tabs">' + tabs.map(function (t) {
                        var n = t[0] === 'actividades' ? d.actividades.length : (t[0] === 'bitacora' ? d.historial.length : 0);
                        return '<button type="button" class="adt_fcrm__tab' + (t[0] === f.tab ? ' is-active' : '') + '" data-tab="' + t[0] + '">' +
                            '<i class="fa ' + t[2] + '"></i> ' + t[1] + (n ? ' <b>' + n + '</b>' : '') + '</button>';
                    }).join('') + '</nav>' +
                    '<div class="adt_fcrm__drawer-body">' + cuerpo + '</div>' +
                    (f.tab === 'prospecto' && this.data.puede_editar
                        ? '<footer class="adt_fcrm__drawer-foot"><span class="adt_fcrm__muted" data-ref="cambios-txt">' +
                            (Object.keys(this.cambios).length ? 'Hay cambios sin guardar' : 'Sin cambios') + '</span>' +
                            '<button type="button" class="adt_fcrm__btn is-primary" data-action="guardar"' +
                            (Object.keys(this.cambios).length ? '' : ' disabled') + '><i class="fa fa-save"></i> Guardar</button></footer>' : '') +
                '</aside>');
            if (f.tab === 'prospecto') {
                $w.find('.adt_fcrm__drawer-body').scrollTop(scroll);
            }
        },

        _htmlEstrella: function (d) {
            if (!this.data.puede_editar) {
                return d.prioridad !== '0' ? ' <i class="fa fa-star adt_fcrm__star"></i>' : '';
            }
            var activa = d.prioridad !== '0';
            return ' <button type="button" class="adt_fcrm__star-btn' + (activa ? ' is-on' : '') + '" data-prioridad="' + (activa ? '0' : '1') + '" title="' +
                (activa ? 'Quitar prioridad' : 'Marcar como prioritaria') + '"><i class="fa ' + (activa ? 'fa-star' : 'fa-star-o') + '"></i></button>';
        },

        _htmlAccionesFicha: function (d) {
            var edit = this.data.puede_editar;
            var html = '<button type="button" class="adt_fcrm__icon-btn" data-lead-accion="formulario" title="Abrir en el CRM de Odoo"><i class="fa fa-external-link"></i></button>';
            if (!edit) {
                return html;
            }
            if (d.perdida) {
                return html + '<button type="button" class="adt_fcrm__btn" data-action="reabrir"><i class="fa fa-undo"></i> Reabrir</button>';
            }
            if (d.ganada) {
                return html;
            }
            return html +
                '<button type="button" class="adt_fcrm__btn is-danger-ghost" data-action="perder"><i class="fa fa-times"></i> Perdida</button>' +
                '<button type="button" class="adt_fcrm__btn is-primary" data-lead-accion="simular"><i class="fa fa-calculator"></i> Simular</button>';
        },

        _htmlPasos: function (d) {
            var etapas = this.cat ? this.cat.etapas : [];
            var actual = _.findIndex(etapas, function (e) { return e.clave === d.etapa; });
            var mover = this.data.puede_editar && !d.ganada && !d.perdida;
            return '<ol class="adt_fcrm__steps' + (d.perdida ? ' is-perdida' : '') + '">' + etapas.map(function (e, j) {
                var estado = j < actual || d.ganada ? 'is-hecho' : (j === actual ? 'is-actual' : 'is-pendiente');
                var clic = mover && !e.ganada && j !== actual;
                return '<li class="' + estado + '">' +
                    (clic ? '<button type="button" class="adt_fcrm__step-dot" data-mover="' + e.clave + '" title="Mover a «' + esc(e.nombre) + '»">'
                        : '<span class="adt_fcrm__step-dot">') +
                    (j < actual || d.ganada ? '<i class="fa fa-check"></i>' : '<i class="fa ' + (ICONO_ETAPA[e.clave] || 'fa-circle') + '"></i>') +
                    (clic ? '</button>' : '</span>') +
                    '<span class="adt_fcrm__step-txt"><b>' + esc(e.nombre) + '</b></span></li>';
            }).join('') + '</ol>';
        },

        // ---- pestaña Resumen

        _htmlResumen: function (d) {
            var p = d.proceso;
            var edit = this.data.puede_editar && !d.perdida;
            var prox = d.actividades[0];
            var sims = p.simulaciones || [];
            var sim = sims[0];
            var proxima = '<section class="adt_fcrm__panel adt_fcrm__next' + (prox ? (prox.vencida ? ' is-vencida' : ' is-ready') : '') + '">' +
                '<div class="adt_fcrm__next-head"><span class="adt_fcrm__next-icon"><i class="fa ' + (prox ? esc(prox.icono) : 'fa-flag-o') + '"></i></span><div>' +
                '<div class="adt_fcrm__label">Próxima acción</div>' +
                (prox ? '<b>' + esc(prox.resumen || prox.tipo) + '</b><div class="adt_fcrm__muted">' + esc(prox.tipo) + ' · ' +
                    (prox.vencida ? '<span class="adt_fcrm__crit">venció el ' + fecha(prox.fecha) + '</span>' : (prox.hoy ? 'hoy' : fecha(prox.fecha))) +
                    (prox.responsable ? ' · ' + esc(prox.responsable) : '') + '</div>'
                    : '<b>Sin próxima acción</b><div class="adt_fcrm__muted">Programa una llamada, visita o el envío de la simulación.</div>') +
                '</div><span class="adt_fcrm__spacer"></span>' +
                (edit && !d.ganada ? (prox ? '<button type="button" class="adt_fcrm__btn is-success is-sm" data-hecha="' + prox.id + '"><i class="fa fa-check"></i> Hecha</button>' : '') +
                    '<button type="button" class="adt_fcrm__btn is-sm" data-tab="actividades"><i class="fa fa-plus"></i> Programar</button>' : '') +
                '</div></section>';

            var simulacion = sim
                ? '<div class="adt_fcrm__sim"><div><b>' + esc(sim.vehiculo || '') + '</b><div class="adt_fcrm__muted">' + esc(sim.nombre) + ' · ' + fechaHora(sim.fecha) + '</div></div>' +
                    '<dl class="adt_fcrm__sim-nums">' +
                        dato('Inicial', dineroExacto(sim.cuota_inicial)) + dato('Plazo', sim.plazo_meses + ' meses') +
                        dato('Cuota diaria', dineroExacto(sim.cuota_diaria)) + dato('Cuota semanal', dineroExacto(sim.cuota_semanal)) +
                        dato('Cuota mensual', dineroExacto(sim.cuota_mensual)) +
                    '</dl></div>' + (sims.length > 1 ? '<button type="button" class="adt_fcrm__link" data-lead-accion="simulaciones">Ver las ' + sims.length + ' simulaciones</button>' : '')
                : '<div class="adt_fcrm__muted">Aún no se ha simulado el financiamiento.</div>';

            var paso = function (icono, titulo, estado, tono, cuerpo, acciones) {
                return '<li class="adt_fcrm__proc is-' + tono + '"><span class="adt_fcrm__proc-icon"><i class="fa ' + icono + '"></i></span>' +
                    '<div class="adt_fcrm__proc-main"><div class="adt_fcrm__proc-title">' + esc(titulo) +
                    (estado ? ' <span class="adt_fcrm__tag is-' + tono + '">' + esc(estado) + '</span>' : '') + '</div>' +
                    (cuerpo ? '<div class="adt_fcrm__muted">' + cuerpo + '</div>' : '') + '</div>' +
                    '<div class="adt_fcrm__proc-actions">' + (acciones || '') + '</div></li>';
            };
            var sent = SENTINEL[p.sentinel.estado] || SENTINEL.sin_reporte;
            var proceso = '<ul class="adt_fcrm__procs">' +
                paso('fa-user', 'Cliente', d.cliente_id ? 'Registrado' : 'Por registrar', d.cliente_id ? 'ok' : 'neutral',
                    d.cliente_id ? esc(d.cliente_nombre) : 'Se registra con el DNI/CE y los nombres del prospecto.',
                    d.cliente_id ? '<button type="button" class="adt_fcrm__icon-btn" data-lead-accion="cliente" title="Abrir el cliente"><i class="fa fa-external-link"></i></button>'
                        : (edit ? '<button type="button" class="adt_fcrm__btn is-sm" data-lead-accion="crear_cliente"><i class="fa fa-user-plus"></i> Crear cliente</button>' : '')) +
                paso('fa-calculator', 'Simulación', sims.length ? plural(sims.length, 'simulación', 'simulaciones') : '', sims.length ? 'ok' : 'neutral', '', '') +
                paso('fa-search', 'Sentinel', sent.texto.replace('Sentinel ', ''), sent.tono,
                    p.sentinel.fecha ? 'Consultado el ' + fecha(p.sentinel.fecha) : (d.prospecto.documento ? 'Se enlaza solo al consultar el documento en Sentinel.' : 'Falta el documento.'),
                    p.sentinel.id ? '<button type="button" class="adt_fcrm__icon-btn" data-lead-accion="sentinel" title="Ver reporte"><i class="fa fa-external-link"></i></button>' : '') +
                paso('fa-folder-open-o', 'Expediente', p.expediente ? p.expediente.estado : '', p.expediente ? (p.expediente.estado === 'Rechazado' ? 'critico' : 'info') : 'neutral',
                    p.expediente ? esc(p.expediente.nombre) : 'Lo sube la asesora desde la app o se crea aquí.',
                    p.expediente || edit ? '<button type="button" class="adt_fcrm__btn is-sm" data-lead-accion="expediente"><i class="fa ' +
                        (p.expediente ? 'fa-external-link"></i> Abrir' : 'fa-plus"></i> Crear') + '</button>' : '') +
                paso('fa-credit-card', 'Cuenta comercial', p.cuenta ? p.cuenta.estado : '', p.cuenta ? 'ok' : 'neutral',
                    p.cuenta ? esc(p.cuenta.nombre) : 'Al pasar a «en curso» la oportunidad queda ganada.',
                    p.cuenta ? '<button type="button" class="adt_fcrm__icon-btn" data-lead-accion="cuenta" title="Abrir la cuenta"><i class="fa fa-external-link"></i></button>' : '') +
                '</ul>';

            var pr = d.prospecto;
            var origen = d.origen;
            return proxima +
                '<div class="adt_fcrm__cols">' +
                    '<section class="adt_fcrm__panel"><h3 class="adt_fcrm__panel-title"><i class="fa fa-calculator"></i> Última simulación' +
                        '<span class="adt_fcrm__spacer"></span>' + (d.monto ? '<span class="adt_fcrm__badge is-info">' + dineroExacto(d.monto) + ' a financiar</span>' : '') + '</h3>' +
                        simulacion + '</section>' +
                    '<section class="adt_fcrm__panel"><h3 class="adt_fcrm__panel-title"><i class="fa fa-id-card-o"></i> Prospecto</h3>' +
                        '<dl class="adt_fcrm__grid">' +
                            dato(pr.tipo_documento || 'Documento', esc(pr.documento)) + dato('Celular', esc(pr.celular)) +
                            dato('Moto de interés', esc(d.moto)) + dato('Asesora', esc(d.asesora)) +
                            dato('Inicial disponible', pr.inicial ? dineroExacto(pr.inicial) : '') + dato('Ingreso mensual', pr.ingreso ? dineroExacto(pr.ingreso) : '') +
                            dato('Canal', esc(d.canal_texto)) + dato('Referido por', esc(d.referido_por)) +
                            (origen.campana || origen.medio ? dato('Campaña', esc([origen.campana, origen.medio].filter(Boolean).join(' · '))) : '') +
                        '</dl>' + (pr.notas ? '<div class="adt_fcrm__notes">' + esc(pr.notas) + '</div>' : '') + '</section>' +
                '</div>' +
                '<section class="adt_fcrm__panel"><h3 class="adt_fcrm__panel-title"><i class="fa fa-road"></i> Proceso de financiamiento</h3>' + proceso + '</section>';
        },

        // ---- pestaña Datos del prospecto

        _htmlProspecto: function (d) {
            var c = this.cat;
            var pr = _.extend({}, d.prospecto, this.cambios);
            var edit = this.data.puede_editar;
            var dis = edit ? '' : ' disabled';
            var sucio = this.cambios;
            var campo = function (clave, etiqueta, tipo, extra) {
                extra = extra || {};
                var v = pr[clave];
                var cls = (extra.ancho ? 'is-wide' : '') + (clave in sucio ? ' is-dirty' : '');
                var input;
                if (tipo === 'sel') {
                    input = '<select data-campo="' + clave + '"' + dis + '>' + opciones(extra.opciones, v, extra.vacio || '—') + '</select>';
                } else if (tipo === 'text') {
                    input = '<textarea rows="3" data-campo="' + clave + '"' + dis + '>' + esc(v || '') + '</textarea>';
                } else {
                    input = '<input type="' + (tipo === 'num' ? 'number' : 'text') + '"' + (tipo === 'num' ? ' min="0" step="0.01"' : '') +
                        ' data-campo="' + clave + '" value="' + esc(v === false || v === null || v === undefined ? '' : v) + '"' +
                        (extra.ph ? ' placeholder="' + esc(extra.ph) + '"' : '') + dis + '/>';
                }
                return '<label class="' + cls + '">' + esc(etiqueta) + input + '</label>';
            };
            return '<section class="adt_fcrm__panel"><h3 class="adt_fcrm__panel-title"><i class="fa fa-id-card-o"></i> Identificación' +
                    '<span class="adt_fcrm__spacer"></span>' +
                    (edit && pr.documento ? '<button type="button" class="adt_fcrm__btn is-sm" data-lead-accion="consultar" title="Completa los nombres con RENIEC / Migraciones">' +
                        '<i class="fa fa-search"></i> Consultar documento</button>' : '') + '</h3>' +
                    '<div class="adt_fcrm__form-grid">' +
                        campo('documento', 'DNI / CE', 'char', {ph: '8 dígitos (DNI) o 9 a 12 (CE)'}) + campo('celular', 'Celular', 'char', {ph: '9 dígitos'}) +
                        campo('nombres', 'Nombres', 'char') + campo('email', 'Correo', 'char') +
                        campo('apellido_paterno', 'Apellido paterno', 'char') + campo('apellido_materno', 'Apellido materno', 'char') +
                    '</div></section>' +
                '<section class="adt_fcrm__panel"><h3 class="adt_fcrm__panel-title"><i class="fa fa-motorcycle"></i> Interés y capacidad de pago</h3>' +
                    '<div class="adt_fcrm__form-grid">' +
                        campo('vehiculo_id', 'Moto de interés', 'sel', {opciones: c.vehiculos, vacio: 'Por definir'}) +
                        campo('perfil', 'Perfil', 'sel', {opciones: c.perfiles}) +
                        campo('inicial', 'Inicial disponible (S/)', 'num') + campo('ingreso', 'Ingreso mensual estimado (S/)', 'num') +
                    '</div></section>' +
                '<section class="adt_fcrm__panel"><h3 class="adt_fcrm__panel-title"><i class="fa fa-sliders"></i> Gestión</h3>' +
                    '<div class="adt_fcrm__form-grid">' +
                        campo('user_id', 'Asesora', 'sel', {opciones: c.usuarios, vacio: 'Sin asesora'}) +
                        campo('canal', 'Canal', 'sel', {opciones: c.canales}) +
                        campo('tipo', 'Tipo', 'sel', {opciones: c.tipos}) + '<span></span>' +
                        campo('notas', 'Notas', 'text', {ancho: true}) +
                    '</div></section>';
        },

        _onCampo: function (ev) {
            var el = ev.currentTarget;
            var clave = el.getAttribute('data-campo');
            var original = this.ficha.data.prospecto[clave];
            var v = el.value;
            var igual = String(original === false || original === null || original === undefined ? '' : original) === String(v);
            if (igual) {
                delete this.cambios[clave];
            } else {
                this.cambios[clave] = v;
            }
            $(el).closest('label').toggleClass('is-dirty', !igual);
            var n = Object.keys(this.cambios).length;
            this.$('[data-action="guardar"]').prop('disabled', !n);
            this._ref('cambios-txt').text(n ? 'Hay cambios sin guardar' : 'Sin cambios');
        },

        _onGuardar: function (ev) {
            var self = this;
            var btn = ev.currentTarget;
            btn.disabled = true;
            this._llamar('crm_guardar', {lead_id: this.ficha.id, valores: this.cambios}).then(function () {
                self.cambios = {};
                self._avisar('Prospecto guardado.', 'success');
                return self._recargarTodo();
            }).guardedCatch(function (err) {
                btn.disabled = false;
                self._avisar(mensajeError(err, 'No se pudo guardar.'), 'danger');
            });
        },

        // ---- pestaña Actividades

        _htmlActividades: function (d) {
            var c = this.cat;
            var edit = this.data.puede_editar && d.estado === 'abierta';
            var tipo = c.tipos_actividad[0];
            var form = edit ? '<form class="adt_fcrm__panel adt_fcrm__act-form" data-form="actividad">' +
                '<h3 class="adt_fcrm__panel-title"><i class="fa fa-calendar-plus-o"></i> Programar actividad</h3>' +
                '<div class="adt_fcrm__form-grid">' +
                    '<label>Tipo<select name="tipo_id" data-ref="act-tipo">' + opciones(c.tipos_actividad, tipo && tipo.id) + '</select></label>' +
                    '<label>Fecha<input type="date" name="fecha" value="' + moment().add(tipo ? tipo.dias : 0, 'days').format('YYYY-MM-DD') + '"/></label>' +
                    '<label>Resumen<input type="text" name="resumen" placeholder="Ej.: enviar simulación por WhatsApp"/></label>' +
                    '<label>Responsable<select name="user_id">' + opciones(c.usuarios, d.asesora_id || c.uid) + '</select></label>' +
                    '<label class="is-wide">Nota (opcional)<textarea name="nota" rows="2"></textarea></label>' +
                '</div><div class="adt_fcrm__form-foot"><button type="submit" class="adt_fcrm__btn is-primary"><i class="fa fa-plus"></i> Programar</button></div></form>' : '';
            var lista = d.actividades.length ? '<ul class="adt_fcrm__acts">' + d.actividades.map(function (a) {
                return '<li class="' + (a.vencida ? 'is-vencida' : (a.hoy ? 'is-hoy' : '')) + '">' +
                    '<span class="adt_fcrm__act-icon"><i class="fa ' + esc(a.icono) + '"></i></span>' +
                    '<div class="adt_fcrm__act-main"><b>' + esc(a.resumen || a.tipo) + '</b>' +
                        '<div class="adt_fcrm__muted">' + esc(a.tipo) + ' · ' + (a.vencida ? '<span class="adt_fcrm__crit">venció el ' + fecha(a.fecha) + '</span>'
                            : (a.hoy ? '<span class="adt_fcrm__warn">hoy</span>' : fecha(a.fecha))) + (a.responsable ? ' · ' + esc(a.responsable) : '') + '</div>' +
                        (a.nota ? '<div class="adt_fcrm__act-nota">' + esc(a.nota) + '</div>' : '') + '</div>' +
                    (edit ? '<button type="button" class="adt_fcrm__btn is-success is-sm" data-hecha="' + a.id + '"><i class="fa fa-check"></i> Hecha</button>' : '') +
                '</li>';
            }).join('') + '</ul>' : this._htmlVacio('fa-calendar-o', 'Sin actividades pendientes', edit ? 'Programa la próxima acción con el formulario.' : '');
            return form + '<section class="adt_fcrm__panel"><h3 class="adt_fcrm__panel-title"><i class="fa fa-tasks"></i> Pendientes</h3>' + lista + '</section>';
        },

        _onActividadTipo: function (ev) {
            var tipo = _.findWhere(this.cat.tipos_actividad, {id: parseInt(ev.currentTarget.value, 10)});
            if (tipo) {
                $(ev.currentTarget).closest('form').find('[name="fecha"]').val(moment().add(tipo.dias || 0, 'days').format('YYYY-MM-DD'));
            }
        },

        _onActividad: function (ev) {
            ev.preventDefault();
            var self = this;
            var form = ev.currentTarget;
            var v = {};
            $(form).find('[name]').each(function () { v[this.name] = this.value; });
            var btn = $(form).find('[type="submit"]').prop('disabled', true);
            this._llamar('crm_actividad', {lead_id: this.ficha.id, tipo_id: parseInt(v.tipo_id, 10), fecha: v.fecha || null,
                resumen: v.resumen || null, nota: v.nota || null, user_id: v.user_id ? parseInt(v.user_id, 10) : null}).then(function () {
                self._avisar('Actividad programada.', 'success');
                return self._recargarTodo();
            }).guardedCatch(function (err) {
                btn.prop('disabled', false);
                self._avisar(mensajeError(err, 'No se pudo programar.'), 'danger');
            });
        },

        _onHecha: function (ev) {
            var id = parseInt(ev.currentTarget.getAttribute('data-hecha'), 10);
            var act = _.findWhere(this.ficha.data.actividades, {id: id});
            this.modal = {accion: 'hecha', id: id};
            this._mostrarModal(
                '<div class="adt_fcrm__modal-icon is-ok"><i class="fa fa-check"></i></div>' +
                '<h3 class="adt_fcrm__modal-title">Marcar como hecha</h3>' +
                '<p class="adt_fcrm__modal-text">' + esc(act ? (act.resumen || act.tipo) : '') + '</p>' +
                '<div class="adt_fcrm__form-grid"><label class="is-wide">¿Qué pasó? (opcional)<textarea name="comentario" rows="3" ' +
                    'placeholder="Ej.: le interesa la moto, envía documentos el lunes"></textarea></label></div>' +
                this._htmlPieModal('Marcar hecha', 'is-success'));
        },

        // ---- pestaña Bitácora

        _htmlBitacora: function (d) {
            var self = this;
            var form = this.data.puede_editar ? '<form class="adt_fcrm__panel adt_fcrm__nota-form" data-form="nota">' +
                '<div class="adt_fcrm__seg">' + TIPOS_NOTA.map(function (t) {
                    return '<button type="button" class="' + (self.notaTipo === t[0] ? 'is-active is-info' : '') + '" data-nota-tipo="' + t[0] + '">' +
                        '<i class="fa ' + t[2] + '"></i><span>' + t[1] + '</span></button>';
                }).join('') + '</div>' +
                '<textarea name="texto" rows="2" placeholder="¿Qué conversaste con el prospecto?"></textarea>' +
                '<div class="adt_fcrm__form-foot"><button type="submit" class="adt_fcrm__btn is-primary"><i class="fa fa-paper-plane"></i> Registrar</button></div></form>' : '';
            var tl = d.historial.length ? '<ul class="adt_fcrm__timeline">' + d.historial.map(function (e) {
                return '<li class="is-' + e.tipo + '"><span class="adt_fcrm__tl-dot"><i class="fa ' + (ICONO_EVENTO[e.tipo] || 'fa-circle') + '"></i></span>' +
                    '<div class="adt_fcrm__tl-body"><div class="adt_fcrm__tl-head"><b>' + esc(e.autor || 'Sistema') + '</b>' +
                        '<span class="adt_fcrm__muted" title="' + fechaHora(e.fecha) + '">' + esc(hace(e.fecha)) + '</span></div>' +
                        (e.texto ? '<div class="adt_fcrm__tl-text">' + esc(e.texto).replace(/\n/g, '<br/>') + '</div>' : '') +
                        (e.cambios.length ? '<ul class="adt_fcrm__tl-changes">' + e.cambios.map(function (c) {
                            return '<li><span class="adt_fcrm__muted">' + esc(c.campo) + ':</span> ' + (c.antes ? esc(c.antes) + ' <i class="fa fa-long-arrow-right"></i> ' : '') +
                                '<b>' + esc(c.despues || '—') + '</b></li>';
                        }).join('') + '</ul>' : '') +
                    '</div></li>';
            }).join('') + '</ul>' : this._htmlVacio('fa-history', 'Sin movimientos', '');
            return form + '<section class="adt_fcrm__panel">' + tl + '</section>';
        },

        _onNotaTipo: function (ev) {
            this.notaTipo = ev.currentTarget.getAttribute('data-nota-tipo');
            $(ev.currentTarget).addClass('is-active is-info').siblings().removeClass('is-active is-info');
        },

        _onNota: function (ev) {
            ev.preventDefault();
            var self = this;
            var $t = $(ev.currentTarget).find('[name="texto"]');
            var texto = $t.val().trim();
            if (!texto) {
                $t.trigger('focus');
                return;
            }
            var btn = $(ev.currentTarget).find('[type="submit"]').prop('disabled', true);
            this._llamar('crm_nota', {lead_id: this.ficha.id, texto: texto, tipo: this.notaTipo}).then(function () {
                return self._abrirFicha(self.ficha.id, 'bitacora');
            }).guardedCatch(function (err) {
                btn.prop('disabled', false);
                self._avisar(mensajeError(err, 'No se pudo registrar.'), 'danger');
            });
        },

        // ---- acciones de la ficha

        _onMover: function (ev) {
            this._mover([this.ficha.id], ev.currentTarget.getAttribute('data-mover'));
        },

        _onPrioridad: function (ev) {
            var self = this;
            this._llamar('crm_prioridad', {lead_id: this.ficha.id, prioridad: ev.currentTarget.getAttribute('data-prioridad')})
                .then(function () { return self._recargarTodo(); });
        },

        _onLeadAccion: function (ev) {
            var self = this;
            var accion = ev.currentTarget.getAttribute('data-lead-accion');
            var btn = ev.currentTarget;
            btn.disabled = true;
            return this._llamar('crm_accion', {lead_id: this.ficha.id, accion: accion}).then(function (res) {
                btn.disabled = false;
                if (res.mensaje) {
                    self._avisar(res.mensaje, 'success');
                    return self._recargarTodo();
                }
                if (res.accion && res.accion.target === 'new') {
                    // Asistente de simulación: al cerrarlo se actualiza la ficha.
                    return self.do_action(res.accion, {on_close: function () { self._recargarTodo(); }});
                }
                self.cambios = {};
                self._cerrarFicha();
                return self.do_action(res.accion);
            }).guardedCatch(function (err) {
                btn.disabled = false;
                self._avisar(mensajeError(err, 'No se pudo completar.'), 'danger');
            });
        },

        _onPerder: function () {
            var self = this;
            this._catalogos().then(function (c) {
                self.modal = {accion: 'perder', ids: [self.ficha.id]};
                self._mostrarModal(
                    '<div class="adt_fcrm__modal-icon is-critico"><i class="fa fa-times"></i></div>' +
                    '<h3 class="adt_fcrm__modal-title">Marcar como perdida</h3>' +
                    '<p class="adt_fcrm__modal-text"><b>' + esc(self.ficha.data.cliente) + '</b>. Podrás reabrirla después.</p>' +
                    '<div class="adt_fcrm__form-grid">' +
                        '<label class="is-wide">Motivo<select name="motivo_id">' + opciones(c.motivos, '', 'Elige el motivo') + '</select></label>' +
                        '<label class="is-wide">Comentario (opcional)<textarea name="nota" rows="2"></textarea></label></div>' +
                    self._htmlPieModal('Marcar perdida', 'is-danger'));
            });
        },

        _onReabrir: function () {
            var self = this;
            this._llamar('crm_reabrir', {lead_id: this.ficha.id}).then(function () {
                self._avisar('Oportunidad reabierta.', 'success');
                return self._recargarTodo();
            }).guardedCatch(function (err) {
                self._avisar(mensajeError(err, 'No se pudo reabrir.'), 'danger');
            });
        },

        _onAbrirDuplicado: function (ev) {
            this.cambios = {};
            this._abrirFicha(parseInt(ev.currentTarget.getAttribute('data-id'), 10), 'resumen');
        },

        // ------------------------------------------------------------ nueva oportunidad

        _onNueva: function () {
            var self = this;
            this._catalogos().then(function (c) {
                self.modal = {accion: 'nueva'};
                self._mostrarModal(
                    '<div class="adt_fcrm__modal-icon is-primary"><i class="fa fa-user-plus"></i></div>' +
                    '<h3 class="adt_fcrm__modal-title">Nueva oportunidad</h3>' +
                    '<p class="adt_fcrm__modal-text">Con el DNI o el celular se evita registrar dos veces al mismo prospecto.</p>' +
                    '<div class="adt_fcrm__form-grid">' +
                        '<label>DNI / CE<input type="text" name="documento" placeholder="8 dígitos (DNI) o 9 a 12 (CE)"/></label>' +
                        '<label>Celular<input type="text" name="celular" placeholder="9 dígitos"/></label>' +
                        '<label>Nombres<input type="text" name="nombres"/></label>' +
                        '<label>Apellido paterno<input type="text" name="apellido_paterno"/></label>' +
                        '<label>Moto de interés<select name="vehiculo_id">' + opciones(c.vehiculos, '', 'Por definir') + '</select></label>' +
                        '<label>Canal<select name="canal">' + opciones(c.canales, 'tienda') + '</select></label>' +
                        '<label>Tipo<select name="tipo">' + opciones(c.tipos, 'nueva') + '</select></label>' +
                        '<label>Asesora<select name="user_id">' + opciones(c.usuarios, c.uid, 'Sin asesora') + '</select></label>' +
                        '<label class="is-wide">Notas (opcional)<textarea name="notas" rows="2" placeholder="Ej.: trabaja de mototaxista en SJL, tiene S/ 1,500 de inicial"></textarea></label>' +
                    '</div>' + self._htmlPieModal('Crear oportunidad', 'is-primary'), 'is-wide');
            });
        },

        _crear: function (v, forzar) {
            var self = this;
            return this._llamar('crm_guardar', {valores: v, forzar: !!forzar}).then(function (res) {
                if (res.duplicado) {
                    var dup = res.duplicado;
                    self.modal = {accion: 'duplicado', valores: v, id: dup.id};
                    self._mostrarModal(
                        '<div class="adt_fcrm__modal-icon is-atencion"><i class="fa fa-clone"></i></div>' +
                        '<h3 class="adt_fcrm__modal-title">Este prospecto ya tiene una oportunidad abierta</h3>' +
                        '<p class="adt_fcrm__modal-text"><b>' + esc(dup.nombre) + '</b> · ' + esc(dup.etapa) +
                            (dup.asesora ? ' · ' + esc(dup.asesora) : ' · sin asesora') + '.<br/>Lo normal es continuar esa en lugar de crear otra.</p>' +
                        '<div class="adt_fcrm__modal-error" data-ref="modal-error"></div>' +
                        '<footer class="adt_fcrm__modal-foot"><button type="button" class="adt_fcrm__btn is-ghost" data-action="confirmar" data-forzar="1">Crear otra igual</button>' +
                        '<button type="button" class="adt_fcrm__btn is-primary" data-action="confirmar">Abrir la existente</button></footer>');
                    return;
                }
                self._cerrarModal();
                self._avisar('Oportunidad creada.', 'success');
                self.ficha = {id: res.id, data: null, tab: 'resumen'};
                return self._recargarTodo();
            });
        },

        // ------------------------------------------------------------ modal

        _htmlPieModal: function (boton, clase) {
            return '<div class="adt_fcrm__modal-error" data-ref="modal-error"></div>' +
                '<footer class="adt_fcrm__modal-foot"><button type="button" class="adt_fcrm__btn is-ghost" data-modal-close>Cancelar</button>' +
                '<button type="button" class="adt_fcrm__btn ' + clase + '" data-action="confirmar">' + esc(boton) + '</button></footer>';
        },

        _valoresModal: function () {
            var v = {};
            this._ref('modal').find('[name]').each(function () {
                if (this.value !== '') {
                    v[this.name] = this.value;
                }
            });
            return v;
        },

        _onConfirmar: function (ev) {
            var self = this;
            var m = this.modal;
            if (!m) {
                return;
            }
            var v = this._valoresModal();
            var btn = ev.currentTarget;
            var $error = this._ref('modal').find('[data-ref="modal-error"]');
            var promesa;
            if (m.accion === 'nueva') {
                if (!v.documento && !v.celular && !v.nombres) {
                    $error.text('Indica al menos el documento, el celular o el nombre.');
                    return;
                }
                promesa = this._crear(v, false);
            } else if (m.accion === 'duplicado') {
                if (btn.getAttribute('data-forzar')) {
                    promesa = this._crear(m.valores, true);
                } else {
                    this._cerrarModal();
                    return this._abrirFicha(m.id, 'resumen');
                }
            } else if (m.accion === 'perder') {
                if (!v.motivo_id) {
                    $error.text('Elige el motivo.');
                    return;
                }
                promesa = this._llamar('crm_perder', {ids: m.ids, motivo_id: parseInt(v.motivo_id, 10), nota: v.nota || null}).then(function () {
                    self._cerrarModal();
                    self._avisar('Oportunidad marcada como perdida.', 'success');
                    return self._recargarTodo();
                });
            } else if (m.accion === 'hecha') {
                promesa = this._llamar('crm_actividad_hecha', {actividad_id: m.id, comentario: v.comentario || null}).then(function () {
                    self._cerrarModal();
                    self._avisar('Actividad registrada.', 'success');
                    return self._recargarTodo();
                });
            } else {
                return;
            }
            var texto = btn.innerHTML;
            btn.disabled = true;
            btn.innerHTML = '<i class="fa fa-circle-o-notch fa-spin"></i> Procesando…';
            promesa.then(function () {
                btn.disabled = false;
                btn.innerHTML = texto;
            }).guardedCatch(function (err) {
                btn.disabled = false;
                btn.innerHTML = texto;
                $error.text(mensajeError(err, 'No se pudo completar la acción.'));
            });
        },

        _mostrarModal: function (html, clase) {
            this._ref('modal').addClass('is-open').html(
                '<div class="adt_fcrm__modal-backdrop" data-modal-close></div>' +
                '<div class="adt_fcrm__modal ' + (clase || '') + '" role="dialog" aria-modal="true">' + html + '</div>');
            this._ref('modal').find('select, input, textarea').first().trigger('focus');
        },

        _cerrarModal: function () {
            this.modal = null;
            this._ref('modal').removeClass('is-open').empty();
        },

        _onTecla: function (ev) {
            if (ev.key !== 'Escape') {
                return;
            }
            if (this._ref('modal').hasClass('is-open')) {
                this._cerrarModal();
            } else if (this.ficha) {
                this._cerrarFicha();
            }
        },

        // ------------------------------------------------------------ navegación

        _cambiarVista: function (vista, filtro) {
            this.vista = vista;
            this.filtro = filtro || '';
            this.items = [];
            return this._cargar(false);
        },

        _onVista: function (ev) {
            var v = ev.currentTarget.getAttribute('data-vista');
            // Una etapa sola se ve mejor en lista; «Todas abiertas» vuelve al modo elegido.
            if (v !== this.vista) {
                this._cambiarVista(v, (v === 'ganadas' || v === 'perdidas') ? '' : this.filtro);
            }
        },

        _onModo: function (ev) {
            var m = ev.currentTarget.getAttribute('data-modo');
            if (m === this.modo) {
                return;
            }
            this.modo = m;
            if (m === 'tablero' && this.vista !== 'abiertas') {
                this.vista = 'abiertas';
            }
            this._cargar(false);
        },

        _onFiltro: function (ev) {
            var f = ev.currentTarget.getAttribute('data-filtro');
            this.filtro = this.filtro === f ? '' : f;
            this._cargar(false);
        },

        _onKpi: function (ev) {
            var k = ev.currentTarget.getAttribute('data-kpi');
            if (k === 'ganadas') {
                return this._cambiarVista('ganadas', '');
            }
            if (k === 'sin_contactar' || k === 'vencidas') {
                return this._cambiarVista('abiertas', k);
            }
            this._cambiarVista('abiertas', '');
        },

        _onBuscar: function (ev) {
            this.busqueda = ev.currentTarget.value.trim();
            this._buscarDiferido();
        },

        _onAsesora: function (ev) {
            this.asesora = ev.currentTarget.value;
            this._cargar(false);
        },

        _onCanal: function (ev) {
            this.canal = ev.currentTarget.value;
            this._cargar(false);
        },

        _onRecargar: function () {
            var $i = this.$('[data-action="recargar"] i').addClass('fa-spin');
            this._recargarTodo().finally(function () { $i.removeClass('fa-spin'); });
        },

        _onMas: function () {
            this._cargar(true);
        },

        _onAbrir: function (ev) {
            if (ev.currentTarget.classList.contains('is-dragging')) {
                return;
            }
            this._abrirFicha(parseInt(ev.currentTarget.getAttribute('data-abrir'), 10), 'resumen');
        },

        _onAbrirTecla: function (ev) {
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                this._onAbrir(ev);
            }
        },

        _onTab: function (ev) {
            this.ficha.tab = ev.currentTarget.getAttribute('data-tab');
            this._renderFicha();
            this._ref('drawer').find('.adt_fcrm__drawer-body').scrollTop(0);
        },
    });

    core.action_registry.add('adt_flota_360_crm', Crm);
    return Crm;
});
