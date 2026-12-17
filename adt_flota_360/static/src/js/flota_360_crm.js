odoo.define('adt_flota_360.Crm', function (require) {
    'use strict';

    /**
     * CRM comercial (diseño «CRM comercial-project»).
     *
     * Tres secciones en el menú lateral y una ficha por oportunidad:
     *
     *   Tablero  indicadores, «Para atender hoy» (cada cuadro filtra), tablero por etapa con arrastrar
     *            y soltar o lista, y las últimas cerradas.
     *   Equipo   ventas, comisiones y cartera de cada asesora por mes (supervisor).
     *   Reasignar  mover oportunidades de una asesora a otra o dejarlas libres, y los últimos cambios (supervisor).
     *   Ajustes  tiempo máximo por etapa, motivos de pérdida y reglas comerciales (administrador).
     *   Ficha    todo en una vista: siguiente paso, simulación, registrar un contacto, la historia desde
     *            el primer contacto, los días que tomó adquirir al cliente y sus datos (se editan con un clic).
     *            Se pinta por zonas: al guardar solo cambia lo que cambió.
     *
     * Las etapas también avanzan solas desde adt_crm; «Ganado» lo pone la cuenta al pasar a «en curso».
     */
    var AbstractAction = require('web.AbstractAction');
    var core = require('web.core');

    var esc = _.escape;
    var MODELO = 'adt.flota360';
    var FUENTES = 'https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Manrope:wght@600;700;800&display=swap';

    var ATENDER = [['hoy', 'Actividades de hoy'], ['vencidas', 'Vencidas'], ['sin_contactar', 'Sin contactar'], ['estancadas', 'Estancadas']];
    var TIPOS_NOTA = [['nota', 'Nota'], ['llamada', 'Llamada'], ['whatsapp', 'WhatsApp'], ['visita', 'Visita']];
    // Lo que cuenta la historia de entrada; el resto (etapas, sistema…) con «Ver los N eventos».
    var PRINCIPALES = {inicio: 1, nota: 1, llamada: 1, whatsapp: 1, visita: 1, actividad: 1, simulacion: 1, expediente: 1, asignacion: 1, ganada: 1, perdida: 1};

    // Íconos del diseño (trazo, 24 × 24).
    var ICONOS = {
        tablero: '<rect x="3" y="4" width="5" height="16" rx="1"/><rect x="10" y="4" width="5" height="11" rx="1"/><rect x="17" y="4" width="4" height="7" rx="1"/>',
        equipo: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0113 0"/><path d="M16 4.6a3.5 3.5 0 010 6.8M18 14.2a6.5 6.5 0 013.5 5.8"/>',
        ajustes: '<path d="M4 6h10M18 6h2M4 12h2M10 12h10M4 18h8M16 18h4"/><circle cx="16" cy="6" r="2"/><circle cx="8" cy="12" r="2"/><circle cx="14" cy="18" r="2"/>',
        reasignar: '<path d="M4 8h14M14 4l4 4-4 4M20 16H6M10 12l-4 4 4 4"/>',
        lista: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
        mas: '<path d="M12 5v14M5 12h14"/>',
        buscar: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
        cerrar: '<path d="M6 6l12 12M18 6L6 18"/>',
        check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
        reloj: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
        alerta: '<path d="M12 8v5M12 16.5v.5"/><path d="M10.3 3.9L2.6 17.5a2 2 0 001.7 3h15.4a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z"/>',
        telefono: '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 005 5L15 13l5 2v4a2 2 0 01-2 2A16 16 0 013 6a2 2 0 012-2z"/>',
        whatsapp: '<path d="M4 20l1.3-4A8 8 0 118 18.7L4 20z"/>',
        abrir: '<path d="M14 4h6v6M20 4l-8 8M18 14v4a2 2 0 01-2 2H6a2 2 0 01-2-2V8a2 2 0 012-2h4"/>',
        documento: '<path d="M14 3H7a2 2 0 00-2 2v14a2 2 0 002 2h10a2 2 0 002-2V8l-5-5z"/><path d="M14 3v5h5M9 13h6M9 17h6"/>',
        derecha: '<path d="M5 12h14M13 6l6 6-6 6"/>',
        nota: '<path d="M5 4h14v10l-5 6H5z"/><path d="M14 20v-6h5"/>',
        visita: '<path d="M12 21s7-6.2 7-11.5a7 7 0 10-14 0C5 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>',
        simulacion: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8.5 7.5h7M8.5 12h.01M12 12h.01M15.5 12h.01M8.5 16h.01M12 16h.01M15.5 16h.01"/>',
        enviar: '<path d="M21 3L10 14M21 3l-7 18-4-7-7-4 18-7z"/>',
    };
    var ICONO_EVENTO = {
        llamada: 'telefono', whatsapp: 'whatsapp', visita: 'visita', nota: 'nota', actividad: 'check', simulacion: 'simulacion',
        expediente: 'documento', etapa: 'derecha', asignacion: 'equipo', sistema: 'ajustes', ganada: 'check', perdida: 'cerrar',
    };

    // ------------------------------------------------------------ utilidades

    function svg(nombre, tam, trazo) {
        return '<svg aria-hidden="true" width="' + (tam || 16) + '" height="' + (tam || 16) + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="' +
            (trazo || 2) + '" stroke-linecap="round" stroke-linejoin="round">' + ICONOS[nombre] + '</svg>';
    }
    function local(f) {
        return moment.utc(f).local();
    }
    function fecha(f) {
        return f ? moment(f, 'YYYY-MM-DD').format('DD/MM/YYYY') : '';
    }
    function fechaHora(f) {
        return f ? local(f).format('DD/MM/YYYY HH:mm') : '';
    }
    /** «lun 14» */
    function diaCorto(f) {
        return moment(f, 'YYYY-MM-DD').format('ddd D').replace('.', '');
    }
    function dinero(v) {
        return 'S/ ' + (v || 0).toLocaleString('es-PE', {minimumFractionDigits: 0, maximumFractionDigits: 0});
    }
    function dineroExacto(v) {
        return 'S/ ' + (v || 0).toLocaleString('es-PE', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    }
    function plural(n, uno, varios) {
        return n + ' ' + (n === 1 ? uno : varios);
    }
    function mayuscula(t) {
        return t ? t.charAt(0).toUpperCase() + t.slice(1) : '';
    }
    /** RENIEC devuelve los nombres en mayúsculas: se muestran como nombre propio. */
    function persona(n) {
        n = (n || '').trim();
        if (!n || n !== n.toUpperCase()) {
            return n;
        }
        return n.toLowerCase().split(/\s+/).map(function (p, i) {
            return i && /^(de|del|la|las|los|y)$/.test(p) ? p : mayuscula(p);
        }).join(' ');
    }
    function telefono(t) {
        var d = String(t || '').replace(/\D/g, '').replace(/^51(?=\d{9}$)/, '');
        return d.length === 9 ? d.replace(/(\d{3})(\d{3})(\d{3})/, '$1 $2 $3') : (t || '');
    }
    function whatsapp(t) {
        return 'https://wa.me/51' + String(t || '').replace(/\D/g, '').replace(/^51(?=\d{9}$)/, '');
    }
    function iniciales(nombre) {
        var p = (nombre || '?').trim().split(/\s+/);
        return ((p[0] || '')[0] || '?').toUpperCase() + ((p[1] || '')[0] || '').toUpperCase();
    }
    function avatar(nombre, id, tam) {
        return '<span class="adt_fcrm__avatar' + (tam ? ' is-' + tam : '') + (id === null ? '' : ' av-' + ((id || 0) % 3)) + '" title="' + esc(nombre || 'Sin asesora') + '">' +
            esc(nombre ? iniciales(nombre) : '–') + '</span>';
    }
    function tiempoCliente(estado, dias) {
        var n = plural(dias, 'día', 'días');
        if (estado === 'ganada') {
            return dias ? 'Adquirido en ' + n : 'Adquirido el mismo día';
        }
        if (estado === 'perdida') {
            return dias ? 'Perdido a los ' + n : 'Perdido el mismo día';
        }
        return dias ? 'Lleva ' + n : 'Llegó hoy';
    }
    function duracion(minutos) {
        return minutos < 60 ? minutos + ' min' : Math.floor(minutos / 60) + ' h' + (minutos % 60 ? ' ' + (minutos % 60) + ' min' : '');
    }
    function opciones(lista, actual, vacio) {
        return (vacio ? '<option value="">' + esc(vacio) + '</option>' : '') + lista.map(function (o) {
            var v = Array.isArray(o) ? o[0] : o.id;
            var t = Array.isArray(o) ? o[1] : o.nombre;
            return '<option value="' + esc(v) + '"' + (String(v) === String(actual) ? ' selected' : '') + '>' + esc(t) + '</option>';
        }).join('');
    }
    function campo(etiqueta, control, ancho) {
        return '<label class="adt_fcrm__campo' + (ancho ? ' is-ancho' : '') + '">' + esc(etiqueta) + control + '</label>';
    }
    function pill(texto, tono) {
        return '<span class="adt_fcrm__pill' + (tono ? ' is-' + tono : '') + '">' + esc(texto) + '</span>';
    }
    function enlace(texto, atributos) {
        return '<button type="button" class="adt_fcrm__link" ' + atributos + '>' + esc(texto) + '</button>';
    }
    function vacio(titulo, texto) {
        return '<div class="adt_fcrm__vacio"><b>' + esc(titulo) + '</b>' + esc(texto) + '</div>';
    }
    function mensajeError(err, porDefecto) {
        if (err && err.event && err.event.preventDefault) {
            err.event.preventDefault();
        }
        var m = err && err.message;
        return (m && m.data && m.data.message) || (typeof m === 'string' ? m : '') || porDefecto;
    }

    // ------------------------------------------------------------ acción

    var Crm = AbstractAction.extend({
        template: 'adt_flota_360.Crm',
        hasControlPanel: false,

        events: {
            'click [data-seccion]': '_onSeccion',
            'click [data-modo]': '_onModo',
            'click [data-filtro]': '_onFiltro',
            'click [data-vista]': '_onVista',
            'click [data-action="quitar-filtro"]': '_onQuitarFiltro',
            'input [data-ref="buscar"]': '_onBuscar',
            'change [data-ref="asesora"]': '_onAsesora',
            'change [data-ref="canal"]': '_onCanal',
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
            // equipo
            'change [data-ref="mes"]': '_onMes',
            'click [data-action="exportar"]': '_onExportar',
            'click [data-cartera]': '_onCartera',
            'click [data-reasignar]': '_onElegirOrigen',
            'change [data-reasig]': '_onReasig',
            'change [data-reasig-lead]': '_onReasigLead',
            'click [data-action="reasignar"]': '_onReasignar',
            'click [data-reporte]': '_onReporte',
            // ajustes
            'click [data-action="guardar-ritmo"]': '_onGuardarRitmo',
            'click [data-regla]': '_onRegla',
            'click [data-motivo]': '_onMotivo',
            // ficha
            'click [data-action="cerrar-ficha"]': '_cerrarFicha',
            'click .adt_fcrm__drawer-backdrop': '_cerrarFicha',
            'click [data-mover]': '_onMover',
            'click [data-lead-accion]': '_onLeadAccion',
            'click [data-action="perder"]': '_onPerder',
            'click [data-action="reabrir"]': '_onReabrir',
            'click [data-action="duplicado"]': '_onAbrirDuplicado',
            'click [data-editar]': '_onEditar',
            'keydown [data-editor]': '_onEditorTecla',
            'change [data-editor]': '_onEditorCambio',
            'focusout [data-editor]': '_onEditorSalir',
            'submit [data-form="nota"]': '_onNota',
            'click [data-nota-tipo]': '_onNotaTipo',
            'click [data-ver]': '_onVer',
            'click [data-action="programar"]': '_onProgramar',
            'change [data-ref="act-tipo"]': '_onActividadTipo',
            'click [data-hecha]': '_onHecha',
            'click [data-reprogramar]': '_onReprogramar',
            // modal
            'click [data-modal-close]': '_cerrarModal',
            'click [data-action="confirmar"]': '_onConfirmar',
            'click [data-action="archivar-motivo"]': '_onArchivarMotivo',
        },

        init: function () {
            this._super.apply(this, arguments);
            this.seccion = 'tablero';
            this.vista = 'abiertas';    // abiertas, la clave de una etapa o cerradas
            this.modo = 'tablero';
            this.filtro = '';
            this.busqueda = '';
            this.asesora = '';
            this.canal = '';
            this.mes = null;
            this.data = null;
            this.kpis = null;
            this.equipo = null;
            this.reasignar = null;
            this.reasig = {origen: null, destino: '', fuera: {}, sueltas: true, motivo: ''};  // lo elegido en Reasignar
            this.reasigPide = null;     // cartera que se quiere ver
            this.ajustes = null;
            this.items = [];
            this.cat = null;            // catálogos de los formularios
            this.ficha = null;          // {id, data, html: lo ya pintado por zona}
            this.verMenores = false;    // historia: cambios de datos
            this.verTodo = false;       // historia: todos los eventos
            this.notaTipo = 'nota';
            this.modal = null;
            this.arrastrando = null;
            this._onTeclaGlobal = this._onTecla.bind(this);
            this._buscarDiferido = _.debounce(this._cargar.bind(this, false), 300);
        },

        start: function () {
            if (!document.getElementById('adt_fcrm_fuentes')) {
                $('<link>', {id: 'adt_fcrm_fuentes', rel: 'stylesheet', href: FUENTES}).appendTo('head');
            }
            document.addEventListener('keydown', this._onTeclaGlobal);
            this._tema(true);
            this._renderMenu();
            this._ref('main').html('<div class="adt_fcrm__cargando">Cargando…</div>');
            return Promise.all([this._super.apply(this, arguments), this._cargar(false)]);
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
            document.removeEventListener('keydown', this._onTeclaGlobal);
            this._tema(false);
            this._super.apply(this, arguments);
        },
        /** La barra de Odoo toma los colores del diseño solo en esta pantalla. */
        _tema: function (activo) {
            $('body').toggleClass('adt_fcrm--tema', activo).toggleClass('adt_fcrm--lock', !!(activo && this.ficha));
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
            var pedido = this.pedido = (this.pedido || 0) + 1;
            var tablero = this._llamar('crm_tablero', kw);
            var kpis = masItems ? Promise.resolve(this.kpis) : this._llamar('crm_indicadores', {asesora: this.asesora || null});
            return Promise.all([tablero, kpis]).then(function (r) {
                if (pedido !== self.pedido) {
                    return;  // ya se pidió otra cosa (búsqueda o filtro más reciente)
                }
                self.data = r[0];
                self.kpis = r[1];
                if (!self.data.instalado) {
                    self._ref('main').html(vacio('El CRM comercial no está disponible',
                        'Instala el módulo adt_crm y pide acceso a Ventas para ver las oportunidades.'));
                    return;
                }
                self.items = masItems ? self.items.concat(self.data.items || []) : (self.data.items || []);
                self._renderMenu();
                if (self.seccion === 'tablero') {
                    self._renderTablero();
                }
            }).guardedCatch(function (err) {
                if (self.seccion === 'tablero') {
                    self._ref('main').html(vacio('No se pudo cargar', mensajeError(err, 'Intenta de nuevo.')));
                }
            });
        },

        /** Datos de la sección que se está viendo. */
        _cargarSeccion: function () {
            var self = this;
            var seccion = this.seccion;
            if (seccion === 'tablero') {
                return this._cargar(false);
            }
            var pedido = this.pedidoSeccion = (this.pedidoSeccion || 0) + 1;
            var carga = {
                equipo: ['crm_equipo', {mes: this.mes}, '_renderEquipo'],
                reasignar: ['crm_reasignar_datos', {origen_id: this.reasigPide}, '_renderReasignar'],
                ajustes: ['crm_ajustes', {}, '_renderAjustes'],
            }[seccion];
            return this._llamar(carga[0], carga[1]).then(function (d) {
                if (self.seccion !== seccion || pedido !== self.pedidoSeccion) {
                    return;
                }
                self[seccion] = d;
                self[carga[2]]();
            }).guardedCatch(function (err) {
                self._ref('main').html(vacio('No se pudo cargar', mensajeError(err, 'Intenta de nuevo.')));
            });
        },

        _recargarTodo: function () {
            return Promise.all([this.ficha && this._abrirFicha(this.ficha.id), this._cargarSeccion()]);
        },

        // ------------------------------------------------------------ menú lateral

        _renderMenu: function () {
            var self = this;
            var d = this.data || {};
            var html = [['tablero', 'Tablero', true], ['equipo', 'Equipo', d.ve_todo], ['reasignar', 'Reasignar', d.ve_todo], ['ajustes', 'Ajustes', d.es_admin]].filter(function (s) {
                return s[2];
            }).map(function (s) {
                return '<button type="button" class="adt_fcrm__nav" data-seccion="' + s[0] + '"' + (self.seccion === s[0] ? ' aria-current="page"' : '') + '>' +
                    svg(s[0], 20) + s[1] + '</button>';
            }).join('');
            this._ref('menu').html(html);
        },

        _onSeccion: function (ev) {
            this._irA(ev.currentTarget.getAttribute('data-seccion'));
        },

        _irA: function (seccion) {
            this.seccion = seccion;
            this._renderMenu();
            this._ref('main').removeClass('is-equipo is-ajustes').html('<div class="adt_fcrm__cargando">Cargando…</div>');
            this.$('.adt_fcrm__scroll').scrollTop(0);
            return this._cargarSeccion();
        },

        // ============================================================ TABLERO

        _renderTablero: function () {
            var self = this;
            var d = this.data;
            var $m = this._ref('main');
            if (!this._ref('lista').length) {  // armazón: la búsqueda no pierde el foco al recargar
                $m.removeClass('is-equipo is-ajustes').html(
                    '<div class="adt_fcrm__head"><div data-ref="saludo"></div><div class="adt_fcrm__row">' +
                        '<div class="adt_fcrm__modes" role="group" aria-label="Vista">' +
                            '<button type="button" data-modo="tablero">' + svg('tablero') + 'Tablero</button>' +
                            '<button type="button" data-modo="lista">' + svg('lista') + 'Lista</button></div>' +
                        (d.puede_crear ? '<button type="button" class="adt_fcrm__btn is-primary" data-action="nueva">' + svg('mas', 16, 2.4) + 'Nueva oportunidad</button>' : '') +
                    '</div></div>' +
                    '<div class="adt_fcrm__cols"><section class="adt_fcrm__kpis" aria-label="Indicadores" data-ref="kpis"></section>' +
                        '<section class="adt_fcrm__atender" aria-label="Para atender hoy"><h2>Para atender hoy · toca para filtrar el tablero</h2><div data-ref="atender"></div></section></div>' +
                    '<div class="adt_fcrm__toolbar"><h2>En curso <span data-ref="mostradas"></span></h2><span data-ref="filtro"></span>' +
                        '<div class="adt_fcrm__search">' + svg('buscar') + '<input type="search" class="adt_fcrm__input" data-ref="buscar" autocomplete="off" aria-label="Buscar prospecto" ' +
                            'placeholder="Buscar prospecto, DNI, celular o moto" value="' + esc(this.busqueda) + '"/></div>' +
                        (d.ve_todo ? '<select class="adt_fcrm__input" data-ref="asesora" aria-label="Asesora"><option value="">Todas las asesoras</option></select>' : '') +
                        '<select class="adt_fcrm__input" data-ref="canal" aria-label="Canal">' + opciones(d.canales, this.canal, 'Todos los canales') + '</select></div>' +
                    '<div data-ref="lista"></div><section class="adt_fcrm__cerradas" data-ref="cerradas"></section>');
                if (d.ve_todo) {
                    this._catalogos().then(function (c) {
                        self._ref('asesora').html('<option value="">Todas las asesoras</option><option value="yo">Mis oportunidades</option>' +
                            '<option value="ninguna">Sin asesora</option>' + opciones(c.usuarios, '')).val(self.asesora);
                    });
                }
            }
            this._ref('asesora').val(this.asesora);
            this.$('[data-modo]').each(function () {
                this.setAttribute('aria-pressed', this.getAttribute('data-modo') === self.modo);
            });
            this._renderCabecera();
            var cerradas = this.vista === 'cerradas';
            var tablero = this.modo === 'tablero' && this.vista === 'abiertas';
            this.$('.adt_fcrm__toolbar h2').contents().first()[0].textContent = cerradas ? 'Cerradas ' : 'En curso ';
            this._ref('mostradas').text('· ' + (tablero ? d.conteos.abiertas : d.total));
            var etiqueta = (_.find(ATENDER, function (a) { return a[0] === self.filtro; }) || [])[1] ||
                (cerradas ? 'Cerradas' : (this.vista !== 'abiertas' ? (_.findWhere(d.etapas, {clave: this.vista}) || {}).nombre : ''));
            this._ref('filtro').html(etiqueta ? '<button type="button" class="adt_fcrm__filtro" title="Quitar filtro" data-action="quitar-filtro">' + esc(etiqueta) + svg('cerrar', 14, 2.4) + '</button>' : '');
            this._ref('lista').html(tablero ? this._htmlTablero() : this._htmlTabla(this.items, cerradas) +
                (d.hay_mas ? '<div class="adt_fcrm__pie" style="justify-content:center;margin-top:12px"><button type="button" class="adt_fcrm__btn" data-action="mas">Cargar más</button></div>' : ''));
            this._ref('cerradas').prop('hidden', cerradas).html(cerradas ? '' :
                '<div class="adt_fcrm__cerradas-head"><h2 class="adt_fcrm__h2">Cerradas</h2><span>' + plural(d.conteos.ganadas, 'ganada', 'ganadas') + ' · ' +
                    plural(d.conteos.perdidas, 'perdida', 'perdidas') + '</span>' + enlace('Ver todas', 'data-vista="cerradas"') + '</div>' +
                (d.cerradas.length ? this._htmlTabla(d.cerradas, true) : '<div class="adt_fcrm__table-wrap">' + vacio('Aún no hay oportunidades cerradas', 'Aquí verás las ganadas y las perdidas.') + '</div>'));
        },

        _renderCabecera: function () {
            var self = this;
            var d = this.data;
            var k = this.kpis || {};
            var a = d.atender;
            var partes = [];
            if (a.hoy) { partes.push(plural(a.hoy, 'actividad por hacer', 'actividades por hacer')); }
            if (a.vencidas) { partes.push(plural(a.vencidas, 'vencida', 'vencidas')); }
            if (a.sin_contactar) { partes.push(plural(a.sin_contactar, 'prospecto sin contactar', 'prospectos sin contactar')); }
            var resumen = partes.length ? 'Hoy hay ' + (partes.length > 1 ? partes.slice(0, -1).join(', ') + ' y ' : '') + partes[partes.length - 1] + '.'
                : 'Hoy no hay actividades pendientes.';
            this._ref('saludo').css({display: 'flex', flexDirection: 'column', gap: '4px'}).html(
                '<span class="adt_fcrm__kicker">CRM comercial · ' + esc(moment().format('dddd D [de] MMMM')) + '</span>' +
                '<h1>Hola, ' + esc(d.usuario) + '</h1><p>' + esc(resumen) + '</p>');
            var kpi = function (titulo, valor, detalle, clase) {
                return '<div><span>' + titulo + '</span><b' + (clase ? ' class="' + clase + '"' : '') + '>' + esc(valor) + '</b><span>' + esc(detalle) + '</span></div>';
            };
            this._ref('kpis').html(
                kpi('Oportunidades abiertas', k.abiertas || 0, dinero(k.monto_abierto) + ' en simulaciones') +
                kpi('Nuevas · 30 días', k.nuevas_30 || 0, 'prospectos registrados') +
                kpi('Ganadas · 30 días', k.ganadas_30 || 0, plural(k.perdidas_30 || 0, 'perdida', 'perdidas'), 'is-ok') +
                kpi('Conversión · 90 días', (k.conversion_90 || 0) + '%', 'ganadas / cerradas'));
            this._ref('atender').html(ATENDER.map(function (t) {
                return '<button type="button" class="adt_fcrm__tile is-' + t[0] + (a[t[0]] ? '' : ' is-cero') + '" data-filtro="' + t[0] + '" aria-pressed="' + (self.filtro === t[0]) + '">' +
                    '<b>' + a[t[0]] + '</b><span>' + t[1] + '</span></button>';
            }).join(''));
        },

        _htmlTablero: function () {
            var self = this;
            var editable = this.data.puede_editar;
            return '<div class="adt_fcrm__board-wrap"><div class="adt_fcrm__board">' + this.data.columnas.map(function (c, n) {
                return '<section class="adt_fcrm__col" data-col="' + c.clave + '"><div class="adt_fcrm__col-head"><div>' +
                        '<span aria-hidden="true" class="adt_fcrm__dot s' + (n + 1) + '"></span><h3>' + esc(c.nombre) + '</h3><b>' + c.n + '</b></div>' +
                        '<span>' + (c.monto ? dinero(c.monto) : 'Sin simulación') + ' · ritmo ' + c.ritmo + ' d</span></div>' +
                    '<div class="adt_fcrm__col-body">' + (c.items.length ? c.items.map(function (i) { return self._htmlTarjeta(i, c.ritmo, editable); }).join('')
                        : '<div class="adt_fcrm__col-empty">' + (self.filtro || self.busqueda || self.asesora || self.canal ? 'Sin oportunidades con este filtro' : 'Sin oportunidades') + '</div>') +
                        (c.hay_mas ? enlace('Ver las ' + c.n, 'data-vista="' + c.clave + '"') : '') + '</div></section>';
            }).join('') + '</div></div>';
        },

        _htmlTarjeta: function (i, ritmo, editable) {
            return '<article class="adt_fcrm__card" tabindex="0" data-abrir="' + i.id + '"' + (editable ? ' draggable="true" data-card="' + i.id + '"' : '') + '>' +
                '<div class="adt_fcrm__card-id"><b>' + esc(persona(i.cliente)) + '</b><span>' + esc(i.moto || 'Moto por definir') + '</span>' +
                    '<span>' + esc([i.canal_texto, i.dias_etapa ? 'día ' + i.dias_etapa + ' de ' + ritmo : 'entró hoy'].filter(Boolean).join(' · ')) + '</span></div>' +
                '<div class="adt_fcrm__card-monto">' + (i.monto ? '<b>' + dinero(i.monto) + '</b>' : '<span>Sin simulación</span>') + avatar(i.asesora, i.asesora_id) + '</div>' +
                this._htmlProxima(i) + '</article>';
        },

        /** Etiqueta de la próxima acción: hoy, vencida, programada o nada. */
        _htmlProxima: function (i) {
            var a = i.actividad;
            if (!a) {
                return '<span class="adt_fcrm__next is-nada">' + (i.sin_contactar ? 'Sin contactar' : 'Sin próxima acción') + '</span>';
            }
            if (a.vencida) {
                return '<span class="adt_fcrm__next is-vencida">' + svg('alerta', 12, 2.2) + '<span>' + esc(a.resumen) + ' · vencida ' + a.dias_vencida + ' d</span></span>';
            }
            if (a.hoy) {
                return '<span class="adt_fcrm__next is-hoy">' + svg('reloj', 12, 2.2) + '<span>' + esc(a.resumen) + ' hoy</span></span>';
            }
            return '<span class="adt_fcrm__next"><span>' + esc(a.resumen) + ' · ' + esc(diaCorto(a.fecha)) + '</span></span>';
        },

        _htmlTabla: function (items, cerradas) {
            var self = this;
            if (!items.length) {
                return '<div class="adt_fcrm__table-wrap">' + (this.busqueda ? vacio('Sin resultados', 'Nada coincide con «' + this.busqueda + '».')
                    : vacio('No hay oportunidades aquí', 'Prueba con otro filtro.')) + '</div>';
            }
            var anchos = cerradas ? [['Prospecto', 31], ['Moto', 18], ['Estado', 10], ['Canal', 10], ['Asesora', 11], ['Cerrada', 12], ['Monto', 8]]
                : [['Prospecto', 27], ['Moto', 16], ['Etapa', 13], ['Canal', 9], ['Asesora', 11], ['Próxima acción', 16], ['Monto', 8]];
            return '<div class="adt_fcrm__table-wrap"><table class="adt_fcrm__table"><thead><tr>' + anchos.map(function (c, n) {
                return '<th scope="col" style="width:' + c[1] + '%"' + (n === anchos.length - 1 ? ' class="is-num"' : '') + '>' + c[0] + '</th>';
            }).join('') + '</tr></thead><tbody>' + items.map(function (i) {
                var n = _.findIndex(self.data.etapas, function (e) { return e.clave === i.etapa; }) + 1;
                return '<tr data-abrir="' + i.id + '" tabindex="0"><th scope="row"><div class="adt_fcrm__who">' + avatar(persona(i.cliente), null, 36) + '<div><b>' + esc(persona(i.cliente)) + '</b>' +
                        '<span>' + esc([i.documento ? (i.documento.length === 8 ? 'DNI ' : 'CE ') + i.documento : '', telefono(i.telefono)].filter(Boolean).join(' · ') || 'Sin datos') + '</span></div></div></th>' +
                    '<td>' + esc(i.moto || 'Por definir') + '</td>' +
                    '<td>' + (cerradas ? '<span title="' + esc(i.perdida ? i.motivo_perdida : '') + '">' + pill(i.perdida ? 'Perdido' : 'Ganado', i.perdida ? 'crit' : 'ok') + '</span>'
                        : '<span class="adt_fcrm__row"><span class="adt_fcrm__dot s' + n + '"></span>' + esc(i.etapa_texto) + '</span>') + '</td>' +
                    '<td>' + esc(i.canal_texto || '—') + '</td><td>' + esc(i.asesora || 'Sin asesora') + '</td>' +
                    (cerradas ? '<td class="adt_fcrm__muted" title="' + esc(tiempoCliente(i.perdida ? 'perdida' : 'ganada', i.dias)) + '">' + fechaHora(i.cerrado) + '</td>'
                        : '<td>' + self._htmlProxima(i) + '</td>') +
                    '<td class="is-monto">' + (i.monto ? dinero(i.monto) : '—') + '</td></tr>';
            }).join('') + '</tbody></table></div>';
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
            $(ev.currentTarget).find('.adt_fcrm__col-body').prepend(this.$('[data-card="' + id + '"]'));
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

        // ------------------------------------------------------------ filtros

        _onModo: function (ev) {
            var m = ev.currentTarget.getAttribute('data-modo');
            if (m === this.modo && this.vista === 'abiertas') {
                return;
            }
            this.modo = m;
            this.vista = 'abiertas';
            this._cargar(false);
        },
        _onVista: function (ev) {
            this.vista = ev.currentTarget.getAttribute('data-vista');
            this.filtro = this.vista === 'cerradas' ? '' : this.filtro;
            this._cargar(false);
        },
        _onFiltro: function (ev) {
            var f = ev.currentTarget.getAttribute('data-filtro');
            this.filtro = this.filtro === f ? '' : f;
            this.vista = 'abiertas';
            this._cargar(false);
        },
        _onQuitarFiltro: function () {
            this.filtro = '';
            this.vista = 'abiertas';
            this._cargar(false);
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
        _onMas: function () {
            this._cargar(true);
        },
        _onAbrir: function (ev) {
            if (!ev.currentTarget.classList.contains('is-dragging')) {
                this._abrirFicha(parseInt(ev.currentTarget.getAttribute('data-abrir'), 10));
            }
        },
        _onAbrirTecla: function (ev) {
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                this._onAbrir(ev);
            }
        },

        // ============================================================ EQUIPO

        _htmlComision: function (monto, d, grande) {
            if (!d.comision_pct) {
                return d.puede_ajustar ? '<button type="button" class="adt_fcrm__regla" data-regla="comision_pct">Definir % de comisión</button>'
                    : '<span class="adt_fcrm__regla">Sin % definido</span>';
            }
            return '<b>' + (grande ? dinero(monto) : dineroExacto(monto)) + '</b>';
        },

        _renderEquipo: function () {
            var self = this;
            var d = this.equipo;
            this.mes = d.mes;
            var tarjeta = function (titulo, valor, detalle, clase) {
                return '<div class="adt_fcrm__panel adt_fcrm__dato"><span>' + titulo + '</span>' + valor.replace('<b>', '<b class="' + (clase || '') + '">') + '<span>' + detalle + '</span></div>';
            };
            var comision = this._htmlComision(d.comision, d, true);
            this._ref('main').addClass('is-equipo').html(
                '<div class="adt_fcrm__head"><div><span class="adt_fcrm__kicker">CRM comercial · Equipo</span><h1>Equipo de ventas</h1>' +
                    '<p>Ventas, comisiones y seguimiento de cada asesora</p></div><div class="adt_fcrm__row">' +
                    '<select class="adt_fcrm__input" aria-label="Periodo" data-ref="mes">' + opciones(d.meses, d.mes) + '</select>' +
                    '<button type="button" class="adt_fcrm__btn" data-action="exportar">Exportar comisiones</button></div></div>' +
                '<div class="adt_fcrm__cols">' +
                    tarjeta('Ventas ganadas', '<b>' + d.ganadas + '</b>', plural(d.perdidas, 'perdida', 'perdidas') + (d.es_mes_actual ? ' este mes' : ' en ' + d.mes_nombre), 'is-ok') +
                    tarjeta('Monto financiado', '<b>' + dinero(d.monto) + '</b>', 'en ' + plural(d.ganadas, 'crédito', 'créditos')) +
                    tarjeta('Comisiones por pagar', d.comision_pct ? comision : '<div>' + comision + '</div>',
                        (d.comision_pct ? (d.puede_ajustar ? enlace(d.comision_pct + '%', 'data-regla="comision_pct"') : d.comision_pct + '%') + ' de lo financiado' : 'se calcula sobre lo financiado') +
                        (d.por_validar ? ' · ' + enlace(plural(d.por_validar, 'venta por validar', 'ventas por validar'), 'data-reporte="comisiones"') : '')) +
                '</div><div class="adt_fcrm__cols">' + d.usuarios.map(function (u) { return self._htmlAsesora(u, d); }).join('') + '</div>');
        },

        _htmlAsesora: function (u, d) {
            var chip = function (texto, clase) { return '<span' + (clase ? ' class="is-' + clase + '"' : '') + '>' + texto + '</span>'; };
            var cartera = u.abiertas
                ? '<b>' + plural(u.abiertas, 'abierta', 'abiertas') + ' · ' + dinero(u.monto_abierto) + ' en simulación</b>' +
                    '<div class="adt_fcrm__chips">' + chip(u.hoy + ' para hoy', u.hoy ? 'hoy' : '') + chip(plural(u.vencidas, 'vencida', 'vencidas'), u.vencidas ? 'vencidas' : '') +
                        (u.sin_contactar ? chip(u.sin_contactar + ' sin contactar') : chip('Todas contactadas', 'ok')) + '</div>' +
                    '<div class="adt_fcrm__entre"><span>Seguimiento al día</span><b>' + u.al_dia + '%</b></div>' +
                    '<div class="adt_fcrm__barra"><i class="is-' + (u.al_dia >= 80 ? 'ok' : 'warn') + '" style="width:' + u.al_dia + '%"></i></div>'
                : '<b>Sin oportunidades abiertas</b>' + (u.hoy ? '<div class="adt_fcrm__chips">' + chip(plural(u.hoy, 'actividad', 'actividades') + ' para hoy', 'hoy') + '</div>' : '') +
                    '<span class="adt_fcrm__small">Sin cartera abierta por seguir</span>';
            return '<article class="adt_fcrm__panel adt_fcrm__asesora"><header>' + avatar(u.nombre, u.id, 44) + '<div><h2 class="adt_fcrm__h2">' + esc(persona(u.nombre)) + '</h2>' +
                    '<span class="adt_fcrm__small">Asesora</span></div></header>' +
                '<div class="adt_fcrm__bloque is-gris"><h3>Ventas de ' + esc(d.mes_nombre) + '</h3><div class="adt_fcrm__venta"><b>' + dinero(u.monto) + '</b>' +
                    '<span>' + (u.ventas ? plural(u.ventas, 'venta ganada', 'ventas ganadas') : (d.es_mes_actual ? 'sin ventas aún' : 'sin ventas')) + '</span></div>' +
                    '<div class="adt_fcrm__entre"><span>Comisión</span>' + this._htmlComision(u.comision, d) + '</div></div>' +
                '<div class="adt_fcrm__bloque"><h3>Cartera hoy</h3>' + cartera + '</div>' +
                '<footer>' + enlace('Ver su cartera', 'data-cartera="' + u.id + '"') + enlace('Reasignar', 'data-reasignar="' + u.id + '"') + '</footer></article>';
        },

        // ============================================================ REASIGNAR

        /** Tres pasos a la vista: de quién, qué oportunidades y a quién. Abajo, los últimos cambios. */
        _renderReasignar: function () {
            var self = this;
            var d = this.reasignar;
            var r = this.reasig;
            if (r.origen !== d.origen) {  // otra persona: se empieza de cero
                _.extend(r, {origen: d.origen, destino: '', fuera: {}, sueltas: true});
            }
            var paso = function (n, titulo, texto, cuerpo, clase) {
                return '<section class="adt_fcrm__panel adt_fcrm__paso ' + clase + '"><header><span>' + n + '</span><div><h2 class="adt_fcrm__h2">' + titulo + '</h2><p>' + texto + '</p></div></header>' + cuerpo + '</section>';
            };
            var persona_ = function (grupo, id, nombre, detalle, marca, elegida) {
                return '<label class="adt_fcrm__persona' + (elegida ? ' is-elegida' : '') + '"><input type="radio" name="reasig-' + grupo + '" data-reasig="' + grupo + '" value="' + id + '"' + (elegida ? ' checked' : '') + '/>' +
                    avatar(nombre, id === 'libre' ? null : id, 36) + '<span><b>' + esc(nombre) + '</b><small>' + detalle + '</small></span>' + (marca || '') + '</label>';
            };
            var carga = function (p) {
                return (p.abiertas ? plural(p.abiertas, 'abierta', 'abiertas') : 'Sin oportunidades abiertas') + (p.vencidas ? ' · ' + plural(p.vencidas, 'vencida', 'vencidas') : '');
            };
            var o = _.findWhere(d.personas, {id: d.origen});
            var origenes = d.personas.filter(function (p) { return p.abiertas || p.sueltas || p.id === d.origen; });
            var destinos = _.sortBy(d.personas.filter(function (p) { return p.recibe && p.id !== d.origen; }), 'abiertas');
            var de = (d.libres || d.origen === 'libre' ? persona_('origen', 'libre', 'Sin asesora', plural(d.libres, 'libre', 'libres') + ', nadie las atiende', '', d.origen === 'libre') : '') +
                origenes.map(function (p) {
                    return persona_('origen', p.id, persona(p.nombre), carga(p), p.activa ? '' : pill('Ya no trabaja', 'crit'), p.id === d.origen);
                }).join('');
            var filas = d.items.map(function (i) {
                var a = i.actividad;
                return '<li><label><input type="checkbox" data-reasig-lead="' + i.id + '"' + (r.fuera[i.id] ? '' : ' checked') + '/><span><b>' + esc(persona(i.cliente)) + '</b>' +
                        '<small>' + esc([i.etapa_texto, i.moto || 'Moto por definir', i.antes && d.origen === 'libre' ? 'antes con ' + persona(i.antes) : tiempoCliente('abierta', i.dias).toLowerCase()].join(' · ')) + '</small></span></label>' +
                    '<span class="adt_fcrm__next' + (!a ? ' is-nada' : (a.vencida ? ' is-vencida' : (a.hoy ? ' is-hoy' : ''))) + '"><span>' +
                        (a ? esc(a.resumen) + ' · ' + esc(a.vencida ? 'vencida' : (a.hoy ? 'hoy' : diaCorto(a.fecha))) : 'Sin próxima acción') + '</span></span>' +
                    enlace('Ver', 'data-abrir="' + i.id + '" aria-label="Ver a ' + esc(persona(i.cliente)) + '"') + '</li>';
            }).join('');
            var que = (d.items.length ? '<label class="adt_fcrm__check adt_fcrm__todas"><input type="checkbox" data-reasig="todas"/> <span data-ref="reasig-n"></span></label><ul class="adt_fcrm__elegir">' + filas + '</ul>'
                : vacio('Sin oportunidades abiertas', o ? persona(o.nombre) + ' no tiene cartera por pasar.' : 'Todas tienen asesora.')) +
                (o && o.sueltas ? '<label class="adt_fcrm__check"><input type="checkbox" data-reasig="sueltas"' + (r.sueltas ? ' checked' : '') + '/> Pasar también ' +
                    plural(o.sueltas, 'actividad pendiente que tiene', 'actividades pendientes que tiene') + ' en otras oportunidades</label>' : '');
            var a = '<div class="adt_fcrm__personas">' + destinos.map(function (p) { return persona_('destino', p.id, persona(p.nombre), carga(p), '', p.id === r.destino); }).join('') +
                    (d.origen !== 'libre' ? persona_('destino', 'libre', 'Dejar libres', 'Cualquier asesora las toma desde la app', '', r.destino === 'libre') : '') + '</div>' +
                campo('Motivo (opcional)', '<input type="text" class="adt_fcrm__input" data-reasig="motivo" maxlength="200" list="adt_fcrm_motivos" placeholder="Ej.: dejó la empresa" value="' + esc(r.motivo) + '"/>') +
                '<datalist id="adt_fcrm_motivos"><option value="Dejó la empresa"></option><option value="Salió de vacaciones"></option><option value="Equilibrar la carga"></option></datalist>' +
                '<div class="adt_fcrm__paso-fin"><p class="adt_fcrm__aviso" data-ref="reasig-aviso" aria-live="polite"></p>' +
                '<button type="button" class="adt_fcrm__btn is-primary" data-action="reasignar" data-ref="reasig-btn"></button></div>';
            var cambios = d.cambios.length ? '<ul class="adt_fcrm__cambios">' + d.cambios.map(function (c) {
                return '<li><div>' + enlace(persona(c.cliente), 'data-abrir="' + c.lead_id + '"') + '<b>' + esc(c.titulo) + '</b>' + (c.detalle ? '<span>' + esc(c.detalle) + '</span>' : '') + '</div>' +
                    '<small>' + fechaHora(c.fecha) + (c.autor ? ' · ' + esc(persona(c.autor)) : '') + '</small></li>';
            }).join('') + '</ul>' : vacio('Aún no hay cambios', 'Aquí verás quién pasó qué oportunidad, a quién y por qué.');
            this._ref('main').addClass('is-equipo').html(
                '<div class="adt_fcrm__head"><div><span class="adt_fcrm__kicker">CRM comercial · Reasignar</span><h1>Reasignar oportunidades</h1>' +
                    '<p>Cuando una asesora se va, sale de vacaciones o tiene demasiada carga</p></div></div>' +
                '<div class="adt_fcrm__pasos">' +
                    paso(1, '¿De quién?', 'Elige la cartera que vas a mover', '<div class="adt_fcrm__personas">' + de + '</div>', 'is-de') +
                    paso(2, '¿Qué oportunidades?', o ? 'Cartera de ' + esc(persona(o.nombre)) : 'Las que no tienen asesora', que, 'is-que') +
                    paso(3, '¿A quién?', 'Primero quien tiene menos carga', a, 'is-a') + '</div>' +
                '<section class="adt_fcrm__panel"><div class="adt_fcrm__panel-head"><h2 class="adt_fcrm__h2">Últimos cambios</h2><p>También quedan en la historia de cada oportunidad</p></div>' + cambios + '</section>');
            self._pintarReasignar();
        },

        _reasigElegidas: function () {
            var fuera = this.reasig.fuera;
            return _.pluck(this.reasignar.items, 'id').filter(function (id) { return !fuera[id]; });
        },

        /** Conteo, aviso y botón según lo elegido (sin repintar las listas: no se pierde el foco ni el scroll). */
        _pintarReasignar: function () {
            var d = this.reasignar;
            var r = this.reasig;
            var n = this._reasigElegidas().length;
            var total = d.items.length;
            var o = _.findWhere(d.personas, {id: d.origen});
            var t = _.findWhere(d.personas, {id: r.destino});
            var libre = r.destino === 'libre';
            var sueltas = o && r.sueltas && !libre ? o.sueltas : 0;
            var listo = (t || libre) && (n || sueltas);
            this.$('[data-reasig="todas"]').prop({checked: total > 0 && n === total, indeterminate: n > 0 && n < total});
            this._ref('reasig-n').text(n === total ? 'Todas (' + total + ')' : n + ' de ' + total + ' elegidas');
            this.$('.adt_fcrm__persona').each(function () {
                this.classList.toggle('is-elegida', this.querySelector('input').checked);
            });
            this._ref('reasig-aviso').text(!n && !sueltas ? 'Elige al menos una oportunidad.'
                : (!t && !libre ? 'Elige quién las recibe.'
                    : (libre ? 'Quedarán en «Sin asesora» hasta que alguien las tome o tú las asignes.'
                        : persona(t.nombre) + ' quedará con ' + plural(t.abiertas + n, 'oportunidad abierta', 'oportunidades abiertas') + (o ? ' y ' + persona(o.nombre) + ' con ' + (total - n) : '') + '. Le llega un aviso en la app.')));
            this._ref('reasig-btn').prop('disabled', !listo).text(!listo ? 'Reasignar'
                : (libre ? 'Dejar ' + plural(n, 'libre', 'libres') : 'Pasar ' + (n ? plural(n, 'oportunidad', 'oportunidades') : plural(sueltas, 'actividad', 'actividades')) + ' a ' + persona(t.nombre).split(' ')[0]));
        },

        _onReasig: function (ev) {
            var el = ev.currentTarget;
            var r = this.reasig;
            var dato = el.getAttribute('data-reasig');
            var valor = el.value === 'libre' ? 'libre' : parseInt(el.value, 10);
            if (dato === 'origen') {
                return this._elegirOrigen(valor);
            }
            if (dato === 'destino') {
                r.destino = valor;
            } else if (dato === 'todas') {
                r.fuera = el.checked ? {} : _.object(this.reasignar.items.map(function (i) { return [i.id, true]; }));
                this.$('[data-reasig-lead]').prop('checked', el.checked);
            } else if (dato === 'sueltas') {
                r.sueltas = el.checked;
            } else {
                r.motivo = el.value;
                return;
            }
            this._pintarReasignar();
        },

        _onReasigLead: function (ev) {
            var id = ev.currentTarget.getAttribute('data-reasig-lead');
            if (ev.currentTarget.checked) {
                delete this.reasig.fuera[id];
            } else {
                this.reasig.fuera[id] = true;
            }
            this._pintarReasignar();
        },

        _elegirOrigen: function (id) {
            var self = this;
            this.reasigPide = id;
            return this._cargarSeccion().then(function () {
                self.$('[data-reasig="origen"]:checked').trigger('focus');
            });
        },

        /** «Reasignar» en la tarjeta de una asesora (Equipo): abre la sección con su cartera. */
        _onElegirOrigen: function (ev) {
            this.reasigPide = parseInt(ev.currentTarget.getAttribute('data-reasignar'), 10);
            this._irA('reasignar');
        },

        _onReasignar: function (ev) {
            var self = this;
            var r = this.reasig;
            var t = _.findWhere(this.reasignar.personas, {id: r.destino});
            ev.currentTarget.disabled = true;
            this._llamar('crm_reasignar_elegidas', {origen_id: r.origen, destino_id: r.destino, lead_ids: this._reasigElegidas(),
                sueltas: r.sueltas && r.destino !== 'libre', motivo: r.motivo}).then(function (n) {
                self._avisar([n.oportunidades ? plural(n.oportunidades, 'oportunidad', 'oportunidades') : '',
                    n.actividades ? plural(n.actividades, 'actividad', 'actividades') : ''].filter(Boolean).join(' y ') +
                    (t ? ' → ' + persona(t.nombre) + '.' : ' → sin asesora.') + (n.omitidas ? ' ' + plural(n.omitidas, 'ya había cambiado', 'ya habían cambiado') + ' de asesora y no se tocó.' : ''), 'success');
                _.extend(r, {destino: '', fuera: {}, motivo: '', sueltas: true});
                return self._cargarSeccion();
            }).guardedCatch(function (err) {
                self._pintarReasignar();
                self._avisar(mensajeError(err, 'No se pudo reasignar.'), 'danger');
            });
        },

        _onMes: function (ev) {
            this.mes = ev.currentTarget.value;
            this._cargarSeccion();
        },

        _onExportar: function (ev) {
            var self = this;
            var btn = ev.currentTarget;
            btn.disabled = true;
            this._llamar('crm_equipo_exportar', {mes: this.mes}).then(function (r) {
                btn.disabled = false;
                var a = document.createElement('a');
                a.href = 'data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,' + r.contenido;
                a.download = r.nombre;
                document.body.appendChild(a);
                a.click();
                a.remove();
            }).guardedCatch(function (err) {
                btn.disabled = false;
                self._avisar(mensajeError(err, 'No se pudo exportar.'), 'danger');
            });
        },

        _onCartera: function (ev) {
            this.asesora = ev.currentTarget.getAttribute('data-cartera');
            this.filtro = this.busqueda = this.canal = '';
            this.vista = 'abiertas';
            this._irA('tablero');
        },

        _onReporte: function (ev) {
            var self = this;
            this._llamar('crm_reporte', {clave: ev.currentTarget.getAttribute('data-reporte')}).then(function (accion) {
                return self.do_action(accion, {on_close: function () { self._recargarTodo(); }});
            }).guardedCatch(function (err) {
                self._avisar(mensajeError(err, 'No se pudo abrir.'), 'danger');
            });
        },

        // ============================================================ AJUSTES

        _valorRegla: function (clave) {
            var v = this.ajustes.reglas[clave];
            if (clave === 'inicial_minima_pct') {
                return v ? v + '% del precio' : '';
            }
            if (clave === 'plazos_simulacion') {
                return v.length ? v.join(', ') + ' meses' : '';
            }
            if (clave === 'vigencia_simulacion') {
                return v ? plural(v, 'día', 'días') : '';
            }
            return this.ajustes.requisitos.filter(function (r) { return _.contains(v, r[0]); }).map(function (r) { return r[1]; }).join(', ');
        },

        _renderAjustes: function () {
            var self = this;
            var d = this.ajustes;
            var regla = function (clave, titulo, texto, falta) {
                var v = self._valorRegla(clave);
                return '<li><div><b>' + titulo + '</b><span class="adt_fcrm__small">' + texto + '</span></div>' +
                    '<button type="button" class="adt_fcrm__regla' + (v ? ' is-definida' : '') + '" data-regla="' + clave + '">' + esc(v || falta) + '</button></li>';
            };
            this._ref('main').addClass('is-ajustes').html(
                '<div class="adt_fcrm__head"><div><span class="adt_fcrm__kicker">CRM comercial · Ajustes</span><h1>Ajustes del CRM</h1>' +
                    '<p>Las reglas con las que trabaja todo el equipo. Aquí no hay datos de personas.</p></div>' +
                    '<div class="adt_fcrm__row"><button type="button" class="adt_fcrm__btn is-primary" data-action="guardar-ritmo">Guardar cambios</button></div></div>' +
                '<div class="adt_fcrm__cols is-start">' +
                    '<section class="adt_fcrm__panel" style="flex:2 1 560px"><div class="adt_fcrm__panel-head"><div><h2 class="adt_fcrm__h2">Ritmo por etapa</h2>' +
                        enlace('Acciones automáticas', 'data-reporte="ritmo"') + '</div><p>Tiempo máximo en cada etapa antes de marcar la oportunidad como estancada</p></div>' +
                        '<div class="adt_fcrm__table-wrap is-plana"><table class="adt_fcrm__table is-ritmo"><thead><tr><th scope="col" style="width:34%">Etapa</th><th scope="col" style="width:26%">Tiempo máximo</th>' +
                            '<th scope="col" class="is-num" style="width:18%">En etapa ahora</th><th scope="col" class="is-num" style="width:22%">Fuera de ritmo</th></tr></thead><tbody>' +
                        d.etapas.map(function (e, n) {
                            return '<tr><th scope="row"><div class="adt_fcrm__row"><span aria-hidden="true" class="adt_fcrm__dot s' + (n + 1) + '"></span><span>' + esc(e.nombre) + '</span></div></th>' +
                                '<td><input type="number" min="1" max="365" aria-label="Días máximos en ' + esc(e.nombre) + '" data-ritmo="' + e.clave + '" value="' + e.dias + '"/> <span class="adt_fcrm__muted">días</span></td>' +
                                '<td class="is-num">' + e.n + '</td><td class="is-num">' + (e.fuera ? pill(e.fuera + ' fuera', 'crit') : pill('Al día', 'ok')) + '</td></tr>';
                        }).join('') + '</tbody></table></div></section>' +
                    '<section class="adt_fcrm__panel" style="flex:1 1 340px"><div class="adt_fcrm__panel-head"><h2 class="adt_fcrm__h2">Motivos de pérdida</h2><p>Opciones que ve la asesora al cerrar una oportunidad como perdida</p></div>' +
                        '<ul class="adt_fcrm__lista">' + d.motivos.map(function (m) {
                            return '<li><button type="button" class="adt_fcrm__lista-btn" title="Cambiar o quitar" data-motivo="' + m.id + '">' + esc(m.nombre) + '</button>' +
                                '<span class="adt_fcrm__small">' + plural(m.usos, 'uso', 'usos') + '</span></li>';
                        }).join('') + '</ul><button type="button" class="adt_fcrm__btn" style="align-self:flex-start" data-motivo="">' + svg('mas', 16, 2.4) + 'Agregar motivo</button></section>' +
                '</div>' +
                '<section class="adt_fcrm__panel"><div class="adt_fcrm__panel-head"><div><h2 class="adt_fcrm__h2">Reglas comerciales</h2>' +
                    enlace('Reparto, protección y avisos', 'data-reporte="reglas"') + '</div><p>Condiciones que aplican al simular y al avanzar una oportunidad</p></div><ul class="adt_fcrm__lista is-reglas">' +
                    regla('inicial_minima_pct', 'Inicial mínima', 'Porcentaje del precio que debe cubrir el prospecto', 'Definir % mínimo') +
                    regla('plazos_simulacion', 'Plazos permitidos', 'Plazos que la asesora puede ofrecer al simular', 'Definir plazos') +
                    regla('vigencia_simulacion', 'Vigencia de la simulación', 'Días antes de pedir una simulación nueva', 'Definir días') +
                    regla('requisitos_evaluacion', 'Requisitos para evaluación', 'Datos obligatorios antes de pasar de etapa', 'Definir requisitos') +
                '</ul></section>');
        },

        _onGuardarRitmo: function (ev) {
            var self = this;
            var btn = ev.currentTarget;
            var dias = {};
            this.$('[data-ritmo]').each(function () { dias[this.getAttribute('data-ritmo')] = this.value; });
            btn.disabled = true;
            this._llamar('crm_ajustes_ritmo', {dias: dias}).then(function () {
                self._avisar('Cambios guardados.', 'success');
                return self._cargarSeccion();
            }).guardedCatch(function (err) {
                btn.disabled = false;
                self._avisar(mensajeError(err, 'No se pudo guardar.'), 'danger');
            });
        },

        _onRegla: function (ev) {
            var self = this;
            var clave = ev.currentTarget.getAttribute('data-regla');
            var regla = {
                inicial_minima_pct: ['Inicial mínima', 'Al simular para un prospecto no se aceptará una inicial menor. Vacío: sin mínimo.', 'Porcentaje del precio (%)'],
                plazos_simulacion: ['Plazos permitidos', 'Son los que ofrece la app y los únicos que se aceptan al simular para un prospecto.', 'Meses, separados por coma'],
                vigencia_simulacion: ['Vigencia de la simulación', 'Pasados estos días se pide una simulación nueva antes de Evaluación. Vacío: no vence.', 'Días'],
                requisitos_evaluacion: ['Requisitos para evaluación', 'Sin estos datos no se podrá pasar la oportunidad a Evaluación.', ''],
                comision_pct: ['Comisión por venta', 'Porcentaje sobre el monto financiado de cada venta ganada. Vacío: sin definir.', 'Comisión (%)'],
            }[clave];
            var valor = clave === 'comision_pct' ? this.equipo.comision_pct : this.ajustes.reglas[clave];
            var control = clave === 'requisitos_evaluacion'
                ? '<div>' + this.ajustes.requisitos.map(function (r) {
                    return '<label class="adt_fcrm__check"><input type="checkbox" value="' + r[0] + '"' + (_.contains(valor, r[0]) ? ' checked' : '') + '/> ' + esc(r[1]) + '</label>';
                }).join('') + '</div>'
                : campo(regla[2], '<input class="adt_fcrm__input" name="valor" type="' + (clave === 'plazos_simulacion' ? 'text' : 'number') + '" min="0" step="' +
                    (clave === 'vigencia_simulacion' ? '1' : 'any') + '" value="' + esc(Array.isArray(valor) ? valor.join(', ') : (valor || '')) + '"/>');
            self.modal = {accion: 'regla', clave: clave};
            this._mostrarModal('<h2 class="adt_fcrm__h2">' + regla[0] + '</h2><p>' + regla[1] + '</p>' + control + this._htmlPieModal('Guardar', 'is-primary'));
        },

        _onMotivo: function (ev) {
            var id = parseInt(ev.currentTarget.getAttribute('data-motivo'), 10) || null;
            var m = id ? _.findWhere(this.ajustes.motivos, {id: id}) : {nombre: ''};
            this.modal = {accion: 'motivo', id: id};
            this._mostrarModal('<h2 class="adt_fcrm__h2">' + (id ? 'Motivo de pérdida' : 'Agregar motivo') + '</h2>' +
                campo('Motivo', '<input class="adt_fcrm__input" name="nombre" type="text" value="' + esc(m.nombre) + '" placeholder="Ej.: Inicial insuficiente"/>') +
                (id ? '<div>' + enlace('Quitar de la lista', 'data-action="archivar-motivo"') + '<div class="adt_fcrm__small">Las oportunidades que ya lo usan lo conservan.</div></div>' : '') +
                this._htmlPieModal(id ? 'Guardar' : 'Agregar', 'is-primary'));
        },

        _onArchivarMotivo: function () {
            var self = this;
            this._llamar('crm_ajustes_motivo', {nombre: '', motivo_id: this.modal.id, archivar: true}).then(function () {
                self.cat = null;
                self._cerrarModal();
                return self._cargarSeccion();
            }).guardedCatch(function (err) {
                self._ref('modal-error').text(mensajeError(err, 'No se pudo quitar.'));
            });
        },

        // ============================================================ FICHA

        /** Abre la ficha o, si ya está abierta, trae los datos y actualiza solo lo que cambió. */
        _abrirFicha: function (id) {
            var self = this;
            if (!this.ficha || this.ficha.id !== id) {
                this.ficha = {id: id, data: null};
                this.verMenores = this.verTodo = false;
                this._montarFicha();
            }
            $('body').addClass('adt_fcrm--lock');
            return Promise.all([this._llamar('crm_detalle', {lead_id: id}), this._catalogos()]).then(function (r) {
                if (self.ficha && self.ficha.id === id) {
                    self.ficha.data = r[0];
                    self._renderFicha();
                }
            }).guardedCatch(function (err) {
                if (!self.ficha || self.ficha.id !== id) {
                    return;
                }
                if (self.ficha.data) {  // falló al actualizar: se deja lo que ya se veía
                    self._avisar(mensajeError(err, 'No se pudo actualizar la ficha.'), 'danger');
                    return;
                }
                self._ref('drawer').find('[data-zona="cuerpo"]').html(vacio('No se pudo abrir', mensajeError(err, '')) +
                    '<div style="text-align:center">' + enlace('Cerrar', 'data-action="cerrar-ficha"') + '</div>');
            });
        },

        _cerrarFicha: function () {
            this.ficha = null;
            $('body').removeClass('adt_fcrm--lock');
            this._ref('drawer').removeClass('is-open').empty();
        },

        /** Armazón de la ficha: se crea una sola vez por prospecto; después solo se actualizan sus zonas. */
        _montarFicha: function () {
            this.ficha.html = {};
            this._ref('drawer').addClass('is-open').html('<div class="adt_fcrm__drawer-backdrop"></div><aside class="adt_fcrm__drawer" role="dialog" aria-modal="true">' +
                '<header class="adt_fcrm__ficha-head" data-zona="cabecera"></header><div class="adt_fcrm__ficha-scroll" data-zona="cuerpo"><div class="adt_fcrm__cargando">Cargando…</div></div></aside>');
        },

        /** Escribe una zona solo si su contenido cambió: no parpadea ni se pierde lo que se está escribiendo. */
        _pintar: function (zona, html) {
            if (this.ficha.html[zona] !== html) {
                this.ficha.html[zona] = html;
                this._ref('drawer').find('[data-zona="' + zona + '"]').html(html).prop('hidden', !html);
            }
        },

        _renderFicha: function () {
            var d = this.ficha.data;
            if (!this.ficha.lista) {
                this.ficha.lista = true;
                var zona = function (z, clase) { return '<div class="' + (clase || '') + '" data-zona="' + z + '"></div>'; };
                this._ref('drawer').find('[data-zona="cuerpo"]').html('<div class="adt_fcrm__ficha">' +
                    '<div>' + zona('avisos', 'adt_fcrm__zona') + zona('proxima', 'adt_fcrm__zona') + zona('simulacion') + zona('nota') + zona('historia') + '</div>' +
                    '<aside>' + zona('tiempo') + zona('identificacion') + zona('interes') + zona('financiamiento') + zona('gestion') + '</aside></div>');
            }
            this._pintar('cabecera', this._htmlCabeceraFicha(d));
            this._pintar('avisos', this._htmlAvisos(d));
            this._pintar('proxima', this._htmlSiguiente(d));
            this._pintar('simulacion', this._htmlSimulacion(d));
            this._pintar('nota', this._htmlNota());
            this._pintar('historia', this._htmlHistoria(d));
            this._pintar('tiempo', this._htmlTiempo(d));
            this._pintar('identificacion', this._htmlIdentificacion(d));
            this._pintar('interes', this._htmlInteres(d));
            this._pintar('financiamiento', this._htmlFinanciamiento(d));
            this._pintar('gestion', this._htmlGestion(d));
        },

        _htmlCabeceraFicha: function (d) {
            var edit = this.data.puede_editar;
            var estado = d.perdida ? '<span class="adt_fcrm__pill is-crit-solido">' + svg('cerrar', 12, 3) + 'Perdido</span>'
                : (d.ganada ? '<span class="adt_fcrm__pill is-ok-solido">' + svg('check', 12, 3) + 'Ganado</span>' : '<span class="adt_fcrm__pill is-azul-solido">' + esc(d.etapa_texto) + '</span>');
            var tiempo = '<span class="adt_fcrm__pill is-' + (d.ganada ? 'ok' : (d.perdida ? 'crit' : 'azul')) + '">' + svg('reloj', 12, 2.4) + esc(tiempoCliente(d.historia.estado, d.historia.dias)) + '</span>';
            var sub = [d.moto || 'Moto por definir', d.canal_texto ? 'llegó por ' + d.canal_texto : '', d.asesora ? 'asesora ' + d.asesora : 'sin asesora'];
            return '<div class="adt_fcrm__ficha-id"><span class="adt_fcrm__avatar is-52">' + esc(iniciales(d.cliente)) + '</span>' +
                    '<div class="adt_fcrm__ficha-nombre"><div><h1>' + esc(persona(d.cliente)) + '</h1>' + estado + tiempo + '</div><span>' + esc(sub.filter(Boolean).join(' · ')) + '</span></div>' +
                    '<div class="adt_fcrm__ficha-acciones">' +
                        (d.telefono ? '<a class="adt_fcrm__btn" href="tel:' + esc(d.telefono) + '">' + svg('telefono') + esc(telefono(d.telefono)) + '</a>' +
                            '<a class="adt_fcrm__btn is-wa" target="_blank" rel="noopener" href="' + whatsapp(d.telefono) + '">' + svg('whatsapp') + 'WhatsApp</a>' : '') +
                        (edit && d.perdida ? '<button type="button" class="adt_fcrm__btn" data-action="reabrir">Reabrir</button>' : '') +
                        (edit && d.estado === 'abierta' ? '<button type="button" class="adt_fcrm__btn is-danger-ghost" data-action="perder">Marcar perdida</button>' : '') +
                        '<button type="button" class="adt_fcrm__icon-btn" aria-label="Abrir en pantalla completa" title="Abrir en pantalla completa" data-lead-accion="formulario">' + svg('abrir', 18) + '</button>' +
                        '<button type="button" class="adt_fcrm__icon-btn" aria-label="Cerrar" title="Cerrar (Esc)" data-action="cerrar-ficha">' + svg('cerrar', 18, 2.2) + '</button></div></div>' +
                this._htmlPasos(d);
        },

        /** Una barra por etapa, con los días que pasó en ella. Con la oportunidad abierta, clic para moverla. */
        _htmlPasos: function (d) {
            var etapas = this.cat.etapas;
            var actual = _.findIndex(etapas, function (e) { return e.clave === d.etapa; });
            var mover = this.data.puede_editar && d.estado === 'abierta';
            return '<div class="adt_fcrm__steps-wrap"><ol class="adt_fcrm__steps" aria-label="Etapas">' + etapas.map(function (e, j) {
                var t = d.ganada || j <= actual ? d.historia.etapas[e.clave] : null;
                var clase = d.ganada || j < actual ? (e.ganada ? 'is-ok is-ganado' : 'is-ok') : (j === actual ? (d.perdida ? 'is-crit' : 'is-actual') : '');
                var detalle = !t ? '' : (e.ganada ? local(t.desde).format('DD/MM/YYYY') : (t.dias ? plural(t.dias, 'día', 'días') : 'menos de 1 día'));
                var contenido = '<i></i><b>' + esc(e.nombre) + '</b><span>' + (detalle || '&nbsp;') + '</span>';
                return '<li class="' + clase + '">' + (mover && !e.ganada && j !== actual
                    ? '<button type="button" data-mover="' + e.clave + '" title="Mover a «' + esc(e.nombre) + '»">' + contenido + '</button>' : contenido) + '</li>';
            }).join('') + '</ol></div>';
        },

        _htmlAvisos: function (d) {
            var aviso = function (clase, html) { return '<p class="adt_fcrm__aviso is-' + clase + '">' + html + '</p>'; };
            return (d.perdida ? aviso('crit', 'Motivo de la pérdida: ' + esc(d.motivo_perdida || 'sin motivo')) : '') +
                (d.alerta_cliente ? aviso('crit', esc(d.alerta_cliente)) : '') +
                (d.duplicado ? aviso('warn', 'Hay otra oportunidad abierta con el mismo documento o celular: ' +
                    enlace(d.duplicado.nombre, 'data-action="duplicado" data-id="' + d.duplicado.id + '"') + (d.duplicado.asesora ? ' (' + esc(d.duplicado.asesora) + ')' : '')) : '');
        },

        // ---- columna principal

        _htmlSiguiente: function (d) {
            var edit = this.data.puede_editar && !d.perdida;
            var abierta = edit && d.estado === 'abierta';
            if (!d.actividades.length) {
                return abierta ? '<section class="adt_fcrm__proxima"><span>' + svg('reloj', 20) + '</span><div><small>Siguiente paso</small><b>Sin próxima acción</b>' +
                    '<span>Programa una llamada, una visita o el envío de la simulación</span></div><footer><button type="button" class="adt_fcrm__btn is-primary" data-action="programar">Programar</button></footer></section>' : '';
            }
            return d.actividades.map(function (a, n) {
                return '<section class="adt_fcrm__proxima' + (a.vencida ? ' is-vencida' : '') + '"><span>' + svg('documento', 20) + '</span><div>' +
                    '<small>' + (n ? 'Después' : 'Siguiente paso') + ' · ' + (a.vencida ? 'venció el ' + fecha(a.fecha) : (a.hoy ? 'hoy' : diaCorto(a.fecha))) + '</small>' +
                    '<b>' + esc(a.resumen || a.tipo) + '</b><span>' + esc([a.resumen ? a.tipo : '', a.responsable].filter(Boolean).join(' · ')) + '</span>' +
                    (a.nota ? '<span class="adt_fcrm__texto">' + esc(a.nota) + '</span>' : '') + '</div>' +
                    (edit ? '<footer>' + (abierta && !n ? '<button type="button" class="adt_fcrm__btn is-azul" data-action="programar">Programar otra</button>' : '') +
                        '<button type="button" class="adt_fcrm__btn is-azul" data-reprogramar="' + a.id + '">Reprogramar</button>' +
                        '<button type="button" class="adt_fcrm__btn is-primary" data-hecha="' + a.id + '">Marcar como hecha</button></footer>' : '') + '</section>';
            }).join('');
        },

        _htmlSimulacion: function (d) {
            var sims = d.proceso.simulaciones || [];
            var sim = sims[0];
            var abierta = this.data.puede_editar && d.estado === 'abierta';
            if (!sim) {
                return '<section class="adt_fcrm__panel"><header><h2>Simulación</h2></header><span class="adt_fcrm__muted">Aún no se ha simulado el financiamiento.</span>' +
                    (abierta ? '<button type="button" class="adt_fcrm__btn" style="align-self:flex-start" data-lead-accion="simular">' + svg('simulacion') + 'Simular</button>' : '') + '</section>';
            }
            var d2 = function (t, v) { return '<div><span>' + t + '</span><strong>' + esc(v) + '</strong></div>'; };
            var cuota = function (t, v) { return '<div><span>Cuota ' + t + '</span><b>' + dineroExacto(v) + '</b></div>'; };
            return '<section class="adt_fcrm__panel"><header><h2>Simulación</h2><span>' + (d.proceso.simulacion_vencida && abierta ? pill('Vencida', 'warn') + ' ' : '') + esc(sim.nombre) + ' · ' + fechaHora(sim.fecha) + ' · ' +
                    enlace(sims.length > 1 ? 'Ver las ' + sims.length + ' simulaciones' : 'Ver simulación', 'data-lead-accion="simulaciones"') + (abierta ? ' · ' + enlace('Simular de nuevo', 'data-lead-accion="simular"') : '') + '</span></header>' +
                '<div class="adt_fcrm__sim"><div><span>A financiar</span><b>' + dineroExacto(d.monto) + '</b></div>' + d2('Moto', sim.vehiculo || '') + d2('Inicial', dineroExacto(sim.cuota_inicial)) + d2('Plazo', sim.plazo_meses + ' meses') + '</div>' +
                '<div class="adt_fcrm__cuotas">' + cuota('diaria', sim.cuota_diaria) + cuota('semanal', sim.cuota_semanal) + cuota('mensual', sim.cuota_mensual) + '</div></section>';
        },

        _htmlNota: function () {
            var self = this;
            return this.data.puede_editar ? '<form class="adt_fcrm__panel is-junto" data-form="nota"><div class="adt_fcrm__segs" role="group" aria-label="Tipo de registro">' + TIPOS_NOTA.map(function (t) {
                return '<button type="button" aria-pressed="' + (self.notaTipo === t[0]) + '" data-nota-tipo="' + t[0] + '">' + svg(t[0] === 'llamada' ? 'telefono' : t[0], 15) + t[1] + '</button>';
            }).join('') + '</div><textarea class="adt_fcrm__nota" name="texto" rows="3" aria-label="Nota" placeholder="¿Qué conversaste con el prospecto?"></textarea>' +
                '<div class="adt_fcrm__entre"><span>Queda registrado en la historia de la oportunidad</span><button type="submit" class="adt_fcrm__btn is-primary">' + svg('enviar') + 'Registrar</button></div></form>' : '';
        },

        /** La historia en orden, desde el canal por el que llegó. De entrada solo lo principal. */
        _htmlHistoria: function (d) {
            var self = this;
            var h = d.historia;
            var menores = _.where(d.historial, {menor: true}).length;
            var eventos = d.historial.filter(function (e) { return !e.menor; });
            var ocultos = eventos.filter(function (e) { return !PRINCIPALES[e.tipo]; }).length;
            var visibles = d.historial.filter(function (e) { return e.menor ? self.verMenores : (self.verTodo || PRINCIPALES[e.tipo]); });
            var grupos = _.groupBy(visibles, 'dia');
            var html = Object.keys(grupos).map(Number).sort(function (a, b) { return a - b; }).map(function (n) {
                return '<div class="adt_fcrm__dia"><b>' + (n ? 'A ' + (n === 1 ? 'un día' : 'los ' + n + ' días') : 'Primer día') + '</b><span>' + esc(local(grupos[n][0].fecha).format('dddd D [de] MMMM YYYY')) + '</span></div>' +
                    '<ol class="adt_fcrm__linea">' + grupos[n].map(function (e) {
                        var icono = e.tipo === 'inicio' ? ({whatsapp: 'whatsapp', llamada: 'telefono', link: 'enviar', tienda: 'visita', referido: 'equipo'}[h.canal] || 'mas') : (ICONO_EVENTO[e.tipo] || 'nota');
                        var clase = e.tipo === 'inicio' ? 'is-inicio' : (e.tipo === 'ganada' ? 'is-ok' : (e.tipo === 'perdida' ? 'is-crit' : (e.tono === 'atencion' ? 'is-warn' : '')));
                        var texto = e.tipo === 'ganada' ? (h.dias ? plural(h.dias, 'día', 'días') : duracion(h.minutos)) + ' después del primer contacto.' : e.texto;
                        return '<li><div><span class="' + clase + '">' + svg(icono, 15) + '</span><i></i></div><div><div><b>' + esc(e.titulo) + '</b>' +
                            '<span title="' + fechaHora(e.fecha) + '">' + local(e.fecha).format('HH:mm') + (e.autor ? ' · ' + esc(e.autor) : '') + '</span>' +
                            (e.resultado ? pill(e.resultado, {ok: 'ok', critico: 'crit', atencion: 'warn', info: 'azul'}[e.tono]) : '') + '</div>' +
                            (texto ? '<p>' + esc(texto).replace(/\n/g, '<br/>') + '</p>' : '') + e.cambios.map(function (c) {
                                return '<p>' + esc(c.campo) + ': ' + (c.antes ? esc(c.antes) + ' → ' : '') + esc(c.despues || 'vacío') + '</p>';
                            }).join('') + '</div></li>';
                    }).join('') + '</ol>';
            }).join('');
            return '<section class="adt_fcrm__panel"><header><h2>Historia <span>· ' + eventos.length + '</span></h2>' +
                (menores ? enlace(this.verMenores ? 'Ocultar cambios de datos' : 'Ver también ' + plural(menores, 'cambio de datos', 'cambios de datos'), 'data-ver="verMenores"') : '') + '</header>' + html +
                (ocultos ? '<button type="button" class="adt_fcrm__btn" style="align-self:flex-start" data-ver="verTodo">' + (this.verTodo ? 'Ver solo lo principal' : 'Ver los ' + eventos.length + ' eventos') + '</button>' : '') + '</section>';
        },

        _onVer: function (ev) {
            var clave = ev.currentTarget.getAttribute('data-ver');
            this[clave] = !this[clave];
            this._pintar('historia', this._htmlHistoria(this.ficha.data));
        },

        // ---- columna lateral

        _htmlTiempo: function (d) {
            var h = d.historia;
            var cerrada = h.estado !== 'abierta';
            var kv = function (t, v) { return '<div><span>' + t + '</span><strong>' + esc(v || 'Sin registrar') + '</strong></div>'; };
            return '<section class="adt_fcrm__panel is-' + h.estado + '"><div class="adt_fcrm__tiempo"><span>' +
                    {ganada: 'Tiempo para adquirir al cliente', perdida: 'Tiempo hasta perderlo', abierta: 'Tiempo de seguimiento'}[h.estado] + '</span>' +
                    '<b>' + (h.dias ? plural(h.dias, 'día', 'días') : (cerrada ? 'Mismo día' : 'Llegó hoy')) + '</b>' +
                    '<small>' + (h.dias ? 'desde el primer contacto' + (cerrada ? '' : ', sigue abierta') : duracion(h.minutos) + ' desde el primer contacto') + '</small></div>' +
                '<div class="adt_fcrm__kv">' + kv('Llegó por', d.canal_texto) + kv('Contactos registrados', String(h.contactos)) + kv('Primer contacto', fechaHora(h.inicio)) +
                    (cerrada ? kv(h.estado === 'ganada' ? 'Se ganó' : 'Se perdió', fechaHora(h.fin)) : kv('Etapa actual', d.etapa_texto)) + '</div></section>';
        },

        /** Fila «dato: valor». Con `clave` se edita con un clic. */
        _fila: function (etiqueta, valor, clave) {
            var editable = clave && this.data.puede_editar;
            return '<div><dt>' + esc(etiqueta) + '</dt><dd>' + (editable
                ? '<button type="button" class="' + (valor ? 'adt_fcrm__valor' : 'adt_fcrm__link') + '" data-editar="' + clave + '" title="Editar">' + esc(valor || 'Agregar') + '</button>'
                : (valor ? '<span>' + esc(valor) + '</span>' : '<span class="is-vacio">Sin registrar</span>')) + '</dd></div>';
        },

        _htmlIdentificacion: function (d) {
            var pr = d.prospecto;
            return '<section class="adt_fcrm__panel is-junto"><header class="is-centro"><h2>Identificación</h2>' +
                    (this.data.puede_editar && pr.documento ? '<button type="button" class="adt_fcrm__btn" data-lead-accion="consultar" title="Completa los nombres con RENIEC / Migraciones">' + svg('buscar') + 'Consultar documento</button>' : '') + '</header>' +
                '<dl class="adt_fcrm__datos">' + this._fila('DNI / CE', pr.documento, 'documento') + this._fila('Nombres', pr.nombres, 'nombres') + this._fila('Apellido paterno', pr.apellido_paterno, 'apellido_paterno') +
                    this._fila('Apellido materno', pr.apellido_materno, 'apellido_materno') + this._fila('Celular', telefono(pr.celular), 'celular') + this._fila('Correo', pr.email, 'email') + '</dl></section>';
        },

        _htmlInteres: function (d) {
            var pr = d.prospecto;
            return '<section class="adt_fcrm__panel is-junto"><h2>Interés y capacidad de pago</h2><dl class="adt_fcrm__datos">' + this._fila('Moto de interés', d.moto, 'vehiculo_id') +
                this._fila('Perfil', (_.find(this.cat.perfiles, function (p) { return p[0] === pr.perfil; }) || [])[1], 'perfil') +
                this._fila('Inicial disponible', pr.inicial ? dineroExacto(pr.inicial) : '', 'inicial') + this._fila('Ingreso mensual estimado', pr.ingreso ? dineroExacto(pr.ingreso) : '', 'ingreso') + '</dl>' +
                (this.data.puede_editar ? '<span class="adt_fcrm__ayuda">Haz clic en un dato para editarlo; se guarda al salir del campo.</span>' : '') + '</section>';
        },

        /** Lo que enlaza la oportunidad con el resto de ADT. */
        _htmlFinanciamiento: function (d) {
            var p = d.proceso;
            var abierta = this.data.puede_editar && d.estado === 'abierta';
            var fila = function (etiqueta, texto, accion, boton) {
                return '<div><dt>' + etiqueta + '</dt><dd>' + (texto ? '<span>' + esc(texto) + '</span>' : '') + (boton ? enlace(boton, 'data-lead-accion="' + accion + '"') : '') + '</dd></div>';
            };
            return '<section class="adt_fcrm__panel is-junto"><h2>Proceso de financiamiento</h2><dl class="adt_fcrm__datos">' +
                fila('Cliente', d.cliente_id ? 'Registrado' : 'Por registrar', d.cliente_id ? 'cliente' : 'crear_cliente', d.cliente_id ? 'Abrir' : (abierta ? 'Crear' : '')) +
                fila('Sentinel', {vigente: 'Vigente', vencido: 'Vencido'}[p.sentinel.estado] || 'Sin reporte', 'sentinel', p.sentinel.id ? 'Abrir' : '') +
                fila('Expediente', p.expediente ? p.expediente.estado : 'Pendiente', 'expediente', p.expediente ? 'Abrir' : (abierta ? 'Crear' : '')) +
                fila('Crédito', p.cuenta ? mayuscula(p.cuenta.estado) : 'Pendiente', 'cuenta', p.cuenta ? 'Abrir' : '') + '</dl></section>';
        },

        _htmlGestion: function (d) {
            var pr = d.prospecto;
            return '<section class="adt_fcrm__panel is-junto"><h2>Gestión</h2><dl class="adt_fcrm__datos">' + this._fila('Asesora', d.asesora, 'user_id') + this._fila('Canal', d.canal_texto, 'canal') +
                this._fila('Tipo', d.tipo_texto, 'tipo') + (d.referido_por ? this._fila('Referido por', persona(d.referido_por)) : '') + (d.origen.campana ? this._fila('Campaña', d.origen.campana) : '') +
                this._fila('Notas', pr.notas, 'notas') + '</dl></section>';
        },

        // ---- edición con un clic

        _onEditar: function (ev) {
            var clave = ev.currentTarget.getAttribute('data-editar');
            var valor = this.ficha.data.prospecto[clave];
            valor = valor === false || valor === null || valor === undefined ? '' : valor;
            var c = this.cat;
            var listas = {vehiculo_id: [c.vehiculos, 'Por definir'], perfil: [c.perfiles, '—'], user_id: [c.usuarios, 'Sin asesora'], canal: [c.canales], tipo: [c.tipos]};
            var at = ' class="adt_fcrm__editor" data-editor="' + clave + '" aria-label="Nuevo valor"';
            var html = listas[clave] ? '<select' + at + '>' + opciones(listas[clave][0], valor, listas[clave][1]) + '</select>'
                : (clave === 'notas' ? '<textarea rows="3"' + at + '>' + esc(valor) + '</textarea>'
                    : '<input type="' + (clave === 'inicial' || clave === 'ingreso' ? 'number" min="0" step="0.01' : 'text') + '"' + at + ' value="' + esc(valor || '') + '"/>');
            var $dd = $(ev.currentTarget).closest('dd').html(html);
            var el = $dd.children()[0];
            el.focus();
            if (el.select && el.tagName === 'INPUT') {
                el.select();
            }
        },

        _onEditorTecla: function (ev) {
            if (ev.key === 'Escape') {
                ev.stopPropagation();  // cancela el dato, no cierra la ficha
                ev.currentTarget.setAttribute('data-cancelar', '1');
                ev.currentTarget.blur();
            } else if (ev.key === 'Enter' && ev.currentTarget.tagName !== 'TEXTAREA') {
                ev.preventDefault();
                ev.currentTarget.blur();
            }
        },

        _onEditorCambio: function (ev) {
            if (ev.currentTarget.tagName === 'SELECT') {
                ev.currentTarget.blur();
            }
        },

        _onEditorSalir: function (ev) {
            var self = this;
            var el = ev.currentTarget;
            if (!this.ficha || el.disabled) {
                return;
            }
            var id = this.ficha.id;
            var clave = el.getAttribute('data-editor');
            var antes = this.ficha.data.prospecto[clave];
            antes = antes === false || antes === null || antes === undefined ? '' : antes;
            var numero = clave === 'inicial' || clave === 'ingreso';
            var restaurar = function () {
                if (self.ficha && self.ficha.id === id) {
                    ['identificacion', 'interes', 'gestion'].forEach(function (z) {
                        if ($(el).closest('[data-zona]').attr('data-zona') === z) {
                            self.ficha.html[z] = null;  // obliga a volver a pintar la zona
                        }
                    });
                    self._renderFicha();
                }
            };
            if (el.hasAttribute('data-cancelar') || (numero ? Number(el.value || 0) === Number(antes || 0) : String(el.value).trim() === String(antes))) {
                restaurar();
                return;
            }
            var valores = {};
            valores[clave] = el.value;
            el.disabled = true;
            this._llamar('crm_guardar', {lead_id: id, valores: valores}).then(function () {
                if (!self.ficha || self.ficha.id !== id) {
                    return self._cargarSeccion();
                }
                self.ficha.html[$(el).closest('[data-zona]').attr('data-zona')] = null;
                return self._recargarTodo();
            }).guardedCatch(function (err) {
                self._avisar(mensajeError(err, 'No se pudo guardar.'), 'danger');
                restaurar();
            });
        },

        // ---- actividades y notas

        _onProgramar: function () {
            var d = this.ficha.data;
            var c = this.cat;
            var tipo = c.tipos_actividad[0];
            this.modal = {accion: 'programar', id: d.id};
            this._mostrarModal('<h2 class="adt_fcrm__h2">Programar actividad</h2><div class="adt_fcrm__form">' +
                campo('Tipo', '<select class="adt_fcrm__input" name="tipo_id" data-ref="act-tipo">' + opciones(c.tipos_actividad, tipo && tipo.id) + '</select>') +
                campo('Fecha', '<input class="adt_fcrm__input" type="date" name="fecha" value="' + moment().add(tipo ? tipo.dias : 0, 'days').format('YYYY-MM-DD') + '"/>') +
                campo('Resumen', '<input class="adt_fcrm__input" type="text" name="resumen" placeholder="Ej.: enviar simulación por WhatsApp"/>') +
                campo('Responsable', '<select class="adt_fcrm__input" name="user_id">' + opciones(c.usuarios, d.asesora_id || c.uid) + '</select>') +
                campo('Nota (opcional)', '<textarea class="adt_fcrm__input" name="nota" rows="2"></textarea>', true) + '</div>' + this._htmlPieModal('Programar', 'is-primary'), 'is-wide');
        },

        _onActividadTipo: function (ev) {
            var tipo = _.findWhere(this.cat.tipos_actividad, {id: parseInt(ev.currentTarget.value, 10)});
            if (tipo) {
                this._ref('modal').find('[name="fecha"]').val(moment().add(tipo.dias || 0, 'days').format('YYYY-MM-DD'));
            }
        },

        _actividadModal: function (id, accion, titulo, control) {
            var act = _.findWhere(this.ficha.data.actividades, {id: id}) || {};
            this.modal = {accion: accion, id: id};
            this._mostrarModal('<h2 class="adt_fcrm__h2">' + titulo + '</h2><p>' + esc(act.resumen || act.tipo || '') + '</p>' + control(act) + this._htmlPieModal(titulo, 'is-primary'));
        },
        _onHecha: function (ev) {
            this._actividadModal(parseInt(ev.currentTarget.getAttribute('data-hecha'), 10), 'hecha', 'Marcar como hecha', function () {
                return campo('¿Qué pasó? (opcional)', '<textarea class="adt_fcrm__input" name="comentario" rows="3" placeholder="Ej.: le interesa la moto, envía documentos el lunes"></textarea>');
            });
        },
        _onReprogramar: function (ev) {
            this._actividadModal(parseInt(ev.currentTarget.getAttribute('data-reprogramar'), 10), 'reprogramar', 'Reprogramar', function (a) {
                var hoy = moment().format('YYYY-MM-DD');
                return campo('Nueva fecha', '<input class="adt_fcrm__input" type="date" name="fecha" min="' + hoy + '" value="' + (a.fecha > hoy ? a.fecha : moment().add(1, 'days').format('YYYY-MM-DD')) + '"/>');
            });
        },

        _onNotaTipo: function (ev) {
            this.notaTipo = ev.currentTarget.getAttribute('data-nota-tipo');
            $(ev.currentTarget).attr('aria-pressed', true).siblings().attr('aria-pressed', false);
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
                $t.val('');
                btn.prop('disabled', false);
                self._avisar('Registrado en la historia.', 'success');
                return self.ficha && self._abrirFicha(self.ficha.id);
            }).guardedCatch(function (err) {
                btn.prop('disabled', false);
                self._avisar(mensajeError(err, 'No se pudo registrar.'), 'danger');
            });
        },

        // ---- acciones de la ficha

        _onMover: function (ev) {
            this._mover([this.ficha.id], ev.currentTarget.getAttribute('data-mover'));
        },

        _onLeadAccion: function (ev) {
            var self = this;
            var btn = ev.currentTarget;
            btn.disabled = true;
            return this._llamar('crm_accion', {lead_id: this.ficha.id, accion: btn.getAttribute('data-lead-accion')}).then(function (res) {
                btn.disabled = false;
                if (res.mensaje) {
                    self._avisar(res.mensaje, 'success');
                    return self._recargarTodo();
                }
                if (res.accion && res.accion.target === 'new') {
                    // Asistente de simulación: al cerrarlo se actualiza la ficha.
                    return self.do_action(res.accion, {on_close: function () { self._recargarTodo(); }});
                }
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
                self._mostrarModal('<h2 class="adt_fcrm__h2">Marcar como perdida</h2><p>' + esc(persona(self.ficha.data.cliente)) + '. Podrás reabrirla después.</p>' +
                    campo('Motivo', '<select class="adt_fcrm__input" name="motivo_id">' + opciones(c.motivos, '', 'Elige el motivo') + '</select>') +
                    campo('Comentario (opcional)', '<textarea class="adt_fcrm__input" name="nota" rows="2"></textarea>') + self._htmlPieModal('Marcar perdida', 'is-danger'));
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
            this._abrirFicha(parseInt(ev.currentTarget.getAttribute('data-id'), 10));
        },

        // ------------------------------------------------------------ nueva oportunidad

        _onNueva: function () {
            var self = this;
            this._catalogos().then(function (c) {
                var texto = function (n, ph) { return '<input class="adt_fcrm__input" type="text" name="' + n + '"' + (ph ? ' placeholder="' + ph + '"' : '') + '/>'; };
                var sel = function (n, html) { return '<select class="adt_fcrm__input" name="' + n + '">' + html + '</select>'; };
                self.modal = {accion: 'nueva'};
                self._mostrarModal('<h2 class="adt_fcrm__h2">Nueva oportunidad</h2><p>Con el DNI o el celular se evita registrar dos veces al mismo prospecto.</p><div class="adt_fcrm__form">' +
                    campo('DNI / CE', texto('documento', '8 dígitos (DNI) o 9 a 12 (CE)')) + campo('Celular', texto('celular', '9 dígitos')) +
                    campo('Nombres', texto('nombres')) + campo('Apellido paterno', texto('apellido_paterno')) +
                    campo('Moto de interés', sel('vehiculo_id', opciones(c.vehiculos, '', 'Por definir'))) + campo('Canal', sel('canal', opciones(c.canales, 'tienda'))) +
                    campo('Tipo', sel('tipo', opciones(c.tipos, 'nueva'))) + campo('Asesora', sel('user_id', opciones(c.usuarios, c.uid, 'Sin asesora'))) +
                    campo('Notas (opcional)', '<textarea class="adt_fcrm__input" name="notas" rows="2" placeholder="Ej.: trabaja de mototaxista en SJL, tiene S/ 1,500 de inicial"></textarea>', true) +
                    '</div>' + self._htmlPieModal('Crear oportunidad', 'is-primary'), 'is-wide');
            });
        },

        _crear: function (v, forzar) {
            var self = this;
            return this._llamar('crm_guardar', {valores: v, forzar: !!forzar}).then(function (res) {
                if (res.duplicado) {
                    var dup = res.duplicado;
                    self.modal = {accion: 'duplicado', valores: v, id: dup.id};
                    self._mostrarModal('<h2 class="adt_fcrm__h2">Este prospecto ya tiene una oportunidad abierta</h2><p>' + esc(dup.nombre) + ' · ' + esc(dup.etapa) +
                        (dup.asesora ? ' · ' + esc(dup.asesora) : ' · sin asesora') + '. Lo normal es continuar esa en lugar de crear otra.</p><div class="adt_fcrm__modal-error" data-ref="modal-error"></div>' +
                        '<div class="adt_fcrm__pie"><button type="button" class="adt_fcrm__btn" data-action="confirmar" data-forzar="1">Crear otra igual</button>' +
                        '<button type="button" class="adt_fcrm__btn is-primary" data-action="confirmar">Abrir la existente</button></div>');
                    return;
                }
                self._cerrarModal();
                self._avisar('Oportunidad creada.', 'success');
                return Promise.all([self._abrirFicha(res.id), self._cargar(false)]);
            });
        },

        // ------------------------------------------------------------ modal

        _htmlPieModal: function (boton, clase) {
            return '<div class="adt_fcrm__modal-error" data-ref="modal-error"></div><div class="adt_fcrm__pie"><button type="button" class="adt_fcrm__btn" data-modal-close>Cancelar</button>' +
                '<button type="button" class="adt_fcrm__btn ' + clase + '" data-action="confirmar">' + esc(boton) + '</button></div>';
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
            var $error = this._ref('modal-error').text('');
            var listo = function (mensaje) {
                return function () {
                    self._cerrarModal();
                    self._avisar(mensaje, 'success');
                    return self._recargarTodo();
                };
            };
            var promesa;
            if (m.accion === 'nueva') {
                if (!v.documento && !v.celular && !v.nombres) {
                    $error.text('Indica al menos el documento, el celular o el nombre.');
                    return;
                }
                promesa = this._crear(v, false);
            } else if (m.accion === 'duplicado') {
                if (!btn.getAttribute('data-forzar')) {
                    this._cerrarModal();
                    return this._abrirFicha(m.id);
                }
                promesa = this._crear(m.valores, true);
            } else if (m.accion === 'perder') {
                if (!v.motivo_id) {
                    $error.text('Elige el motivo.');
                    return;
                }
                promesa = this._llamar('crm_perder', {ids: m.ids, motivo_id: parseInt(v.motivo_id, 10), nota: v.nota || null}).then(listo('Oportunidad marcada como perdida.'));
            } else if (m.accion === 'hecha') {
                promesa = this._llamar('crm_actividad_hecha', {actividad_id: m.id, comentario: v.comentario || null}).then(listo('Actividad registrada.'));
            } else if (m.accion === 'programar') {
                promesa = this._llamar('crm_actividad', {lead_id: m.id, tipo_id: parseInt(v.tipo_id, 10), fecha: v.fecha || null, resumen: v.resumen || null,
                    nota: v.nota || null, user_id: v.user_id ? parseInt(v.user_id, 10) : null}).then(listo('Actividad programada.'));
            } else if (m.accion === 'reprogramar') {
                promesa = this._llamar('crm_reprogramar', {actividad_id: m.id, fecha: v.fecha || null}).then(listo('Actividad reprogramada.'));
            } else if (m.accion === 'regla') {
                var valor = m.clave === 'requisitos_evaluacion' ? this._ref('modal').find('input:checked').map(function () { return this.value; }).get() : (v.valor || '');
                promesa = this._llamar('crm_ajustes_regla', {clave: m.clave, valor: valor}).then(listo('Regla guardada.'));
            } else if (m.accion === 'motivo') {
                promesa = this._llamar('crm_ajustes_motivo', {nombre: v.nombre || '', motivo_id: m.id}).then(function () { self.cat = null; }).then(listo('Motivo guardado.'));
            } else {
                return;
            }
            btn.disabled = true;
            promesa.then(function () {
                btn.disabled = false;
            }).guardedCatch(function (err) {
                btn.disabled = false;
                $error.text(mensajeError(err, 'No se pudo completar la acción.'));
            });
        },

        _mostrarModal: function (html, clase) {
            this._ref('modal').addClass('is-open').html('<div class="adt_fcrm__modal-backdrop" data-modal-close></div>' +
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
    });

    core.action_registry.add('adt_flota_360_crm', Crm);
    return Crm;
});
