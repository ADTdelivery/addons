odoo.define('adt_flota_360.ReporteSat', function (require) {
    'use strict';

    /**
     * Reporte del día de la vista SAT (mezcla para adt_flota_360.Indicadores, con el diseño del CRM).
     *
     * Días     los últimos 10, con cuántas papeletas nuevas trajo cada uno; siempre hay reporte.
     * Cifras   total a pagar, papeletas y placas monitoreadas, de la empresa elegida.
     * Cuadros  nuevas, en riesgo de captura…: cada uno filtra la lista.
     * Lista    placas con papeletas nuevas, las que ya tenían y las que dejaron de figurar.
     * PDF      el formato en papel con lo mismo que se ve en pantalla.
     *
     * El servidor envía el día completo y aquí se filtra, para que buscar sea inmediato.
     */
    var esc = _.escape;
    var ICONOS = {
        reporte: '<path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8l-5-5z"/><path d="M14 3v5h5M9 13h6M9 17h6"/>',
        papeletas: '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>',
        capturas: '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 018 0v3"/>',
        buscar: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
        cerrar: '<path d="M6 6l12 12M18 6L6 18"/>',
        antes: '<path d="M15 5l-7 7 7 7"/>',
        despues: '<path d="M9 5l7 7-7 7"/>',
        imprimir: '<path d="M7 9V4h10v5M7 17H5a2 2 0 01-2-2v-4a2 2 0 012-2h14a2 2 0 012 2v4a2 2 0 01-2 2h-2"/><path d="M7 14h10v6H7z"/>',
        actualizar: '<path d="M20 11a8 8 0 10-2.3 6.3M20 5v6h-6"/>',
        reloj: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
        empresa: '<path d="M4 21V5l8-2v18M12 8h8v13M3 21h18M8 8v.01M8 12v.01M8 16v.01M16 12v.01M16 16v.01"/>',
    };
    // Cuadros que filtran la lista: clave, etiqueta, color cuando hay alguna.
    var CUADROS = [
        ['nueva', 'Papeletas nuevas', 'vencidas'], ['riesgo', 'En riesgo de captura', 'vencidas'],
        ['salieron', 'Dejaron de figurar', 'ok'], ['sin_consultar', 'Placas sin consultar', 'hoy'],
    ];

    function svg(nombre, tam, trazo) {
        return '<svg aria-hidden="true" width="' + (tam || 16) + '" height="' + (tam || 16) + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="' +
            (trazo || 2) + '" stroke-linecap="round" stroke-linejoin="round">' + ICONOS[nombre] + '</svg>';
    }
    function soles(n) {
        return 'S/ ' + (n || 0).toLocaleString('es-PE', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    }
    function plural(n, uno, varios) {
        return (n || 0).toLocaleString('es-PE') + ' ' + (n === 1 ? uno : varios);
    }
    function dia(f) {
        return moment(f, 'YYYY-MM-DD');
    }
    function fecha(f) {
        return f ? dia(f).format('DD/MM/YYYY') : '—';
    }
    function fechaHora(f) {
        return moment.utc(f).local().format('DD/MM/YYYY HH:mm');
    }
    function suma(lista, campo) {
        return lista.reduce(function (a, x) { return a + (x[campo] || 0); }, 0);
    }
    /** Sin tildes, espacios ni guiones: «RP-1001» y «rp1001» son lo mismo. */
    function clave(t) {
        return String(t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^0-9a-z]/gi, '').toLowerCase();
    }
    /** Coactiva o medida cautelar: el SAT ya puede ordenar la captura. */
    function enRiesgo(p) {
        return p.tipo === 'coactiva' || p.tipo === 'cautelar';
    }
    /** Botones de razón social con su cantidad: [{id, name, n}]; id null = todas, '' = sin razón social. */
    function opcionesRazon(razones, filas, elegida) {
        var n = _.countBy(filas, 'razon');
        var lista = [{id: null, name: 'Todas las empresas', n: filas.length}].concat(razones.map(function (r) {
            return {id: r.id, name: r.name, n: n[r.id] || 0};
        }));
        return n[''] || elegida === '' ? lista.concat([{id: '', name: 'Sin razón social', n: n[''] || 0}]) : lista;
    }
    function htmlRazones(opciones, elegida) {
        return '<div class="adt_fcrm__segs" role="group" aria-label="Razón social">' + opciones.map(function (r, i) {
            return '<button type="button" data-razon="' + i + '" aria-pressed="' + (r.id === elegida) + '">' + (i ? svg('empresa', 15) : '') +
                esc(r.name) + '<span class="adt_rep__n">' + r.n + '</span></button>';
        }).join('') + '</div>';
    }
    function cifra(titulo, valor, detalle, clase, enlace) {
        return '<div><span>' + titulo + '</span><b' + (clase ? ' class="' + clase + '"' : '') + '>' + esc(valor) + '</b><span>' + esc(detalle) + '</span>' + (enlace || '') + '</div>';
    }
    function cumple(p, filtro) {
        return filtro === 'nueva' ? p.nueva : enRiesgo(p);
    }

    var events = {
        'click [data-rep-dia]': '_repOnDia',
        'change [data-ref="rep-fecha"]': '_repOnFecha',
        'click [data-rep-filtro]': '_repOnFiltro',
        'change [data-ref="rep-financiera"]': '_repOnFinanciera',
        'input [data-ref="rep-buscar"]': '_repOnBuscar',
        'click [data-action="rep-limpiar"]': '_repOnLimpiar',
        'click [data-action="rep-pdf"]': '_repOnPdf',
    };

    var mixin = {
        _repIniciar: function () {
            this.rep = null;         // datos del día que se ve
            this.repFinanciera = '';
            this.repFiltro = null;   // clave de CUADROS
            this.repBusqueda = '';
        },

        _repPedir: function (f) {
            return this._rpc({model: 'adt.flota360', method: 'reporte_papeletas', kwargs: {fecha: f || false}});
        },

        _repCargar: function (f) {
            var self = this;
            var pedido = this._repSeq = (this._repSeq || 0) + 1;
            this._ref('seccion').addClass('is-cargando');
            return this._repPedir(f).then(function (d) {
                if (pedido === self._repSeq) {
                    self.rep = d;
                    if (self.tab === 'reporte') { self._repRender(); }
                }
            }).guardedCatch(function () {
                if (pedido === self._repSeq) {
                    self._ref('seccion').removeClass('is-cargando');
                }
            });
        },

        // ------------------------------------------------------------ datos

        /** Placas de la empresa, la financiera y la búsqueda (sin el cuadro elegido). */
        _repBase: function () {
            var self = this;
            var q = clave(this.repBusqueda);
            return this.rep.placas.filter(function (g) {
                return (self.razon === null || g.razon === self.razon) &&
                    (!self.repFinanciera || g.financiera === self.repFinanciera) &&
                    (!q || _.some([g.placa, g.cliente, g.modelo].concat(_.pluck(g.papeletas, 'numero'), _.pluck(g.salieron, 'numero')), function (t) {
                        return clave(t).indexOf(q) !== -1;
                    }));
            });
        },

        _repVisibles: function (base) {
            var f = this.repFiltro;
            if (f === 'salieron') {
                return base.filter(function (g) { return g.salieron.length; });
            }
            if (f === 'sin_consultar') {
                var fallidas = _.pluck(this.rep.sin_consultar, 'placa');
                return base.filter(function (g) { return _.contains(fallidas, g.placa); });
            }
            return f ? base.filter(function (g) { return _.some(g.papeletas, function (p) { return cumple(p, f); }); }) : base;
        },

        // ------------------------------------------------------------ pintado

        _repRender: function () {
            var d = this.rep;
            var $r = this._ref('seccion').removeClass('is-cargando');
            if (!d.disponible) {
                $r.html('<div class="adt_fcrm__vacio"><b>Sin reporte</b>El módulo de papeletas SAT (adt_papeletas) no está instalado o no tienes acceso.</div>');
                return;
            }
            if (!this._ref('rep-lista').length) {  // armazón: la búsqueda no pierde el foco al cambiar de día
                $r.html(
                    '<div class="adt_fcrm__head" data-ref="rep-head"></div>' +
                    '<nav class="adt_rep__dias" data-ref="rep-dias" aria-label="Reportes anteriores"></nav>' +
                    '<div class="adt_rep__avisos" data-ref="rep-avisos"></div>' +
                    '<div data-ref="rep-razones"></div>' +
                    '<div class="adt_fcrm__cols"><section class="adt_fcrm__kpis" aria-label="Resumen" data-ref="rep-kpis"></section>' +
                        '<section class="adt_fcrm__atender adt_rep__cuadros"><h2>Toca un cuadro para filtrar la lista</h2><div data-ref="rep-cuadros"></div></section></div>' +
                    '<div class="adt_fcrm__toolbar"><h2>Placas <span data-ref="rep-n"></span></h2><span data-ref="rep-filtro"></span>' +
                        '<div class="adt_fcrm__search">' + svg('buscar') + '<input type="search" class="adt_fcrm__input" data-ref="rep-buscar" autocomplete="off" ' +
                            'aria-label="Buscar en el reporte" placeholder="Buscar placa, cliente o N° de papeleta"/></div>' +
                        '<select class="adt_fcrm__input" data-ref="rep-financiera" aria-label="Financiera"></select></div>' +
                    '<div class="adt_rep__lista" data-ref="rep-lista" aria-live="polite"></div>');
                this._ref('rep-buscar').val(this.repBusqueda);
            }
            this._repRenderCabecera();
            this._repRenderCuerpo();
        },

        _repRenderCabecera: function () {
            var d = this.rep;
            var c = d.consulta;
            var indice = dia(d.fecha);
            var titulo = d.fecha === d.ultimo ? 'Reporte de hoy' : 'Reporte del ' + indice.format('D [de] MMMM');
            if (d.fecha === d.ultimo && !indice.isSame(moment(), 'day')) {
                titulo = 'Reporte del ' + indice.format('D [de] MMMM');
            }
            var boton = function (delta, icono, texto, inactivo) {
                return '<button type="button" class="adt_fcrm__icon-btn" data-rep-dia="' + indice.clone().add(delta, 'days').format('YYYY-MM-DD') + '" title="' + texto +
                    '" aria-label="' + texto + '"' + (inactivo ? ' disabled="disabled"' : '') + '>' + svg(icono, 18) + '</button>';
            };
            this._ref('rep-head').html(
                '<div><span class="adt_fcrm__kicker">Papeletas SAT · ' + esc(indice.format('dddd D [de] MMMM [de] YYYY')) + '</span><h1>' + esc(titulo) + '</h1>' +
                    '<p>' + (c.hubo ? 'Consulta al SAT del ' + fechaHora(c.inicio) + ' al ' + fechaHora(c.fin) : 'Sin consulta al SAT para este día') + '</p></div>' +
                '<div class="adt_fcrm__row"><div class="adt_rep__fecha">' + boton(-1, 'antes', 'Día anterior') +
                        '<input type="date" class="adt_fcrm__input" data-ref="rep-fecha" aria-label="Fecha del reporte" max="' + d.ultimo + '" value="' + d.fecha + '"/>' +
                        boton(1, 'despues', 'Día siguiente', d.fecha >= d.ultimo) + '</div>' +
                    '<button type="button" class="adt_fcrm__btn" data-action="refresh">' + svg('actualizar') + 'Actualizar</button>' +
                    '<button type="button" class="adt_fcrm__btn is-primary" data-action="rep-pdf">' + svg('imprimir') + 'Imprimir / PDF</button></div>');

            this._ref('rep-dias').html(d.historial.map(function (h) {
                var detalle = !h.hubo ? 'Sin consulta' : (h.nuevas ? plural(h.nuevas, 'nueva', 'nuevas') : 'Sin nuevas');
                return '<button type="button" class="adt_rep__dia' + (!h.hubo ? ' is-vacio' : (h.nuevas ? ' is-nuevas' : '')) + '" data-rep-dia="' + h.fecha + '"' +
                    (h.fecha === d.fecha ? ' aria-current="date"' : '') + ' title="' + esc(fecha(h.fecha) + ' · ' + detalle + (h.salieron ? ' · ' +
                        plural(h.salieron, 'dejó de figurar', 'dejaron de figurar') : '')) + '"><b>' + esc(dia(h.fecha).format('ddd D').replace('.', '')) +
                    '</b><span>' + detalle + '</span></button>';
            }).join(''));

            var avisos = [];
            if (c.en_curso) {
                avisos.push(['', 'El monitor está consultando: ' + c.en_curso.procesadas + ' de ' + plural(c.en_curso.total, 'placa', 'placas') + '. Actualiza para ver el avance.']);
            }
            if (!c.hubo) {
                avisos.push([' is-warn', c.fin ? 'No hubo consulta al SAT para este día. Se muestra lo último conocido, del ' + fechaHora(c.fin) + '.'
                    : 'Todavía no hay consultas del SAT registradas hasta esta fecha.']);
            }
            if (c.problema) {
                avisos.push([' is-crit', c.problema]);
            }
            if (c.primera) {
                avisos.push(['', 'Es la primera consulta registrada: todas las papeletas figuran como nuevas.']);
            }
            this._ref('rep-avisos').html(avisos.map(function (a) {
                return '<p class="adt_fcrm__aviso' + a[0] + '">' + esc(a[1]) + '</p>';
            }).join(''));
        },

        _repRenderCuerpo: function () {
            var self = this;
            var d = this.rep;
            var base = this._repBase();
            var visibles = this._repVisibles(base);
            var papeletas = _.flatten(_.pluck(base, 'papeletas'), true);

            this.razones = opcionesRazon(d.razones, d.placas.filter(function (g) { return g.papeletas.length; }), this.razon);
            this._ref('rep-razones').html(htmlRazones(this.razones, this.razon));

            var conPapeletas = base.filter(function (g) { return g.papeletas.length; });
            var monitoreadas = this.razon === null ? _.reduce(d.monitoreadas, function (a, n) { return a + n; }, 0) : (d.monitoreadas[this.razon] || 0);
            this._ref('rep-kpis').html(
                cifra('Total a pagar', soles(suma(conPapeletas, 'total')), 'papeletas pendientes', papeletas.length ? 'is-crit' : '') +
                cifra('Papeletas', papeletas.length, 'en ' + plural(conPapeletas.length, 'placa', 'placas')) +
                cifra('Placas monitoreadas', monitoreadas, d.consulta.hubo ? 'consultadas en el SAT' : 'sin consulta este día'));

            this._ref('rep-cuadros').html(CUADROS.map(function (c) {
                var n = c[0] === 'salieron' ? _.flatten(_.pluck(base, 'salieron'), true).length
                    : c[0] === 'sin_consultar' ? d.sin_consultar.length
                    : papeletas.filter(function (p) { return cumple(p, c[0]); }).length;
                return '<button type="button" class="adt_fcrm__tile is-' + c[2] + (n ? '' : ' is-cero') + '" data-rep-filtro="' + c[0] + '" aria-pressed="' +
                    (self.repFiltro === c[0]) + '"><b>' + n + '</b><span>' + c[1] + '</span></button>';
            }).join(''));

            var financieras = _.uniq(_.compact(_.pluck(d.placas, 'financiera')).concat(this.repFinanciera || [])).sort();
            this._ref('rep-financiera').html('<option value="">Todas las financieras</option>' + financieras.map(function (f) {
                return '<option value="' + esc(f) + '">' + esc(f) + '</option>';
            }).join('')).val(this.repFinanciera);

            var cuadro = _.find(CUADROS, function (c) { return c[0] === self.repFiltro; });
            this._ref('rep-filtro').html(cuadro ? '<button type="button" class="adt_fcrm__filtro" title="Quitar filtro" data-rep-filtro="' + cuadro[0] + '">' +
                esc(cuadro[1]) + svg('cerrar', 14, 2.4) + '</button>' : '');
            this._ref('rep-n').text('· ' + (this.repFiltro === 'sin_consultar' ? d.sin_consultar.length : visibles.length));
            this._ref('rep-lista').html(this._repHtmlLista(visibles));
        },

        _repHtmlLista: function (placas) {
            var self = this;
            if (this.repFiltro === 'sin_consultar') {
                return this._repHtmlFallidas();
            }
            var solo = this.repFiltro;
            var nuevas = placas.filter(function (g) { return g.grupo === 'nueva'; });
            var antes = placas.filter(function (g) { return g.grupo === 'antes'; });
            var salieron = placas.filter(function (g) { return g.salieron.length; });
            var filtrado = solo || this.repBusqueda || this.razon !== null || this.repFinanciera;
            if (filtrado && !placas.length) {
                return '<div class="adt_fcrm__panel"><div class="adt_fcrm__vacio"><b>Sin resultados</b>Ninguna placa del reporte coincide con los filtros. ' +
                    '<button type="button" class="adt_fcrm__link" data-action="rep-limpiar">Quitar filtros</button></div></div>';
            }
            var html = '';
            if (solo !== 'salieron') {
                if (nuevas.length || !filtrado) {
                    html += this._repHtmlSeccion('Placas con papeletas nuevas', 'Aparecieron en la consulta de este día', nuevas, 'crit', 'Ninguna placa tiene papeletas nuevas.');
                }
                if (antes.length || !filtrado) {
                    html += this._repHtmlSeccion('Placas que ya tenían papeletas', 'Siguen pendientes de pago en el SAT', antes, 'azul', 'Ninguna placa arrastra papeletas anteriores.');
                }
            }
            if (salieron.length && (!solo || solo === 'salieron')) {
                html += '<section class="adt_fcrm__panel adt_rep__seccion"><header class="adt_fcrm__panel-head"><div><h2 class="adt_fcrm__h2">Dejaron de figurar en el SAT</h2></div>' +
                    '<p>Pagadas, anuladas o con descargo: ya no suman en el total</p></header>' + this._repTabla(salieron.map(function (g) {
                        return self._repHtmlPlaca(g, g.salieron, true);
                    }).join('')) + '</section>';
            }
            return html;
        },

        _repHtmlSeccion: function (titulo, detalle, placas, tono, vacio) {
            var self = this;
            return '<section class="adt_fcrm__panel adt_rep__seccion"><header class="adt_fcrm__panel-head"><div><h2 class="adt_fcrm__h2">' + titulo +
                    ' <span class="adt_fcrm__pill is-' + (placas.length ? tono : 'ok') + '">' + placas.length + '</span></h2>' +
                    (placas.length ? '<b class="adt_rep__monto">' + soles(suma(placas, 'total')) + '</b>' : '') + '</div><p>' + detalle + '</p></header>' +
                (placas.length ? this._repTabla(placas.map(function (g) { return self._repHtmlPlaca(g, g.papeletas); }).join(''))
                    : '<p class="adt_fcrm__small">' + vacio + '</p>') + '</section>';
        },

        _repTabla: function (cuerpo) {
            return '<div class="adt_fcrm__table-wrap"><table class="adt_fcrm__table adt_rep__tabla"><thead><tr><th scope="col">N° de papeleta</th><th scope="col">Falta</th>' +
                '<th scope="col">Fecha</th><th scope="col" class="is-num">Días</th><th scope="col">Estado en el SAT</th><th scope="col" class="is-num">Monto</th></tr></thead>' +
                cuerpo + '</table></div>';
        },

        /** Una placa con su subtotal y debajo sus papeletas, como en el reporte en papel. */
        _repHtmlPlaca: function (g, filas, salieron) {
            var razon = (_.findWhere(this.rep.razones, {id: g.razon}) || {}).name || 'Sin razón social';
            var placa = esc(g.placa || 'Sin placa');
            return '<tbody><tr class="adt_rep__placa"><th colspan="5" scope="rowgroup">' +
                    (g.vehicle_id ? '<button type="button" class="adt_rep__placa-n" data-vehiculo="' + g.vehicle_id + '" title="Abrir la ficha del vehículo">' + placa + '</button>'
                        : '<span class="adt_rep__placa-n">' + placa + '</span>') +
                    (!salieron && g.nuevas ? (g.primera ? '<span class="adt_fcrm__pill is-crit">Primera vez con papeletas</span>' : '<span class="adt_fcrm__pill is-azul">Ya tenía papeletas</span>') : '') +
                    '<span class="adt_rep__de"><b>' + esc(g.cliente || (g.vehicle_id ? 'Sin cliente' : 'Fuera de la flota')) + '</b>' +
                        esc([razon, g.financiera].filter(Boolean).join(' · ')) + '</span></th>' +
                '<td class="is-monto">' + soles(salieron ? suma(filas, 'monto') : g.total) + '</td></tr>' +
                filas.map(function (p) {
                    var tono = p.nivel === 'critico' ? 'crit' : (p.nivel === 'atencion' ? 'warn' : (p.nivel === 'ok' ? 'ok' : ''));
                    return '<tr><td>' + (p.id ? '<button type="button" class="adt_fcrm__link" data-papeleta="' + p.id + '" data-papeleta-tipo="sat" title="Ver la papeleta">' +
                                esc(p.numero) + '</button>' : esc(p.numero)) + (p.nueva ? ' <span class="adt_fcrm__pill is-crit-solido">Nueva</span>' : '') + '</td>' +
                        '<td>' + esc(p.falta || '—') + '</td><td>' + fecha(p.fecha) + '</td><td class="is-num">' + p.dias + '</td>' +
                        '<td>' + (salieron ? '<span class="adt_fcrm__pill is-ok">Dejó de figurar</span>'
                            : '<span class="adt_fcrm__pill' + (tono ? ' is-' + tono : '') + '">' + esc(p.estado || 'Sin estado') + '</span>') +
                            (p.consultada ? '<small class="adt_rep__viejo">No se pudo consultar; dato del ' + fechaHora(p.consultada) + '</small>' : '') + '</td>' +
                        '<td class="is-num">' + soles(p.monto) + '</td></tr>';
                }).join('') + '</tbody>';
        },

        _repHtmlFallidas: function () {
            var filas = this.rep.sin_consultar;
            return '<section class="adt_fcrm__panel adt_rep__seccion"><header class="adt_fcrm__panel-head"><div><h2 class="adt_fcrm__h2">Placas sin consultar</h2></div>' +
                '<p>El monitor no obtuvo respuesta. Si tenían papeletas, el reporte conserva las de su última consulta</p></header>' +
                (filas.length ? '<div class="adt_fcrm__table-wrap"><table class="adt_fcrm__table"><thead><tr><th scope="col" style="width:20%">Placa</th><th scope="col">Motivo</th></tr></thead><tbody>' +
                    filas.map(function (f) { return '<tr><th scope="row"><b>' + esc(f.placa) + '</b></th><td>' + esc(f.motivo) + '</td></tr>'; }).join('') + '</tbody></table></div>'
                    : '<p class="adt_fcrm__small">Todas las placas se consultaron bien.</p>') + '</section>';
        },

        // ------------------------------------------------------------ acciones

        _repOnDia: function (ev) {
            this._repCargar(ev.currentTarget.getAttribute('data-rep-dia'));
        },
        _repOnFecha: function (ev) {
            if (ev.currentTarget.value) {
                this._repCargar(ev.currentTarget.value);
            }
        },
        _repOnFiltro: function (ev) {
            var f = ev.currentTarget.getAttribute('data-rep-filtro');
            this.repFiltro = this.repFiltro === f ? null : f;
            this._repRenderCuerpo();
        },
        _repOnFinanciera: function (ev) {
            this.repFinanciera = ev.currentTarget.value;
            this._repRenderCuerpo();
        },
        _repOnBuscar: function (ev) {
            this.repBusqueda = ev.currentTarget.value;
            this._repRenderCuerpo();
        },
        _repOnLimpiar: function () {
            this.razon = null;
            this.repFinanciera = '';
            this.repFiltro = null;
            this.repBusqueda = '';
            this._ref('rep-buscar').val('');
            this._repRenderCuerpo();
        },

        /** El PDF lleva las placas que están en pantalla. */
        _repOnPdf: function () {
            var self = this;
            var cuadro = _.find(CUADROS, function (c) { return c[0] === self.repFiltro; });
            var filtrado = this.repFiltro || this.repBusqueda || this.repFinanciera || this.razon !== null;
            this.do_action({
                type: 'ir.actions.report', report_type: 'qweb-pdf', name: 'Reporte de papeletas SAT',
                report_name: 'adt_flota_360.report_papeletas_diario', report_file: 'adt_flota_360.report_papeletas_diario',
                data: {
                    fecha: this.rep.fecha, razon: this.razon,
                    placas: filtrado ? _.pluck(this._repVisibles(this._repBase()), 'placa') : null,
                    filtro: [cuadro && cuadro[1], this.repFinanciera, this.repBusqueda && '«' + this.repBusqueda + '»'].filter(Boolean).join(' · '),
                },
            });
        },
    };

    return {
        mixin: mixin, events: events,
        util: {svg: svg, soles: soles, plural: plural, fechaHora: fechaHora, suma: suma, clave: clave, enRiesgo: enRiesgo,
               opcionesRazon: opcionesRazon, htmlRazones: htmlRazones, cifra: cifra},
    };
});
