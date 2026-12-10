odoo.define('adt_flota_360.Transferencias', function (require) {
    'use strict';

    /**
     * Transferencia vehicular.
     *
     * Seguimiento de los clientes que ya terminaron de pagar (o están por terminar) hasta que la moto
     * queda a su nombre:
     *
     *   Candidatos → Por iniciar → Documentos → Levantamiento de garantía → Firma en notaría
     *   → Inscripción SUNARP → Entrega al cliente → Completado        (o Anulado)
     *
     * Arriba los indicadores y las etapas (cada una filtra la lista); la lista permite seleccionar varios
     * para iniciar la gestión, asignar responsable, mover de etapa, cambiar prioridad, anular o imprimir
     * (ficha por cliente u hoja de tareas por responsable). Cada cliente abre una ficha lateral con todo:
     * avance del trámite, documentos con archivo, datos de levantamiento / notaría / SUNARP / GPS / gastos
     * / entrega, crédito con su cronograma y papeletas, y la bitácora (notas, llamadas, WhatsApp, visitas).
     */
    var AbstractAction = require('web.AbstractAction');
    var core = require('web.core');

    var esc = _.escape;
    var MODELO = 'adt.flota360';

    var ICONO_ETAPA = {
        candidatos: 'fa-user-plus', gestion: 'fa-tasks', pendiente: 'fa-hourglass-start', documentos: 'fa-folder-open-o',
        levantamiento: 'fa-unlock-alt', notaria: 'fa-pencil-square-o', sunarp: 'fa-university', entrega: 'fa-handshake-o',
        completado: 'fa-check-circle', completadas: 'fa-check-circle', anuladas: 'fa-ban', anulado: 'fa-ban',
    };
    var ESTADO_DOC = {
        pendiente: {texto: 'Pendiente', tono: 'neutral', icono: 'fa-circle-o'},
        recibido: {texto: 'Recibido', tono: 'ok', icono: 'fa-check'},
        observado: {texto: 'Observado', tono: 'critico', icono: 'fa-exclamation'},
        no_aplica: {texto: 'No aplica', tono: 'info', icono: 'fa-minus'},
    };
    var PRIORIDAD = {'0': {texto: 'Normal', tono: 'neutral'}, '1': {texto: 'Alta', tono: 'atencion'}, '2': {texto: 'Urgente', tono: 'critico'}};
    var TIPO_EVENTO_ICONO = {
        etapa: 'fa-flag', asignacion: 'fa-user', documento: 'fa-file-text-o', datos: 'fa-pencil', nota: 'fa-sticky-note-o',
        llamada: 'fa-phone', whatsapp: 'fa-whatsapp', visita: 'fa-map-marker', sistema: 'fa-cog',
    };
    var FILTROS = {
        candidatos: [['', 'Todos'], ['pagado', 'Ya pagaron'], ['por_terminar', 'Por terminar']],
        gestion: [['', 'Todas'], ['vencidas', 'Vencidas'], ['sin_responsable', 'Sin responsable'], ['urgentes', 'Prioritarias'], ['observadas', 'Observadas']],
    };
    // Secciones del formulario del trámite: [título, icono, campos[[campo, etiqueta, tipo, opciones]]].
    var SECCIONES = [
        ['Levantamiento de garantía', 'fa-unlock-alt', [
            ['lev_entidad', 'Entidad / financiera', 'char'], ['carta_no_adeudo_fecha', 'Carta de no adeudo emitida', 'date'],
            ['lev_fecha_solicitud', 'Solicitado el', 'date'], ['lev_fecha_emision', 'Emitido el', 'date'],
            ['lev_numero', 'N.º constancia / asiento', 'char']]],
        ['Notaría', 'fa-pencil-square-o', [
            ['notaria', 'Notaría', 'char'], ['notaria_telefono', 'Teléfono', 'char'],
            ['notaria_direccion', 'Dirección', 'char', {ancho: 2}], ['notaria_kardex', 'Kardex / N.º de acta', 'char'],
            ['notaria_fecha_cita', 'Cita', 'date'], ['notaria_fecha_firma', 'Firma', 'date']]],
        ['SUNARP', 'fa-university', [
            ['sunarp_oficina', 'Oficina registral', 'char'], ['sunarp_titulo', 'N.º de título', 'char'],
            ['sunarp_fecha_presentacion', 'Presentado el', 'date'], ['sunarp_fecha_inscripcion', 'Inscrito el', 'date'],
            ['sunarp_partida', 'Partida registral', 'char'], ['tive_numero', 'N.º nueva tarjeta (TIVE)', 'char'],
            ['sunarp_observado', 'Título observado', 'bool'], ['sunarp_observacion', 'Observación de SUNARP', 'text', {ancho: 2}]]],
        ['GPS', 'fa-map-marker', [
            ['gps_retirado', 'GPS retirado', 'bool'], ['gps_fecha_retiro', 'Retirado el', 'date'],
            ['gps_nota', 'Nota', 'char', {ancho: 2}]]],
        ['Gastos notariales y registrales', 'fa-money', [
            ['gastos_a_cargo', 'A cargo de', 'sel', {opciones: [['cliente', 'Cliente'], ['empresa', 'Empresa']]}],
            ['costo_notaria', 'Notaría (S/)', 'float'], ['costo_sunarp', 'SUNARP (S/)', 'float'], ['costo_otros', 'Otros (S/)', 'float'],
            ['gastos_pagados', 'Gastos pagados', 'bool'], ['gastos_fecha_pago', 'Pagados el', 'date'],
            ['gastos_operacion', 'N.º de operación', 'char']]],
        ['Entrega al cliente', 'fa-handshake-o', [
            ['entrega_fecha', 'Entregado el', 'date'], ['entrega_recibido_por', 'Recibido por', 'char'],
            ['entrega_documento', 'Documento de quien recibe', 'char']]],
        ['Gestión', 'fa-sliders', [
            ['prioridad', 'Prioridad', 'sel', {opciones: [['0', 'Normal'], ['1', 'Alta'], ['2', 'Urgente']]}],
            ['fecha_limite', 'Fecha límite', 'date'], ['notas', 'Notas e instrucciones', 'text', {ancho: 2}]]],
    ];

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
        return 'S/ ' + (v || 0).toLocaleString('es-PE', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    }
    function iniciales(nombre) {
        var p = (nombre || '?').trim().split(/\s+/);
        return ((p[0] || '')[0] || '?').toUpperCase() + ((p[1] || '')[0] || '').toUpperCase();
    }
    function mensajeError(err, porDefecto) {
        var m = err && err.message;
        return (m && m.data && m.data.message) || (typeof m === 'string' ? m : '') || porDefecto;
    }
    function plural(n, uno, varios) {
        return n + ' ' + (n === 1 ? uno : varios);
    }
    function dato(etiqueta, valor, clase) {
        return '<div class="adt_ftr__kv' + (clase ? ' ' + clase : '') + '"><dt>' + esc(etiqueta) + '</dt><dd>' +
            (valor === '' || valor === null || valor === undefined || valor === false ? '<span class="adt_ftr__muted">—</span>' : valor) + '</dd></div>';
    }
    function leerArchivo(file) {
        return new Promise(function (resolve, reject) {
            var r = new FileReader();
            r.onload = function () { resolve(String(r.result).split(',')[1] || ''); };
            r.onerror = reject;
            r.readAsDataURL(file);
        });
    }

    // ------------------------------------------------------------ acción

    var Transferencias = AbstractAction.extend({
        template: 'adt_flota_360.Transferencias',
        hasControlPanel: false,

        events: {
            'click [data-vista]': '_onVista',
            'click [data-filtro]': '_onFiltro',
            'click [data-kpi]': '_onKpi',
            'input [data-ref="buscar"]': '_onBuscar',
            'change [data-ref="responsable"]': '_onResponsable',
            'click [data-action="recargar"]': '_onRecargar',
            'click [data-action="config"]': '_onConfig',
            'click [data-action="mas"]': '_onMas',
            'change [data-sel]': '_onSel',
            'change [data-action="sel-pagina"]': '_onSelPagina',
            'click [data-action="sel-todo"]': '_onSelTodo',
            'click [data-action="sel-limpiar"]': '_onSelLimpiar',
            'click [data-abrir]': '_onAbrir',
            'click [data-masivo]': '_onMasivo',
            'click [data-imprimir]': '_onImprimir',
            // ficha
            'click [data-action="cerrar-ficha"]': '_cerrarFicha',
            'click .adt_ftr__drawer-backdrop': '_cerrarFicha',
            'click [data-tab]': '_onTab',
            'click [data-action="avanzar"]': '_onAvanzar',
            'click [data-action="retroceder"]': '_onRetroceder',
            'click [data-action="mover"]': '_onMoverUno',
            'click [data-action="asignar"]': '_onAsignarUno',
            'click [data-action="iniciar-uno"]': '_onIniciarUno',
            'click [data-action="anular"]': '_onAnularUno',
            'click [data-action="reabrir"]': '_onReabrir',
            'click [data-action="credito"]': '_onCredito',
            'click [data-action="vehiculo"]': '_onVehiculo',
            'click [data-action="ficha-pdf"]': '_onFichaPdf',
            'click [data-action="guardar-tramite"]': '_onGuardarTramite',
            'input [data-campo]': '_onCampo',
            'change [data-campo]': '_onCampo',
            'click [data-doc-estado]': '_onDocEstado',
            'change [data-doc-archivo]': '_onDocArchivo',
            'click [data-doc-quitar-archivo]': '_onDocQuitarArchivo',
            'click [data-doc-quitar]': '_onDocQuitar',
            'change [data-doc-nota]': '_onDocNota',
            'submit [data-form="doc-agregar"]': '_onDocAgregar',
            'submit [data-form="evento"]': '_onEvento',
            'click [data-evento-tipo]': '_onEventoTipo',
            // modal
            'click [data-modal-close]': '_cerrarModal',
            'click [data-action="confirmar"]': '_onConfirmar',
            'click [data-action="cfg-agregar"]': '_onCfgAgregar',
            'click [data-action="cfg-quitar"]': '_onCfgQuitar',
        },

        init: function () {
            this._super.apply(this, arguments);
            this.vista = 'gestion';
            this.filtro = '';
            this.busqueda = '';
            this.responsable = '';
            this.data = null;
            this.items = [];
            this.sel = {};              // clave (id de gestión o de crédito) -> true
            this.ficha = null;          // {tipo, id, data, tab}
            this.cambios = {};          // campos del trámite modificados y sin guardar
            this.modal = null;
            this._onTeclaGlobal = this._onTecla.bind(this);
            this._buscarDiferido = _.debounce(this._cargar.bind(this, false), 300);
        },

        start: function () {
            document.addEventListener('keydown', this._onTeclaGlobal);
            return Promise.all([this._super.apply(this, arguments), this._cargar(false)]);
        },

        destroy: function () {
            document.removeEventListener('keydown', this._onTeclaGlobal);
            $('body').removeClass('adt_ftr--lock');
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
        _esCandidatos: function () {
            return this.vista === 'candidatos';
        },
        _clave: function (item) {
            return this._esCandidatos() ? item.cuenta_id : item.id;
        },
        _seleccionados: function () {
            return Object.keys(this.sel).map(function (k) { return parseInt(k, 10); });
        },
        _kwargsVista: function () {
            return {vista: this.vista, busqueda: this.busqueda, responsable: this.responsable || null, filtro: this.filtro || null};
        },

        _cargar: function (masItems) {
            var self = this;
            var kw = this._kwargsVista();
            kw.offset = masItems ? this.items.length : 0;
            if (!masItems) {
                this._ref('lista').addClass('is-loading');
            }
            return this._llamar('tr_tablero', kw).then(function (data) {
                self.data = data;
                self.items = masItems ? self.items.concat(data.items) : data.items;
                self._renderCabecera();
                self._renderLista();
                self._renderBulk();
            }).guardedCatch(function (err) {
                self._ref('lista').removeClass('is-loading').html(self._htmlVacio('fa-exclamation-triangle',
                    'No se pudo cargar', mensajeError(err, 'Intenta de nuevo.')));
            });
        },

        _recargarTodo: function () {
            var self = this;
            return this._cargar(false).then(function () {
                if (self.ficha) {
                    return self._abrirFicha(self.ficha.tipo, self.ficha.id, self.ficha.tab);
                }
            });
        },

        // ------------------------------------------------------------ cabecera

        _renderCabecera: function () {
            var d = this.data;
            var c = d.conteos;
            var self = this;
            this.$('[data-action="config"]').toggleClass('d-none', !d.puede_configurar);
            var kpi = function (clave, icono, valor, texto, tono, detalle) {
                return '<button type="button" class="adt_ftr__kpi is-' + tono + '" data-kpi="' + clave + '">' +
                    '<span class="adt_ftr__kpi-icon"><i class="fa ' + icono + '"></i></span>' +
                    '<span class="adt_ftr__kpi-body"><b>' + valor + '</b><span>' + esc(texto) + '</span>' +
                    (detalle ? '<em>' + esc(detalle) + '</em>' : '') + '</span></button>';
            };
            this._ref('kpis').html(
                kpi('candidatos', 'fa-user-plus', c.candidatos, 'Candidatos sin gestión', 'info',
                    c.pagados + ' ya pagaron · ' + c.por_terminar + ' por terminar') +
                kpi('gestion', 'fa-tasks', c.gestion, 'En gestión', 'primary', '') +
                kpi('vencidas', 'fa-clock-o', c.vencidas, 'Vencidas', c.vencidas ? 'critico' : 'neutral', 'pasaron su fecha límite') +
                kpi('sin_responsable', 'fa-user-times', c.sin_responsable, 'Sin responsable', c.sin_responsable ? 'atencion' : 'neutral', '') +
                kpi('mias', 'fa-user', c.mias, 'Asignadas a mí', 'neutral', '') +
                kpi('completadas', 'fa-check-circle', c.completadas_mes, 'Completadas este mes', 'ok', c.completadas + ' en total'));

            var tab = function (v, texto, n, extra) {
                return '<button type="button" role="tab" class="adt_ftr__stage' + (self.vista === v ? ' is-active' : '') +
                    (extra ? ' ' + extra : '') + '" data-vista="' + v + '"><i class="fa ' + (ICONO_ETAPA[v] || 'fa-circle') + '"></i>' +
                    '<span>' + esc(texto) + '</span><b>' + n + '</b></button>';
            };
            var etapas = d.etapas.filter(function (e) { return ['completado', 'anulado'].indexOf(e.codigo) < 0; });
            this._ref('etapas').html(
                tab('candidatos', 'Candidatos', c.candidatos, 'is-candidatos') +
                '<span class="adt_ftr__stage-sep"></span>' +
                tab('gestion', 'Todas en gestión', c.gestion) +
                etapas.map(function (e, i) {
                    return '<span class="adt_ftr__stage-arrow"><i class="fa fa-angle-right"></i></span>' +
                        tab(e.codigo, (i + 1) + '. ' + e.nombre, c.etapas[e.codigo] || 0);
                }).join('') +
                '<span class="adt_ftr__stage-arrow"><i class="fa fa-angle-right"></i></span>' +
                tab('completadas', 'Completadas', c.completadas, 'is-ok') +
                tab('anuladas', 'Anuladas', c.anuladas, 'is-muted'));

            var $r = this._ref('responsable');
            $r.toggleClass('d-none', this._esCandidatos());
            $r.html('<option value="">Todos los responsables</option><option value="yo">Asignadas a mí</option>' +
                '<option value="ninguno">Sin responsable</option>' +
                d.usuarios.map(function (u) { return '<option value="' + u.id + '">' + esc(u.nombre) + '</option>'; }).join(''));
            $r.val(this.responsable);

            var filtros = this._esCandidatos() ? FILTROS.candidatos
                : (['completadas', 'anuladas'].indexOf(this.vista) >= 0 ? [] : FILTROS.gestion);
            this._ref('filtros').html(filtros.map(function (f) {
                var n = '';
                if (f[0] === 'pagado') { n = c.pagados; }
                if (f[0] === 'por_terminar') { n = c.por_terminar; }
                if (f[0] === 'vencidas') { n = c.vencidas; }
                if (f[0] === 'sin_responsable') { n = c.sin_responsable; }
                return '<button type="button" class="adt_ftr__chip' + (self.filtro === f[0] ? ' is-active' : '') + '" data-filtro="' + f[0] + '">' +
                    esc(f[1]) + (n !== '' ? ' <b>' + n + '</b>' : '') + '</button>';
            }).join(''));

            this._ref('imprimir').html(this._esCandidatos() ? '' :
                '<button type="button" class="adt_ftr__btn is-ghost" data-imprimir="relacion-vista" title="Hoja de tareas de todo lo filtrado, agrupada por responsable">' +
                    '<i class="fa fa-list-alt"></i> Hoja de tareas</button>' +
                '<button type="button" class="adt_ftr__btn is-ghost" data-imprimir="ficha-vista" title="Una ficha por cliente de todo lo filtrado">' +
                    '<i class="fa fa-print"></i> Fichas</button>');
        },

        // ------------------------------------------------------------ lista

        _htmlVacio: function (icono, titulo, texto) {
            return '<div class="adt_ftr__empty"><span class="adt_ftr__empty-icon"><i class="fa ' + icono + '"></i></span>' +
                '<div class="adt_ftr__empty-title">' + esc(titulo) + '</div><div class="adt_ftr__muted">' + esc(texto) + '</div></div>';
        },

        _renderLista: function () {
            var $l = this._ref('lista').removeClass('is-loading');
            if (!this.items.length) {
                $l.html(this.busqueda
                    ? this._htmlVacio('fa-search', 'Sin resultados', 'Nada coincide con «' + this.busqueda + '».')
                    : this._esCandidatos()
                        ? this._htmlVacio('fa-check', 'Sin candidatos pendientes', 'Todos los clientes que terminaron de pagar ya tienen su gestión.')
                        : this._htmlVacio('fa-inbox', 'No hay gestiones aquí', 'Cambia de etapa o de filtro.'));
                return;
            }
            var self = this;
            var cand = this._esCandidatos();
            var todosPagina = this.items.every(function (i) { return self.sel[self._clave(i)]; });
            var cab = cand
                ? '<th>Cliente</th><th>Moto</th><th>Crédito</th><th>Situación</th><th>Alertas</th>'
                : '<th>Cliente</th><th>Moto</th><th>Etapa</th><th>Documentos</th><th>Responsable</th><th>Fecha límite</th><th>Alertas</th>';
            $l.html(
                '<div class="adt_ftr__list-meta">' + plural(this.data.total, cand ? 'crédito' : 'gestión', cand ? 'créditos' : 'gestiones') +
                    (cand ? ' · primero los que ya pagaron' : '') + '</div>' +
                '<div class="adt_ftr__table-wrap"><table class="adt_ftr__table"><thead><tr>' +
                    '<th class="is-check"><input type="checkbox" data-action="sel-pagina" title="Seleccionar la página"' + (todosPagina ? ' checked' : '') + '/></th>' +
                    cab + '<th></th></tr></thead><tbody>' +
                    this.items.map(function (i) { return cand ? self._htmlFilaCandidato(i) : self._htmlFila(i); }).join('') +
                '</tbody></table></div>' +
                (this.data.hay_mas ? '<button type="button" class="adt_ftr__btn is-ghost is-block" data-action="mas">Cargar más</button>' : ''));
        },

        _htmlCliente: function (i) {
            return '<div class="adt_ftr__who"><span class="adt_ftr__avatar">' + esc(iniciales(i.cliente)) + '</span><div>' +
                '<div class="adt_ftr__who-name">' + esc(i.cliente) + '</div>' +
                '<div class="adt_ftr__muted">' + esc([i.documento, i.telefono].filter(Boolean).join(' · ') || '—') + '</div></div></div>';
        },
        _htmlMoto: function (i) {
            return '<div><span class="adt_ftr__plate' + (i.placa ? '' : ' is-empty') + '">' + esc(i.placa || 'SIN PLACA') + '</span></div>' +
                '<div class="adt_ftr__muted">' + esc(i.moto || '') + '</div>';
        },
        _htmlAlertas: function (alertas, max) {
            if (!alertas || !alertas.length) {
                return '<span class="adt_ftr__muted">—</span>';
            }
            var vis = alertas.slice(0, max || 3);
            return '<div class="adt_ftr__alerts">' + vis.map(function (a) {
                return '<span class="adt_ftr__tag is-' + a.nivel + '">' + esc(a.texto) + '</span>';
            }).join('') + (alertas.length > vis.length ? '<span class="adt_ftr__tag">+' + (alertas.length - vis.length) + '</span>' : '') + '</div>';
        },
        _htmlCheck: function (clave) {
            return '<td class="is-check"><input type="checkbox" data-sel="' + clave + '"' + (this.sel[clave] ? ' checked' : '') + '/></td>';
        },

        _htmlFilaCandidato: function (i) {
            var pct = i.total_cuotas ? Math.round(100 * i.pagadas / i.total_cuotas) : 0;
            return '<tr class="' + (this.sel[i.cuenta_id] ? 'is-selected' : '') + '">' + this._htmlCheck(i.cuenta_id) +
                '<td data-abrir="candidato:' + i.cuenta_id + '">' + this._htmlCliente(i) + '</td>' +
                '<td data-abrir="candidato:' + i.cuenta_id + '">' + this._htmlMoto(i) + '</td>' +
                '<td data-abrir="candidato:' + i.cuenta_id + '"><div>' + esc(i.referencia) + '</div><div class="adt_ftr__muted">' + esc(i.financiera || '') + '</div></td>' +
                '<td data-abrir="candidato:' + i.cuenta_id + '">' +
                    (i.grupo === 'pagado'
                        ? '<span class="adt_ftr__badge is-ok"><i class="fa fa-check"></i> Pagó todo</span><div class="adt_ftr__muted">Última cuota ' + fecha(i.fin) + '</div>'
                        : '<span class="adt_ftr__badge is-atencion"><i class="fa fa-hourglass-half"></i> Por terminar</span>' +
                          '<div class="adt_ftr__muted">' + plural(i.restantes, 'cuota', 'cuotas') + ' · termina ' + fecha(i.fin) + '</div>') +
                    '<div class="adt_ftr__mini-bar"><span style="width:' + pct + '%"></span></div></td>' +
                '<td data-abrir="candidato:' + i.cuenta_id + '">' + this._htmlAlertas(i.alertas) + '</td>' +
                '<td class="is-actions"><button type="button" class="adt_ftr__btn is-primary is-sm" data-action="iniciar-uno" data-cuenta="' + i.cuenta_id + '">' +
                    '<i class="fa fa-play"></i> Iniciar</button></td></tr>';
        },

        _htmlFila: function (i) {
            var pct = i.docs_total ? Math.round(100 * i.docs_listos / i.docs_total) : 100;
            var pr = PRIORIDAD[i.prioridad] || PRIORIDAD['0'];
            var abrir = ' data-abrir="gestion:' + i.id + '"';
            var limite = i.fecha_limite
                ? '<div class="' + (i.vencida ? 'adt_ftr__crit' : '') + '">' + fecha(i.fecha_limite) + '</div><div class="adt_ftr__muted">' +
                    (i.estado === 'completado' ? 'Completado ' + fecha(i.fecha_completado)
                        : i.estado === 'anulado' ? '' : (i.dias_limite < 0 ? 'hace ' + (-i.dias_limite) + ' d' : (i.dias_limite === 0 ? 'hoy' : 'en ' + i.dias_limite + ' d'))) + '</div>'
                : '<span class="adt_ftr__muted">—</span>';
            return '<tr class="' + (this.sel[i.id] ? 'is-selected' : '') + (i.vencida ? ' is-vencida' : '') + '">' + this._htmlCheck(i.id) +
                '<td' + abrir + '>' + this._htmlCliente(i) + '<div class="adt_ftr__code">' + esc(i.codigo) +
                    (i.prioridad !== '0' ? ' <span class="adt_ftr__tag is-' + pr.tono + '"><i class="fa fa-flag"></i> ' + pr.texto + '</span>' : '') + '</div></td>' +
                '<td' + abrir + '>' + this._htmlMoto(i) + '</td>' +
                '<td' + abrir + '>' + this._htmlEtapaBadge(i.estado, i.estado_texto) + this._htmlMiniPasos(i.paso, i.estado) +
                    '<div class="adt_ftr__muted">' + (i.estado === 'completado' || i.estado === 'anulado' ? '' : i.dias_etapa + ' d en la etapa') +
                    (i.terminado ? '' : ' · <span class="adt_ftr__warn">crédito por terminar</span>') + '</div></td>' +
                '<td' + abrir + '><div class="adt_ftr__docs-cell"><b>' + i.docs_listos + '/' + i.docs_total + '</b>' +
                    '<div class="adt_ftr__mini-bar' + (pct >= 100 ? ' is-full' : '') + '"><span style="width:' + pct + '%"></span></div></div></td>' +
                '<td' + abrir + '>' + (i.responsable ? '<span class="adt_ftr__person"><span class="adt_ftr__avatar is-xs">' + esc(iniciales(i.responsable)) + '</span>' + esc(i.responsable) + '</span>'
                    : '<span class="adt_ftr__warn"><i class="fa fa-user-times"></i> Sin asignar</span>') + '</td>' +
                '<td' + abrir + '>' + limite + '</td>' +
                '<td' + abrir + '>' + this._htmlAlertas(i.alertas, 2) + '</td>' +
                '<td class="is-actions"><button type="button" class="adt_ftr__icon-btn" data-abrir="gestion:' + i.id + '" title="Abrir ficha"><i class="fa fa-chevron-right"></i></button></td></tr>';
        },

        _htmlEtapaBadge: function (estado, texto) {
            var tono = estado === 'completado' ? 'ok' : (estado === 'anulado' ? 'neutral' : (estado === 'pendiente' ? 'atencion' : 'info'));
            return '<span class="adt_ftr__badge is-' + tono + '"><i class="fa ' + (ICONO_ETAPA[estado] || 'fa-circle') + '"></i> ' + esc(texto) + '</span>';
        },

        _htmlMiniPasos: function (paso, estado) {
            var orden = this.data ? this.data.orden : [];
            if (estado === 'anulado') {
                return '';
            }
            return '<div class="adt_ftr__mini-steps">' + orden.map(function (e, j) {
                return '<span class="' + (j < paso || estado === 'completado' ? 'is-done' : (j === paso ? 'is-current' : '')) + '"></span>';
            }).join('') + '</div>';
        },

        // ------------------------------------------------------------ selección y acciones masivas

        _renderBulk: function () {
            var ids = this._seleccionados();
            var $b = this._ref('bulk');
            if (!ids.length) {
                $b.removeClass('is-open').empty();
                return;
            }
            var total = this.data ? this.data.total : 0;
            var cand = this._esCandidatos();
            var acciones = cand
                ? '<button type="button" class="adt_ftr__btn is-primary" data-masivo="iniciar"><i class="fa fa-play"></i> Iniciar gestión</button>'
                : '<button type="button" class="adt_ftr__btn" data-masivo="asignar"><i class="fa fa-user-plus"></i> Asignar</button>' +
                  '<button type="button" class="adt_ftr__btn" data-masivo="mover"><i class="fa fa-arrow-right"></i> Mover de etapa</button>' +
                  '<button type="button" class="adt_ftr__btn" data-masivo="prioridad"><i class="fa fa-flag"></i> Prioridad</button>' +
                  '<button type="button" class="adt_ftr__btn" data-imprimir="ficha"><i class="fa fa-print"></i> Fichas</button>' +
                  '<button type="button" class="adt_ftr__btn" data-imprimir="relacion"><i class="fa fa-list-alt"></i> Hoja de tareas</button>' +
                  '<button type="button" class="adt_ftr__btn is-danger-ghost" data-masivo="anular"><i class="fa fa-ban"></i> Anular</button>';
            $b.addClass('is-open').html(
                '<div class="adt_ftr__bulk-info"><b>' + plural(ids.length, 'seleccionado', 'seleccionados') + '</b>' +
                    (ids.length < total ? ' · <button type="button" class="adt_ftr__link" data-action="sel-todo">Seleccionar los ' + total + '</button>' : '') +
                    ' · <button type="button" class="adt_ftr__link" data-action="sel-limpiar">Quitar selección</button></div>' +
                '<div class="adt_ftr__bulk-actions">' + acciones + '</div>');
        },

        _onSel: function (ev) {
            var k = ev.currentTarget.getAttribute('data-sel');
            if (ev.currentTarget.checked) {
                this.sel[k] = true;
            } else {
                delete this.sel[k];
            }
            $(ev.currentTarget).closest('tr').toggleClass('is-selected', ev.currentTarget.checked);
            this._renderBulk();
        },
        _onSelPagina: function (ev) {
            var self = this;
            var marcar = ev.currentTarget.checked;
            this.items.forEach(function (i) {
                if (marcar) {
                    self.sel[self._clave(i)] = true;
                } else {
                    delete self.sel[self._clave(i)];
                }
            });
            this._renderLista();
            this._renderBulk();
        },
        _onSelTodo: function () {
            var self = this;
            this._llamar('tr_ids_vista', this._kwargsVista()).then(function (ids) {
                ids.forEach(function (id) { self.sel[id] = true; });
                self._renderLista();
                self._renderBulk();
            });
        },
        _onSelLimpiar: function () {
            this.sel = {};
            this._renderLista();
            this._renderBulk();
        },

        _onMasivo: function (ev) {
            var accion = ev.currentTarget.getAttribute('data-masivo');
            var ids = this._seleccionados();
            if (!ids.length) {
                return;
            }
            this._abrirModalAccion(accion, ids);
        },

        _opcionesUsuarios: function (actual, conVacio) {
            return (conVacio ? '<option value="">— Sin responsable —</option>' : '') +
                (this.data ? this.data.usuarios : []).map(function (u) {
                    return '<option value="' + u.id + '"' + (u.id === actual ? ' selected' : '') + '>' + esc(u.nombre) + '</option>';
                }).join('');
        },

        _opcionesEtapas: function (actual) {
            return (this.data ? this.data.etapas : []).filter(function (e) { return e.codigo !== 'anulado'; }).map(function (e, j) {
                return '<option value="' + e.codigo + '"' + (e.codigo === actual ? ' selected' : '') + '>' + (j + 1) + '. ' + esc(e.nombre) + '</option>';
            }).join('');
        },

        /** Modal de acciones (una o varias gestiones): iniciar, asignar, mover, prioridad, anular. */
        _abrirModalAccion: function (accion, ids, extra) {
            extra = extra || {};
            var n = ids.length;
            var quien = extra.nombre ? '<b>' + esc(extra.nombre) + '</b>' : plural(n, 'cliente', 'clientes');
            var dias = 30;
            var limite = moment().add(dias, 'days').format('YYYY-MM-DD');
            var cuerpo = '';
            var titulo = '';
            var icono = 'fa-check';
            var boton = 'Aplicar';
            if (accion === 'iniciar') {
                titulo = 'Iniciar gestión de transferencia';
                icono = 'fa-play';
                boton = 'Iniciar gestión';
                cuerpo = '<p class="adt_ftr__modal-text">Se crea la gestión de ' + quien + ' con su checklist de documentos.</p>' +
                    '<div class="adt_ftr__form-grid">' +
                    '<label class="is-wide">Responsable<select name="user_id">' + this._opcionesUsuarios(this.data.uid, true) + '</select></label>' +
                    '<label>Fecha límite<input type="date" name="fecha_limite" value="' + limite + '"/></label>' +
                    '<label>Prioridad<select name="prioridad"><option value="0">Normal</option><option value="1">Alta</option><option value="2">Urgente</option></select></label>' +
                    '<label class="is-wide">Instrucciones (opcional)<textarea name="nota" rows="2" placeholder="Ej.: llamar al cliente para coordinar la cita en notaría"></textarea></label></div>';
            } else if (accion === 'asignar') {
                titulo = 'Asignar responsable';
                icono = 'fa-user-plus';
                boton = 'Asignar';
                cuerpo = '<p class="adt_ftr__modal-text">' + quien + '. El responsable recibe una actividad «Por hacer» en Odoo.</p>' +
                    '<div class="adt_ftr__form-grid">' +
                    '<label class="is-wide">Responsable<select name="user_id">' + this._opcionesUsuarios(extra.actual || this.data.uid, true) + '</select></label>' +
                    '<label class="is-wide">Nueva fecha límite (opcional)<input type="date" name="fecha_limite" value="' + (extra.limite || '') + '"/></label></div>';
            } else if (accion === 'mover') {
                titulo = 'Mover de etapa';
                icono = 'fa-arrow-right';
                boton = 'Mover';
                cuerpo = '<p class="adt_ftr__modal-text">' + quien + '. Al avanzar se valida el pago del crédito y los documentos obligatorios de la etapa; ' +
                    'las fechas de cada hito se completan solas.</p>' +
                    '<div class="adt_ftr__form-grid">' +
                    '<label class="is-wide">Etapa<select name="estado">' + this._opcionesEtapas(extra.estado) + '</select></label>' +
                    '<label class="is-wide">Comentario (opcional)<textarea name="nota" rows="2"></textarea></label></div>';
            } else if (accion === 'prioridad') {
                titulo = 'Cambiar prioridad';
                icono = 'fa-flag';
                cuerpo = '<p class="adt_ftr__modal-text">' + quien + '.</p><div class="adt_ftr__form-grid">' +
                    '<label class="is-wide">Prioridad<select name="prioridad"><option value="0">Normal</option><option value="1">Alta</option><option value="2">Urgente</option></select></label></div>';
            } else if (accion === 'anular') {
                titulo = 'Anular gestión';
                icono = 'fa-ban';
                boton = 'Anular';
                cuerpo = '<p class="adt_ftr__modal-text">' + quien + '. Podrás reabrirla después.</p><div class="adt_ftr__form-grid">' +
                    '<label class="is-wide">Motivo<textarea name="motivo" rows="3" required="required" placeholder="Ej.: el cliente ya hizo la transferencia por su cuenta"></textarea></label></div>';
            }
            this.modal = {accion: accion, ids: ids, extra: extra};
            this._mostrarModal(
                '<div class="adt_ftr__modal-icon is-' + (accion === 'anular' ? 'critico' : 'primary') + '"><i class="fa ' + icono + '"></i></div>' +
                '<h3 class="adt_ftr__modal-title">' + esc(titulo) + '</h3>' + cuerpo +
                '<div class="adt_ftr__modal-error" data-ref="modal-error"></div>' +
                '<footer class="adt_ftr__modal-foot"><button type="button" class="adt_ftr__btn is-ghost" data-modal-close>Cancelar</button>' +
                '<button type="button" class="adt_ftr__btn ' + (accion === 'anular' ? 'is-danger' : 'is-primary') + '" data-action="confirmar">' + esc(boton) + '</button></footer>');
        },

        _valoresModal: function () {
            var v = {};
            this._ref('modal').find('[name]').each(function () {
                v[this.name] = this.type === 'checkbox' ? this.checked : this.value;
            });
            return v;
        },

        _onConfirmar: function (ev) {
            var self = this;
            var m = this.modal;
            if (!m) {
                return;
            }
            if (m.accion === 'config') {
                return this._guardarConfig(ev);
            }
            var v = this._valoresModal();
            var btn = ev.currentTarget;
            var textoBtn = btn.innerHTML;
            var promesa;
            if (m.accion === 'iniciar') {
                promesa = this._llamar('tr_iniciar', {cuenta_ids: m.ids, user_id: v.user_id ? parseInt(v.user_id, 10) : null,
                    fecha_limite: v.fecha_limite || null, prioridad: v.prioridad, nota: v.nota || null});
            } else if (m.accion === 'asignar') {
                promesa = this._llamar('tr_asignar', {ids: m.ids, user_id: v.user_id ? parseInt(v.user_id, 10) : null, fecha_limite: v.fecha_limite || null});
            } else if (m.accion === 'mover') {
                promesa = this._llamar('tr_mover', {ids: m.ids, estado: v.estado, nota: v.nota || null});
            } else if (m.accion === 'prioridad') {
                promesa = this._llamar('tr_prioridad', {ids: m.ids, prioridad: v.prioridad});
            } else if (m.accion === 'anular') {
                if (!(v.motivo || '').trim()) {
                    this._ref('modal').find('[data-ref="modal-error"]').text('Indica el motivo.');
                    return;
                }
                promesa = this._llamar('tr_anular', {ids: m.ids, motivo: v.motivo});
            } else {
                return;
            }
            btn.disabled = true;
            btn.innerHTML = '<i class="fa fa-circle-o-notch fa-spin"></i> Procesando…';
            promesa.then(function (res) {
                var errores = (res && res.errores) || [];
                if (errores.length) {
                    self._mostrarErrores(res, m.accion);
                } else {
                    self._cerrarModal();
                    var msg = {
                        iniciar: res && res.creadas ? plural(res.creadas.length, 'gestión iniciada', 'gestiones iniciadas') : 'Gestión iniciada',
                        asignar: 'Responsable asignado', mover: 'Etapa actualizada', prioridad: 'Prioridad actualizada', anular: 'Gestión anulada',
                    }[m.accion];
                    self._avisar(msg, 'success');
                }
                if (m.accion === 'iniciar' && res && res.creadas && res.creadas.length === 1 && m.extra.desdeFicha) {
                    self.ficha = {tipo: 'gestion', id: res.creadas[0], tab: 'resumen'};
                }
                if (!m.extra.desdeFicha) {
                    self.sel = {};
                }
                return self._recargarTodo();
            }).guardedCatch(function (err) {
                btn.disabled = false;
                btn.innerHTML = textoBtn;
                self._ref('modal').find('[data-ref="modal-error"]').text(mensajeError(err, 'No se pudo completar la acción.'));
            });
        },

        _mostrarErrores: function (res, accion) {
            var ok = (res.ok || []).length;
            this.modal = null;
            this._mostrarModal(
                '<div class="adt_ftr__modal-icon is-atencion"><i class="fa fa-exclamation-triangle"></i></div>' +
                '<h3 class="adt_ftr__modal-title">' + (ok ? plural(ok, 'aplicado', 'aplicados') + ', ' : '') +
                    plural(res.errores.length, 'no se pudo', 'no se pudieron') + '</h3>' +
                '<ul class="adt_ftr__errores">' + res.errores.map(function (e) {
                    return '<li><b>' + esc(e.cliente) + '</b><span>' + esc(e.mensaje).replace(/\n/g, '<br/>') + '</span></li>';
                }).join('') + '</ul>' +
                '<footer class="adt_ftr__modal-foot"><button type="button" class="adt_ftr__btn is-primary" data-modal-close>Entendido</button></footer>');
        },

        // ------------------------------------------------------------ impresión

        _onImprimir: function (ev) {
            var tipo = ev.currentTarget.getAttribute('data-imprimir');
            var self = this;
            var formato = tipo.indexOf('relacion') === 0 ? 'relacion' : 'ficha';
            var idsPromesa = tipo.indexOf('-vista') > 0
                ? this._llamar('tr_ids_vista', this._kwargsVista())
                : Promise.resolve(this._seleccionados());
            idsPromesa.then(function (ids) {
                if (!ids.length) {
                    self._avisar('No hay gestiones para imprimir.', 'warning');
                    return;
                }
                if (ids.length > 300 && formato === 'ficha') {
                    self._avisar('Son ' + ids.length + ' fichas: filtra por responsable o etapa (máximo 300 por impresión).', 'warning');
                    return;
                }
                return self._imprimir(ids, formato);
            });
        },

        _imprimir: function (ids, formato) {
            var self = this;
            return this._llamar('tr_imprimir', {ids: ids, formato: formato}).then(function (accion) {
                return self.do_action(accion);
            }).guardedCatch(function (err) {
                self._avisar(mensajeError(err, 'No se pudo generar el PDF.'), 'danger');
            });
        },

        // ------------------------------------------------------------ ficha lateral

        _abrirFicha: function (tipo, id, tab) {
            var self = this;
            this.ficha = {tipo: tipo, id: id, data: this.ficha && this.ficha.id === id ? this.ficha.data : null, tab: tab || 'resumen'};
            this.cambios = {};
            $('body').addClass('adt_ftr--lock');
            this._renderFicha();
            var metodo = tipo === 'candidato' ? 'tr_detalle_cuenta' : 'tr_detalle';
            var kw = tipo === 'candidato' ? {cuenta_id: id} : {transferencia_id: id};
            return this._llamar(metodo, kw).then(function (d) {
                if (!self.ficha || self.ficha.id !== id) {
                    return;
                }
                // Si el candidato ya tenía gestión, la ficha pasa a ser de la gestión.
                if (tipo === 'candidato' && d.tipo !== 'candidato') {
                    self.ficha.tipo = 'gestion';
                    self.ficha.id = d.id;
                }
                self.ficha.data = d;
                self._renderFicha();
            }).guardedCatch(function (err) {
                self._ref('drawer').find('.adt_ftr__drawer-body').html(self._htmlVacio('fa-exclamation-triangle', 'No se pudo abrir', mensajeError(err, '')));
            });
        },

        _cerrarFicha: function () {
            if (Object.keys(this.cambios).length && !window.confirm('Hay cambios sin guardar en el trámite. ¿Cerrar igual?')) {
                return;
            }
            this.ficha = null;
            this.cambios = {};
            $('body').removeClass('adt_ftr--lock');
            this._ref('drawer').removeClass('is-open').empty();
        },

        _setFicha: function (d) {
            this.ficha.data = d;
            this._renderFicha();
        },

        _renderFicha: function () {
            var f = this.ficha;
            var $w = this._ref('drawer').addClass('is-open');
            if (!f.data) {
                $w.html('<div class="adt_ftr__drawer-backdrop"></div><aside class="adt_ftr__drawer"><div class="adt_ftr__drawer-body">' +
                    '<div class="adt_ftr__skeleton"><span class="is-title"></span><span></span><span></span><span></span></div></div></aside>');
                return;
            }
            var d = f.data;
            var cand = f.tipo === 'candidato';
            var tabs = cand
                ? [['resumen', 'Resumen', 'fa-id-card-o'], ['credito', 'Crédito y pagos', 'fa-credit-card']]
                : [['resumen', 'Resumen', 'fa-id-card-o'], ['documentos', 'Documentos', 'fa-folder-open-o'],
                    ['tramite', 'Trámite', 'fa-gavel'], ['credito', 'Crédito y pagos', 'fa-credit-card'], ['bitacora', 'Bitácora', 'fa-history']];
            if (!_.find(tabs, function (t) { return t[0] === f.tab; })) {
                f.tab = 'resumen';
            }
            var docsCuenta = cand ? '' : ' <b>' + d.docs_listos + '/' + d.docs_total + '</b>';
            var cuerpo = {
                resumen: this._htmlResumen.bind(this), documentos: this._htmlDocumentos.bind(this), tramite: this._htmlTramite.bind(this),
                credito: this._htmlCredito.bind(this), bitacora: this._htmlBitacora.bind(this),
            }[f.tab](d);
            var scroll = $w.find('.adt_ftr__drawer-body').scrollTop() || 0;
            $w.html(
                '<div class="adt_ftr__drawer-backdrop"></div>' +
                '<aside class="adt_ftr__drawer" role="dialog" aria-modal="true">' +
                    '<header class="adt_ftr__drawer-head">' +
                        '<span class="adt_ftr__avatar is-lg">' + esc(iniciales(d.cliente)) + '</span>' +
                        '<div class="adt_ftr__drawer-id">' +
                            '<div class="adt_ftr__kicker">' + (cand ? 'Candidato · crédito ' + esc(d.referencia) : esc(d.codigo) + ' · crédito ' + esc(d.referencia)) + '</div>' +
                            '<h2>' + esc(d.cliente) + '</h2>' +
                            '<div class="adt_ftr__chips-row">' +
                                (cand ? (d.terminado ? '<span class="adt_ftr__badge is-ok"><i class="fa fa-check"></i> Pagó todo</span>'
                                    : '<span class="adt_ftr__badge is-atencion"><i class="fa fa-hourglass-half"></i> Por terminar</span>')
                                    : this._htmlEtapaBadge(d.estado, d.estado_texto)) +
                                (!cand && d.prioridad !== '0' ? '<span class="adt_ftr__tag is-' + PRIORIDAD[d.prioridad].tono + '"><i class="fa fa-flag"></i> ' + PRIORIDAD[d.prioridad].texto + '</span>' : '') +
                                (d.vehiculo && d.vehiculo.placa ? '<span class="adt_ftr__plate">' + esc(d.vehiculo.placa) + '</span>' : '<span class="adt_ftr__plate is-empty">SIN PLACA</span>') +
                                (d.cliente_datos.telefono ? '<a class="adt_ftr__chip" href="tel:' + esc(d.cliente_datos.telefono) + '"><i class="fa fa-phone"></i>' + esc(d.cliente_datos.telefono) + '</a>' : '') +
                                (d.cliente_datos.telefono ? '<a class="adt_ftr__chip is-wa" target="_blank" rel="noopener" href="https://wa.me/51' +
                                    esc(String(d.cliente_datos.telefono).replace(/\D/g, '').replace(/^51(?=\d{9}$)/, '')) + '"><i class="fa fa-whatsapp"></i>WhatsApp</a>' : '') +
                            '</div>' +
                        '</div>' +
                        '<div class="adt_ftr__drawer-actions">' + this._htmlAccionesFicha(d, cand) +
                            '<button type="button" class="adt_ftr__icon-btn" data-action="cerrar-ficha" title="Cerrar (Esc)"><i class="fa fa-times"></i></button>' +
                        '</div>' +
                    '</header>' +
                    this._htmlPasos(d) +
                    '<nav class="adt_ftr__tabs">' + tabs.map(function (t) {
                        return '<button type="button" class="adt_ftr__tab' + (t[0] === f.tab ? ' is-active' : '') + '" data-tab="' + t[0] + '">' +
                            '<i class="fa ' + t[2] + '"></i> ' + t[1] + (t[0] === 'documentos' ? docsCuenta : '') +
                            (t[0] === 'bitacora' && d.eventos ? ' <b>' + d.eventos.length + '</b>' : '') + '</button>';
                    }).join('') + '</nav>' +
                    '<div class="adt_ftr__drawer-body">' + cuerpo + '</div>' +
                    (f.tab === 'tramite' && this.data.puede_editar && d.estado !== 'anulado'
                        ? '<footer class="adt_ftr__drawer-foot"><span class="adt_ftr__muted" data-ref="cambios-txt">' +
                            (Object.keys(this.cambios).length ? 'Hay cambios sin guardar' : 'Sin cambios') + '</span>' +
                            '<button type="button" class="adt_ftr__btn is-primary" data-action="guardar-tramite"' +
                            (Object.keys(this.cambios).length ? '' : ' disabled') + '><i class="fa fa-save"></i> Guardar</button></footer>' : '') +
                '</aside>');
            if (f.tab === 'tramite') {
                $w.find('.adt_ftr__drawer-body').scrollTop(scroll);
            }
        },

        _htmlAccionesFicha: function (d, cand) {
            var edit = this.data && this.data.puede_editar;
            if (cand) {
                return (edit ? '<button type="button" class="adt_ftr__btn is-primary" data-action="iniciar-uno" data-cuenta="' + d.cuenta_id + '"><i class="fa fa-play"></i> Iniciar gestión</button>' : '') +
                    '<button type="button" class="adt_ftr__icon-btn" data-action="credito" title="Abrir el crédito"><i class="fa fa-external-link"></i></button>';
            }
            var html = '<button type="button" class="adt_ftr__icon-btn" data-action="ficha-pdf" title="Imprimir ficha"><i class="fa fa-print"></i></button>' +
                '<button type="button" class="adt_ftr__icon-btn" data-action="credito" title="Abrir el crédito"><i class="fa fa-credit-card"></i></button>' +
                (d.vehiculo && d.vehiculo.id ? '<button type="button" class="adt_ftr__icon-btn" data-action="vehiculo" title="Abrir el vehículo"><i class="fa fa-motorcycle"></i></button>' : '');
            if (!edit) {
                return html;
            }
            if (d.estado === 'anulado') {
                return html + '<button type="button" class="adt_ftr__btn" data-action="reabrir"><i class="fa fa-undo"></i> Reabrir</button>';
            }
            return html +
                '<button type="button" class="adt_ftr__btn is-ghost" data-action="asignar"><i class="fa fa-user-plus"></i> ' + (d.responsable ? 'Reasignar' : 'Asignar') + '</button>' +
                '<button type="button" class="adt_ftr__btn is-ghost" data-action="mover"><i class="fa fa-random"></i> Etapa</button>' +
                '<button type="button" class="adt_ftr__icon-btn is-danger" data-action="anular" title="Anular gestión"><i class="fa fa-ban"></i></button>';
        },

        _htmlPasos: function (d) {
            var anulado = d.estado === 'anulado';
            return '<ol class="adt_ftr__steps' + (anulado ? ' is-anulado' : '') + '">' + d.pasos.map(function (p, i) {
                return '<li class="is-' + p.estado + '"><span class="adt_ftr__step-dot">' +
                    (p.estado === 'hecho' ? '<i class="fa fa-check"></i>' : '<i class="fa ' + (ICONO_ETAPA[p.codigo] || 'fa-circle') + '"></i>') + '</span>' +
                    '<span class="adt_ftr__step-txt"><b>' + (i + 1) + '. ' + esc(p.nombre) + '</b><em>' + (p.fecha ? fecha(p.fecha) : '') + '</em></span></li>';
            }).join('') + '</ol>' +
            (anulado ? '<div class="adt_ftr__note is-critico adt_ftr__note--band"><i class="fa fa-ban"></i> Anulada: ' + esc(d.motivo_anulacion) + '</div>' : '');
        },

        // ---------------- pestaña Resumen

        _htmlResumen: function (d) {
            var cli = d.cliente_datos;
            var v = d.vehiculo || {};
            var cr = d.credito;
            var cand = this.ficha.tipo === 'candidato';
            var html = '';
            if (!cand) {
                html += this._htmlSiguiente(d);
                if (d.alertas && d.alertas.length) {
                    html += '<section class="adt_ftr__panel"><h3 class="adt_ftr__panel-title"><i class="fa fa-bell-o"></i> Alertas</h3>' +
                        this._htmlAlertas(d.alertas, 20) + '</section>';
                }
                html += '<section class="adt_ftr__panel"><h3 class="adt_ftr__panel-title"><i class="fa fa-user-circle-o"></i> Gestión</h3><dl class="adt_ftr__grid">' +
                    dato('Responsable', d.responsable ? esc(d.responsable) + (d.fecha_asignacion ? ' <span class="adt_ftr__muted">desde ' + fecha(d.fecha_asignacion) + '</span>' : '')
                        : '<span class="adt_ftr__warn">Sin asignar</span>') +
                    dato('Fecha límite', d.fecha_limite ? '<span class="' + (d.vencida ? 'adt_ftr__crit' : '') + '">' + fecha(d.fecha_limite) + '</span>' +
                        (d.vencida ? ' <span class="adt_ftr__tag is-critico">Vencida</span>' : '') : '') +
                    dato('Inicio', fecha(d.inicio)) +
                    dato('En la etapa desde', d.fecha_etapa ? esc(fechaHora(d.fecha_etapa)) + ' <span class="adt_ftr__muted">(' + esc(hace(d.fecha_etapa)) + ')</span>' : '') +
                    dato('Gastos', dinero(d.costo_total) + ' · a cargo del ' + esc(d.datos.gastos_a_cargo) + ' · ' +
                        (d.datos.gastos_pagados ? '<span class="adt_ftr__ok">pagados</span>' : '<span class="adt_ftr__warn">por pagar</span>')) +
                    dato('GPS', d.datos.gps_retirado ? '<span class="adt_ftr__ok">Retirado ' + fecha(d.datos.gps_fecha_retiro) + '</span>' : '<span class="adt_ftr__warn">Por retirar</span>') +
                    '</dl>' + (d.datos.notas ? '<div class="adt_ftr__notes">' + esc(d.datos.notas) + '</div>' : '') + '</section>';
            } else {
                html += '<section class="adt_ftr__panel adt_ftr__next' + (d.terminado ? ' is-ready' : '') + '">' +
                    '<div class="adt_ftr__next-head"><div><div class="adt_ftr__label">Aún sin gestión</div>' +
                    '<b>' + (d.terminado ? 'Terminó de pagar: ya se puede iniciar la transferencia'
                        : 'Termina de pagar el ' + fecha(cr.fin) + ': se puede ir reuniendo documentos') + '</b></div></div></section>';
            }
            html += '<div class="adt_ftr__cols">' +
                '<section class="adt_ftr__panel"><h3 class="adt_ftr__panel-title"><i class="fa fa-user"></i> Cliente</h3><dl class="adt_ftr__grid is-1">' +
                    dato('Nombre', '<b>' + esc(cli.nombre) + '</b>') +
                    dato('Documento', esc([cli.tipo_documento, cli.documento].filter(Boolean).join(' ')) +
                        (cli.verificado ? ' <span class="adt_ftr__tag is-ok"><i class="fa fa-check"></i> verificado</span>' : '')) +
                    dato('Celular', esc(_.uniq([cli.telefono, cli.telefono2].filter(Boolean)).join(' / '))) +
                    dato('Correo', esc(cli.email)) +
                    dato('Dirección', esc(cli.direccion)) +
                    dato('Ocupación', esc(cli.ocupacion)) +
                '</dl></section>' +
                '<section class="adt_ftr__panel"><h3 class="adt_ftr__panel-title"><i class="fa fa-motorcycle"></i> Vehículo</h3><dl class="adt_ftr__grid is-1">' +
                    dato('Marca / modelo', esc([v.marca, v.modelo].filter(Boolean).join(' '))) +
                    dato('Placa', v.placa ? '<span class="adt_ftr__plate">' + esc(v.placa) + '</span>' : '<span class="adt_ftr__warn">Sin placa</span>') +
                    dato('Chasis (VIN)', esc(v.chasis)) +
                    dato('Motor', esc(v.motor)) +
                    dato('Año / color', esc([v.anio, v.color].filter(Boolean).join(' · '))) +
                    dato('Tarjeta actual', esc(cr.tarjeta)) +
                    dato('GPS / SOAT', esc(cr.gps_chip || '—') + (cr.gps_activo ? ' (activo)' : '') + ' · SOAT ' + (cr.soat ? 'vigente' : '—')) +
                '</dl></section></div>' +
                this._htmlCreditoResumen(cr, d.papeletas);
            return html;
        },

        _htmlSiguiente: function (d) {
            if (d.estado === 'anulado') {
                return '';
            }
            if (!d.siguiente) {
                return '<section class="adt_ftr__panel adt_ftr__next is-done"><div class="adt_ftr__next-head"><span class="adt_ftr__next-icon"><i class="fa fa-trophy"></i></span>' +
                    '<div><div class="adt_ftr__label">Transferencia completada</div><b>La moto ya está a nombre del cliente' +
                    (d.datos.entrega_fecha ? ' · entregada el ' + fecha(d.datos.entrega_fecha) : '') + '</b></div></div></section>';
            }
            var s = d.siguiente;
            var listo = !s.faltan.length;
            var edit = this.data.puede_editar;
            return '<section class="adt_ftr__panel adt_ftr__next' + (listo ? ' is-ready' : '') + '">' +
                '<div class="adt_ftr__next-head"><span class="adt_ftr__next-icon"><i class="fa ' + (ICONO_ETAPA[s.codigo] || 'fa-arrow-right') + '"></i></span>' +
                    '<div><div class="adt_ftr__label">Siguiente paso</div><b>' + esc(s.nombre) + '</b></div>' +
                    '<span class="adt_ftr__spacer"></span>' +
                    (edit && d.anterior ? '<button type="button" class="adt_ftr__btn is-ghost is-sm" data-action="retroceder" title="Regresar a la etapa anterior"><i class="fa fa-undo"></i></button>' : '') +
                    (edit ? '<button type="button" class="adt_ftr__btn ' + (listo ? 'is-success' : 'is-ghost') + '" data-action="avanzar"' + (listo ? '' : ' disabled') + '>' +
                        'Pasar a ' + esc(s.nombre) + ' <i class="fa fa-arrow-right"></i></button>' : '') +
                '</div>' +
                (listo ? '<div class="adt_ftr__muted">Todo listo para avanzar.</div>'
                    : '<div class="adt_ftr__label">Falta para avanzar</div><ul class="adt_ftr__todo">' + s.faltan.map(function (x) {
                        return '<li><i class="fa fa-square-o"></i> ' + esc(x) + '</li>';
                    }).join('') + '</ul>') +
                '</section>';
        },

        _htmlCreditoResumen: function (cr, papeletas) {
            var pct = cr.total_cuotas ? Math.round(100 * cr.pagadas / cr.total_cuotas) : 0;
            var impagas = (papeletas || []).filter(function (p) { return !p.pagada; });
            return '<section class="adt_ftr__panel"><h3 class="adt_ftr__panel-title"><i class="fa fa-credit-card"></i> Crédito ' + esc(cr.referencia) +
                ' <span class="adt_ftr__badge is-' + (cr.terminado ? 'ok' : 'atencion') + '">' + (cr.terminado ? 'Cancelado' : esc(cr.estado_texto)) + '</span></h3>' +
                '<div class="adt_ftr__progress-row"><span class="adt_ftr__bar"><span style="width:' + pct + '%"' + (pct >= 100 ? ' class="is-full"' : '') + '></span></span>' +
                    '<b>' + cr.pagadas + ' de ' + cr.total_cuotas + ' cuotas</b></div>' +
                '<dl class="adt_ftr__grid">' +
                    dato('Financiera', esc(cr.financiera)) +
                    dato('Desembolso / entrega', fecha(cr.desembolso) + ' / ' + fecha(cr.entrega)) +
                    dato('Valor del vehículo', dinero(cr.monto_total) + ' <span class="adt_ftr__muted">(inicial ' + dinero(cr.inicial) + ')</span>') +
                    dato('Cuota', dinero(cr.monto_cuota) + (cr.periodicidad ? ' · ' + esc(cr.periodicidad) : '')) +
                    dato('Última cuota', fecha(cr.fin)) +
                    dato('Último pago', fecha(cr.ultimo_pago)) +
                    dato('Saldo pendiente', cr.saldo ? '<span class="adt_ftr__crit">' + dinero(cr.saldo) + '</span>' : dinero(0)) +
                    dato('Mora pendiente', cr.mora ? '<span class="adt_ftr__crit">' + dinero(cr.mora) + '</span>' : dinero(0)) +
                    dato('Papeletas', papeletas.length ? papeletas.length + ' en total' +
                        (impagas.length ? ' · <span class="adt_ftr__crit">' + impagas.length + ' impaga(s)</span>' : ' · todas pagadas') : 'Ninguna') +
                    dato('Asesor', esc(cr.asesor)) +
                '</dl></section>';
        },

        // ---------------- pestaña Documentos

        _htmlDocumentos: function (d) {
            var self = this;
            var edit = this.data.puede_editar && d.estado !== 'anulado';
            var etapas = {};
            (this.data.etapas || []).forEach(function (e) { etapas[e.codigo] = e.nombre; });
            var pct = d.docs_total ? Math.round(100 * d.docs_listos / d.docs_total) : 100;
            var porEtapa = _.groupBy(d.documentos, 'etapa');
            var orden = this.data.orden.filter(function (e) { return porEtapa[e]; });
            return '<section class="adt_ftr__panel"><div class="adt_ftr__progress-row"><span class="adt_ftr__label">Obligatorios</span>' +
                    '<span class="adt_ftr__bar is-lg"><span style="width:' + pct + '%"' + (pct >= 100 ? ' class="is-full"' : '') + '></span></span>' +
                    '<b>' + d.docs_listos + ' de ' + d.docs_total + '</b></div>' +
                    '<div class="adt_ftr__muted">Cada documento se exige para entrar a una etapa. Sube el archivo (foto o PDF) y queda como recibido.</div></section>' +
                orden.map(function (e) {
                    return '<section class="adt_ftr__panel"><h3 class="adt_ftr__panel-title"><i class="fa ' + (ICONO_ETAPA[e] || 'fa-circle') + '"></i> Para ' +
                        esc(etapas[e] || e) + '</h3><div class="adt_ftr__doclist">' +
                        porEtapa[e].map(function (doc) { return self._htmlDoc(doc, edit); }).join('') + '</div></section>';
                }).join('') +
                (edit ? '<form class="adt_ftr__panel adt_ftr__inline-form" data-form="doc-agregar">' +
                    '<h3 class="adt_ftr__panel-title"><i class="fa fa-plus"></i> Agregar documento</h3>' +
                    '<input type="text" name="nombre" placeholder="Nombre del documento" required="required"/>' +
                    '<select name="etapa">' + this.data.etapas.filter(function (x) { return ['pendiente', 'anulado'].indexOf(x.codigo) < 0; }).map(function (x) {
                        return '<option value="' + x.codigo + '"' + (x.codigo === 'notaria' ? ' selected' : '') + '>Para ' + esc(x.nombre) + '</option>';
                    }).join('') + '</select>' +
                    '<label class="adt_ftr__check"><input type="checkbox" name="obligatorio"/> Obligatorio</label>' +
                    '<button type="submit" class="adt_ftr__btn">Agregar</button></form>' : '');
        },

        _htmlDoc: function (doc, edit) {
            var est = ESTADO_DOC[doc.estado] || ESTADO_DOC.pendiente;
            var archivo = doc.archivo
                ? '<div class="adt_ftr__doc-file">' +
                    (doc.imagen ? '<a href="' + esc(doc.url) + '" target="_blank" rel="noopener" class="adt_ftr__doc-thumb"><img src="' + esc(doc.url) + '" alt="" loading="lazy"/></a>'
                        : '<a href="' + esc(doc.url) + '" target="_blank" rel="noopener" class="adt_ftr__doc-thumb is-file"><i class="fa ' + (doc.pdf ? 'fa-file-pdf-o' : 'fa-file-o') + '"></i></a>') +
                    '<a href="' + esc(doc.descarga) + '" class="adt_ftr__doc-name" title="Descargar">' + esc(doc.archivo_nombre) + '</a>' +
                    (edit ? '<button type="button" class="adt_ftr__link is-danger" data-doc-quitar-archivo="' + doc.id + '" title="Quitar archivo"><i class="fa fa-trash-o"></i></button>' : '') +
                  '</div>'
                : '';
            return '<div class="adt_ftr__doc is-' + est.tono + '">' +
                '<span class="adt_ftr__doc-status" title="' + esc(est.texto) + '"><i class="fa ' + est.icono + '"></i></span>' +
                '<div class="adt_ftr__doc-main">' +
                    '<div class="adt_ftr__doc-title">' + esc(doc.nombre) + (doc.obligatorio ? ' <span class="adt_ftr__req" title="Obligatorio">*</span>' : '') +
                        (doc.fecha ? ' <span class="adt_ftr__muted">· ' + fecha(doc.fecha) + '</span>' : '') +
                        (doc.usuario ? ' <span class="adt_ftr__muted">· ' + esc(doc.usuario) + '</span>' : '') + '</div>' +
                    (doc.descripcion ? '<div class="adt_ftr__muted">' + esc(doc.descripcion) + '</div>' : '') +
                    archivo +
                    (edit ? '<input type="text" class="adt_ftr__doc-nota" data-doc-nota="' + doc.id + '" value="' + esc(doc.nota) + '" placeholder="Nota u observación…"/>'
                        : (doc.nota ? '<div class="adt_ftr__muted">' + esc(doc.nota) + '</div>' : '')) +
                '</div>' +
                (edit ? '<div class="adt_ftr__doc-actions">' +
                    '<div class="adt_ftr__seg">' + ['recibido', 'observado', 'no_aplica', 'pendiente'].map(function (e) {
                        return '<button type="button" class="' + (doc.estado === e ? 'is-active is-' + ESTADO_DOC[e].tono : '') + '" data-doc-estado="' + doc.id + ':' + e + '" title="' + ESTADO_DOC[e].texto + '">' +
                            '<i class="fa ' + ESTADO_DOC[e].icono + '"></i><span>' + ESTADO_DOC[e].texto + '</span></button>';
                    }).join('') + '</div>' +
                    '<label class="adt_ftr__btn is-ghost is-sm adt_ftr__upload"><i class="fa fa-upload"></i> ' + (doc.archivo ? 'Reemplazar' : 'Subir') +
                        '<input type="file" accept="image/*,application/pdf,.doc,.docx" data-doc-archivo="' + doc.id + '"/></label>' +
                    (!doc.obligatorio ? '<button type="button" class="adt_ftr__link is-danger" data-doc-quitar="' + doc.id + '" title="Quitar documento"><i class="fa fa-times"></i></button>' : '') +
                '</div>' : '<span class="adt_ftr__badge is-' + est.tono + '">' + est.texto + '</span>') +
            '</div>';
        },

        // ---------------- pestaña Trámite

        _htmlTramite: function (d) {
            var self = this;
            var edit = this.data.puede_editar && d.estado !== 'anulado';
            var valores = _.extend({}, d.datos, this.cambios);
            return SECCIONES.map(function (s) {
                return '<section class="adt_ftr__panel"><h3 class="adt_ftr__panel-title"><i class="fa ' + s[1] + '"></i> ' + esc(s[0]) +
                    (s[0].indexOf('Gastos') === 0 ? ' <span class="adt_ftr__muted">· total ' + dinero(
                        (parseFloat(valores.costo_notaria) || 0) + (parseFloat(valores.costo_sunarp) || 0) + (parseFloat(valores.costo_otros) || 0)) + '</span>' : '') +
                    '</h3><div class="adt_ftr__form-grid">' +
                    s[2].map(function (c) { return self._htmlCampo(c, valores[c[0]], edit); }).join('') + '</div></section>';
            }).join('');
        },

        _htmlCampo: function (c, valor, edit) {
            var nombre = c[0];
            var tipo = c[2];
            var op = c[3] || {};
            var cls = op.ancho === 2 ? ' class="is-wide"' : '';
            var dis = edit ? '' : ' disabled';
            var mod = this.cambios.hasOwnProperty(nombre) ? ' is-dirty' : '';
            if (tipo === 'bool') {
                return '<label class="adt_ftr__check' + mod + '"' + (op.ancho === 2 ? ' style="grid-column: span 2"' : '') + '><input type="checkbox" data-campo="' + nombre + '"' +
                    (valor ? ' checked' : '') + dis + '/> ' + esc(c[1]) + '</label>';
            }
            var control;
            if (tipo === 'text') {
                control = '<textarea rows="2" data-campo="' + nombre + '"' + dis + '>' + esc(valor || '') + '</textarea>';
            } else if (tipo === 'sel') {
                control = '<select data-campo="' + nombre + '"' + dis + '>' + op.opciones.map(function (o) {
                    return '<option value="' + o[0] + '"' + (String(valor) === o[0] ? ' selected' : '') + '>' + esc(o[1]) + '</option>';
                }).join('') + '</select>';
            } else {
                var t = tipo === 'date' ? 'date' : (tipo === 'float' ? 'number' : 'text');
                control = '<input type="' + t + '"' + (tipo === 'float' ? ' step="0.01" min="0"' : '') + ' data-campo="' + nombre + '" value="' +
                    esc(valor === false || valor === null || valor === undefined ? '' : valor) + '"' + dis + '/>';
            }
            return '<label' + cls + (mod ? ' data-dirty="1"' : '') + '><span>' + esc(c[1]) + '</span>' + control + '</label>';
        },

        _onCampo: function (ev) {
            var el = ev.currentTarget;
            var nombre = el.getAttribute('data-campo');
            var valor = el.type === 'checkbox' ? el.checked : el.value;
            var original = this.ficha.data.datos[nombre];
            var tipoFloat = el.type === 'number';
            var igual = tipoFloat ? (parseFloat(valor) || 0) === (parseFloat(original) || 0) : String(valor) === String(original === false ? (el.type === 'checkbox' ? false : '') : original);
            if (igual) {
                delete this.cambios[nombre];
            } else {
                this.cambios[nombre] = tipoFloat ? (parseFloat(valor) || 0) : valor;
            }
            var hay = Object.keys(this.cambios).length;
            this.$('[data-action="guardar-tramite"]').prop('disabled', !hay);
            this.$('[data-ref="cambios-txt"]').text(hay ? 'Hay ' + plural(hay, 'cambio', 'cambios') + ' sin guardar' : 'Sin cambios');
            $(el).closest('label').toggleClass('is-dirty', !igual);
        },

        _onGuardarTramite: function (ev) {
            var self = this;
            var btn = ev.currentTarget;
            btn.disabled = true;
            btn.innerHTML = '<i class="fa fa-circle-o-notch fa-spin"></i> Guardando…';
            this._llamar('tr_guardar', {transferencia_id: this.ficha.id, valores: this.cambios}).then(function (d) {
                self.cambios = {};
                self._setFicha(d);
                self._avisar('Datos del trámite guardados.', 'success');
                self._cargar(false);
            }).guardedCatch(function (err) {
                btn.disabled = false;
                btn.innerHTML = '<i class="fa fa-save"></i> Guardar';
                self._avisar(mensajeError(err, 'No se pudo guardar.'), 'danger');
            });
        },

        // ---------------- pestaña Crédito

        _htmlCredito: function (d) {
            var cr = d.credito;
            var tono = {pagado: 'ok', retrasado: 'critico', a_cuenta: 'atencion', pendiente: 'neutral'};
            return this._htmlCreditoResumen(cr, d.papeletas) +
                '<section class="adt_ftr__panel"><h3 class="adt_ftr__panel-title"><i class="fa fa-calendar"></i> Cronograma <span class="adt_ftr__muted">· ' +
                    cr.cronograma.length + ' cuotas</span></h3>' +
                    (cr.cronograma.length ? '<div class="adt_ftr__table-wrap is-compact"><table class="adt_ftr__table is-compact"><thead><tr><th>N.º</th><th>Vence</th><th class="is-num">Monto</th>' +
                        '<th class="is-num">Saldo</th><th>Estado</th><th>Pagado el</th></tr></thead><tbody>' +
                        cr.cronograma.map(function (q) {
                            return '<tr><td>' + esc(q.n) + '</td><td>' + fecha(q.fecha) + '</td><td class="is-num">' + dinero(q.monto) + '</td>' +
                                '<td class="is-num">' + (q.saldo ? dinero(q.saldo) : '—') + '</td>' +
                                '<td><span class="adt_ftr__tag is-' + (tono[q.estado] || 'neutral') + '">' + esc(q.estado_texto) + '</span></td>' +
                                '<td>' + esc(q.pago || '') + '</td></tr>';
                        }).join('') + '</tbody></table></div>' : '<div class="adt_ftr__muted">Sin cronograma.</div>') +
                '</section>' +
                '<section class="adt_ftr__panel"><h3 class="adt_ftr__panel-title"><i class="fa fa-file-text-o"></i> Papeletas del vehículo</h3>' +
                    (d.papeletas.length ? '<table class="adt_ftr__table is-compact"><thead><tr><th>N.º</th><th>Fecha</th><th class="is-num">Monto</th><th>Estado</th></tr></thead><tbody>' +
                        d.papeletas.map(function (p) {
                            return '<tr><td>' + esc(p.numero) + '</td><td>' + fecha(p.fecha) + '</td><td class="is-num">' + dinero(p.monto) + '</td>' +
                                '<td><span class="adt_ftr__tag is-' + (p.pagada ? 'ok' : 'critico') + '">' + (p.pagada ? 'Pagada' : 'Pendiente') + '</span></td></tr>';
                        }).join('') + '</tbody></table>' : '<div class="adt_ftr__muted">Sin papeletas registradas.</div>') +
                '</section>';
        },

        // ---------------- pestaña Bitácora

        _htmlBitacora: function (d) {
            var edit = this.data.puede_editar && d.estado !== 'anulado';
            var tipos = [['nota', 'Nota', 'fa-sticky-note-o'], ['llamada', 'Llamada', 'fa-phone'], ['whatsapp', 'WhatsApp', 'fa-whatsapp'], ['visita', 'Visita / cita', 'fa-map-marker']];
            return (edit ? '<form class="adt_ftr__panel adt_ftr__evento-form" data-form="evento">' +
                    '<div class="adt_ftr__seg is-wide">' + tipos.map(function (t, i) {
                        return '<button type="button" class="' + (i === 0 ? 'is-active is-info' : '') + '" data-evento-tipo="' + t[0] + '"><i class="fa ' + t[2] + '"></i><span>' + t[1] + '</span></button>';
                    }).join('') + '</div>' +
                    '<input type="hidden" name="tipo" value="nota"/>' +
                    '<textarea name="texto" rows="2" placeholder="¿Qué se hizo? Ej.: se coordinó la firma en notaría para el viernes" required="required"></textarea>' +
                    '<div class="adt_ftr__evento-row"><input type="text" name="resultado" placeholder="Resultado / próximo paso (opcional)"/>' +
                    '<button type="submit" class="adt_ftr__btn is-primary"><i class="fa fa-plus"></i> Registrar</button></div></form>' : '') +
                '<section class="adt_ftr__panel"><ol class="adt_ftr__timeline">' + (d.eventos.length ? d.eventos.map(function (e) {
                    return '<li class="is-' + e.tipo + '"><span class="adt_ftr__tl-dot"><i class="fa ' + (TIPO_EVENTO_ICONO[e.tipo] || 'fa-circle') + '"></i></span>' +
                        '<div class="adt_ftr__tl-body"><div class="adt_ftr__tl-head"><b>' + esc(e.tipo_texto) + '</b>' +
                            '<span class="adt_ftr__muted">' + esc(e.usuario) + ' · <span title="' + esc(fechaHora(e.fecha)) + '">' + esc(hace(e.fecha)) + '</span>' +
                            (e.etapa ? ' · ' + esc(e.etapa) : '') + '</span></div>' +
                            '<div class="adt_ftr__tl-text">' + esc(e.texto).replace(/\n/g, '<br/>') + '</div>' +
                            (e.resultado ? '<div class="adt_ftr__tl-result"><i class="fa fa-level-up fa-rotate-90"></i> ' + esc(e.resultado).replace(/\n/g, '<br/>') + '</div>' : '') +
                        '</div></li>';
                }).join('') : '<li class="adt_ftr__muted">Sin movimientos.</li>') + '</ol></section>';
        },

        _onEventoTipo: function (ev) {
            var $b = $(ev.currentTarget);
            $b.siblings().removeClass('is-active is-info');
            $b.addClass('is-active is-info');
            $b.closest('form').find('[name="tipo"]').val($b.attr('data-evento-tipo'));
        },

        _onEvento: function (ev) {
            ev.preventDefault();
            var self = this;
            var f = ev.currentTarget;
            var texto = f.texto.value.trim();
            if (!texto) {
                return;
            }
            $(f).find('button[type="submit"]').prop('disabled', true);
            this._llamar('tr_evento', {transferencia_id: this.ficha.id, tipo: f.tipo.value, texto: texto, resultado: f.resultado.value})
                .then(function (d) {
                    self._setFicha(d);
                    self._avisar('Registrado en la bitácora.', 'success');
                }).guardedCatch(function (err) {
                    $(f).find('button[type="submit"]').prop('disabled', false);
                    self._avisar(mensajeError(err, 'No se pudo registrar.'), 'danger');
                });
        },

        // ---------------- documentos

        _docLlamada: function (documentoId, valores, mensaje) {
            var self = this;
            return this._llamar('tr_documento', {documento_id: documentoId, valores: valores}).then(function (d) {
                self._setFicha(d);
                if (mensaje) {
                    self._avisar(mensaje, 'success');
                }
                self._cargar(false);
            }).guardedCatch(function (err) {
                self._avisar(mensajeError(err, 'No se pudo actualizar el documento.'), 'danger');
            });
        },

        _onDocEstado: function (ev) {
            var p = ev.currentTarget.getAttribute('data-doc-estado').split(':');
            this._docLlamada(parseInt(p[0], 10), {estado: p[1]});
        },

        _onDocNota: function (ev) {
            this._docLlamada(parseInt(ev.currentTarget.getAttribute('data-doc-nota'), 10), {nota: ev.currentTarget.value});
        },

        _onDocArchivo: function (ev) {
            var self = this;
            var input = ev.currentTarget;
            var file = input.files && input.files[0];
            if (!file) {
                return;
            }
            if (file.size > 15 * 1024 * 1024) {
                this._avisar('El archivo pesa más de 15 MB.', 'warning');
                return;
            }
            var id = parseInt(input.getAttribute('data-doc-archivo'), 10);
            $(input).closest('label').addClass('is-loading').find('i').attr('class', 'fa fa-circle-o-notch fa-spin');
            leerArchivo(file).then(function (b64) {
                return self._docLlamada(id, {archivo: b64, archivo_nombre: file.name}, 'Archivo cargado.');
            });
        },

        _onDocQuitarArchivo: function (ev) {
            if (window.confirm('¿Quitar el archivo de este documento?')) {
                this._docLlamada(parseInt(ev.currentTarget.getAttribute('data-doc-quitar-archivo'), 10), {quitar_archivo: true});
            }
        },

        _onDocQuitar: function (ev) {
            var self = this;
            if (!window.confirm('¿Quitar este documento del checklist?')) {
                return;
            }
            this._llamar('tr_documento_quitar', {documento_id: parseInt(ev.currentTarget.getAttribute('data-doc-quitar'), 10)})
                .then(function (d) { self._setFicha(d); })
                .guardedCatch(function (err) { self._avisar(mensajeError(err, 'No se pudo quitar.'), 'danger'); });
        },

        _onDocAgregar: function (ev) {
            ev.preventDefault();
            var self = this;
            var f = ev.currentTarget;
            this._llamar('tr_documento_agregar', {transferencia_id: this.ficha.id, nombre: f.nombre.value,
                obligatorio: f.obligatorio.checked, etapa: f.etapa.value})
                .then(function (d) { self._setFicha(d); self._cargar(false); })
                .guardedCatch(function (err) { self._avisar(mensajeError(err, 'No se pudo agregar.'), 'danger'); });
        },

        // ---------------- acciones de la ficha

        _onTab: function (ev) {
            var tab = ev.currentTarget.getAttribute('data-tab');
            if (this.ficha.tab === 'tramite' && tab !== 'tramite' && Object.keys(this.cambios).length &&
                    !window.confirm('Hay cambios sin guardar en el trámite. ¿Descartarlos?')) {
                return;
            }
            if (tab !== 'tramite') {
                this.cambios = {};
            }
            this.ficha.tab = tab;
            this._renderFicha();
            this._ref('drawer').find('.adt_ftr__drawer-body').scrollTop(0);
        },

        _moverFicha: function (estado, btn) {
            var self = this;
            if (btn) {
                btn.disabled = true;
            }
            this._llamar('tr_mover', {ids: [this.ficha.id], estado: estado}).then(function (res) {
                if (res.errores.length) {
                    self._mostrarErrores(res, 'mover');
                } else {
                    self._avisar('Etapa actualizada.', 'success');
                }
                return self._recargarTodo();
            }).guardedCatch(function (err) {
                if (btn) {
                    btn.disabled = false;
                }
                self._avisar(mensajeError(err, 'No se pudo mover.'), 'danger');
            });
        },

        _onAvanzar: function (ev) {
            var s = this.ficha.data.siguiente;
            if (s) {
                this._moverFicha(s.codigo, ev.currentTarget);
            }
        },

        _onRetroceder: function (ev) {
            var d = this.ficha.data;
            if (d.anterior && window.confirm('¿Regresar la gestión a la etapa anterior?')) {
                this._moverFicha(d.anterior, ev.currentTarget);
            }
        },

        _onMoverUno: function () {
            var d = this.ficha.data;
            this._abrirModalAccion('mover', [d.id], {nombre: d.cliente, estado: d.estado, desdeFicha: true});
        },

        _onAsignarUno: function () {
            var d = this.ficha.data;
            this._abrirModalAccion('asignar', [d.id], {nombre: d.cliente, actual: d.responsable_id, limite: d.fecha_limite, desdeFicha: true});
        },

        _onAnularUno: function () {
            var d = this.ficha.data;
            this._abrirModalAccion('anular', [d.id], {nombre: d.cliente, desdeFicha: true});
        },

        _onIniciarUno: function (ev) {
            ev.stopPropagation();
            var id = parseInt(ev.currentTarget.getAttribute('data-cuenta'), 10);
            var item = _.findWhere(this.items, {cuenta_id: id}) || (this.ficha && this.ficha.data) || {};
            this._abrirModalAccion('iniciar', [id], {nombre: item.cliente, desdeFicha: !!this.ficha});
        },

        _onReabrir: function () {
            var self = this;
            this._llamar('tr_reabrir', {transferencia_id: this.ficha.id}).then(function () {
                self._avisar('Gestión reabierta.', 'success');
                return self._recargarTodo();
            }).guardedCatch(function (err) {
                self._avisar(mensajeError(err, 'No se pudo reabrir.'), 'danger');
            });
        },

        _onCredito: function () {
            var d = this.ficha.data;
            this.do_action({type: 'ir.actions.act_window', res_model: 'adt.comercial.cuentas', res_id: d.credito.id,
                views: [[false, 'form']], target: 'new'});
        },

        _onVehiculo: function () {
            var d = this.ficha.data;
            this.do_action({type: 'ir.actions.act_window', res_model: 'fleet.vehicle', res_id: d.vehiculo.id,
                views: [[false, 'form']], target: 'new'});
        },

        _onFichaPdf: function () {
            this._imprimir([this.ficha.id], 'ficha');
        },

        // ------------------------------------------------------------ configuración

        _onConfig: function () {
            var self = this;
            this._llamar('tr_config').then(function (cfg) {
                self.modal = {accion: 'config', cfg: cfg};
                self._renderConfig();
            });
        },

        _renderConfig: function () {
            var cfg = this.modal.cfg;
            var etapas = cfg.etapas;
            var fila = function (t) {
                return '<tr data-tipo="' + (t.id || '') + '">' +
                    '<td><input type="text" data-k="nombre" value="' + esc(t.nombre) + '"/></td>' +
                    '<td><select data-k="etapa">' + etapas.map(function (e) {
                        return '<option value="' + e.codigo + '"' + (e.codigo === t.etapa ? ' selected' : '') + '>' + esc(e.nombre) + '</option>';
                    }).join('') + '</select></td>' +
                    '<td class="is-center"><input type="checkbox" data-k="obligatorio"' + (t.obligatorio ? ' checked' : '') + '/></td>' +
                    '<td><input type="text" data-k="descripcion" value="' + esc(t.descripcion) + '"/></td>' +
                    '<td class="is-center"><input type="checkbox" data-k="activo"' + (t.activo ? ' checked' : '') + '/></td>' +
                    '<td>' + (t.id ? '' : '<button type="button" class="adt_ftr__link is-danger" data-action="cfg-quitar"><i class="fa fa-times"></i></button>') + '</td></tr>';
            };
            this._mostrarModal(
                '<h3 class="adt_ftr__modal-title">Configuración de transferencias</h3>' +
                '<div class="adt_ftr__form-grid">' + cfg.parametros.map(function (p) {
                    return '<label class="is-wide adt_ftr__param"><span>' + esc(p.etiqueta) + '</span><input type="number" min="0" data-param="' + p.clave + '" value="' + p.valor + '"/></label>';
                }).join('') + '</div>' +
                '<h4 class="adt_ftr__label" style="margin-top:14px">Checklist de documentos (para las nuevas gestiones)</h4>' +
                '<div class="adt_ftr__table-wrap is-compact"><table class="adt_ftr__table is-compact is-form"><thead><tr><th>Documento</th><th>Se exige para entrar a</th>' +
                    '<th>Oblig.</th><th>Indicaciones</th><th>Activo</th><th></th></tr></thead><tbody data-ref="cfg-tipos">' +
                    cfg.tipos.map(fila).join('') + '</tbody></table></div>' +
                '<button type="button" class="adt_ftr__btn is-ghost is-sm" data-action="cfg-agregar"><i class="fa fa-plus"></i> Agregar documento</button>' +
                '<div class="adt_ftr__modal-error" data-ref="modal-error"></div>' +
                '<footer class="adt_ftr__modal-foot"><button type="button" class="adt_ftr__btn is-ghost" data-modal-close>Cancelar</button>' +
                '<button type="button" class="adt_ftr__btn is-primary" data-action="confirmar">Guardar</button></footer>', 'is-wide');
            this._filaTipoNueva = fila;
        },

        _onCfgAgregar: function () {
            this._ref('modal').find('[data-ref="cfg-tipos"]').append(this._filaTipoNueva({id: null, nombre: '', etapa: 'notaria', obligatorio: true, descripcion: '', activo: true}));
        },

        _onCfgQuitar: function (ev) {
            $(ev.currentTarget).closest('tr').remove();
        },

        _guardarConfig: function (ev) {
            var self = this;
            var $m = this._ref('modal');
            var parametros = {};
            $m.find('[data-param]').each(function () { parametros[this.getAttribute('data-param')] = this.value; });
            var tipos = $m.find('[data-ref="cfg-tipos"] tr').map(function () {
                var $tr = $(this);
                return {
                    id: parseInt($tr.attr('data-tipo'), 10) || null,
                    nombre: $tr.find('[data-k="nombre"]').val(),
                    etapa: $tr.find('[data-k="etapa"]').val(),
                    obligatorio: $tr.find('[data-k="obligatorio"]').is(':checked'),
                    descripcion: $tr.find('[data-k="descripcion"]').val(),
                    activo: $tr.find('[data-k="activo"]').is(':checked'),
                };
            }).get();
            ev.currentTarget.disabled = true;
            this._llamar('tr_config_guardar', {parametros: parametros, tipos: tipos}).then(function () {
                self._cerrarModal();
                self._avisar('Configuración guardada.', 'success');
                self._cargar(false);
            }).guardedCatch(function (err) {
                ev.currentTarget.disabled = false;
                $m.find('[data-ref="modal-error"]').text(mensajeError(err, 'No se pudo guardar.'));
            });
        },

        // ------------------------------------------------------------ modal

        _mostrarModal: function (html, clase) {
            this._ref('modal').addClass('is-open').html(
                '<div class="adt_ftr__modal-backdrop" data-modal-close></div>' +
                '<div class="adt_ftr__modal ' + (clase || '') + '" role="dialog" aria-modal="true">' + html + '</div>');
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
            this.sel = {};
            this.items = [];
            return this._cargar(false);
        },

        _onVista: function (ev) {
            var v = ev.currentTarget.getAttribute('data-vista');
            if (v !== this.vista || this.filtro) {
                this._cambiarVista(v, '');
            }
        },

        _onFiltro: function (ev) {
            this.filtro = ev.currentTarget.getAttribute('data-filtro');
            this.sel = {};
            this._cargar(false);
        },

        _onKpi: function (ev) {
            var k = ev.currentTarget.getAttribute('data-kpi');
            if (k === 'candidatos') {
                return this._cambiarVista('candidatos', '');
            }
            if (k === 'completadas') {
                return this._cambiarVista('completadas', '');
            }
            if (k === 'mias') {
                this.responsable = 'yo';
                return this._cambiarVista('gestion', '');
            }
            this.responsable = '';
            this._cambiarVista('gestion', k === 'gestion' ? '' : k);
        },

        _onBuscar: function (ev) {
            this.busqueda = ev.currentTarget.value.trim();
            this.sel = {};
            this._buscarDiferido();
        },

        _onResponsable: function (ev) {
            this.responsable = ev.currentTarget.value;
            this.sel = {};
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
            var p = ev.currentTarget.getAttribute('data-abrir').split(':');
            this._abrirFicha(p[0], parseInt(p[1], 10), 'resumen');
        },
    });

    core.action_registry.add('adt_flota_360_transferencias', Transferencias);
    return Transferencias;
});
