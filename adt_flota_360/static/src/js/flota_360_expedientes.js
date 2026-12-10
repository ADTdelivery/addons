odoo.define('adt_flota_360.Expedientes', function (require) {
    'use strict';

    /**
     * Recepción de expedientes.
     *
     * Bandeja con los expedientes que suben las asesoras y solo dos estados:
     *   «Recepción»  → recibidos y aún no aprobados.
     *   «Aprobados»  → aprobados (completo).
     *
     * A la izquierda la lista (búsqueda por cliente, DNI, teléfono, asesora o placa); a la derecha
     * el expediente con sus datos y documentos. Cada documento tiene vista previa: las imágenes y los
     * PDF se abren en un visor a pantalla completa (zoom, girar, anterior / siguiente con el teclado).
     * «Aprobar» usa el botón del expediente, que también envía la notificación push a la asesora.
     */
    var AbstractAction = require('web.AbstractAction');
    var core = require('web.core');

    var esc = _.escape;
    var VISOR_PDF = '/web/static/lib/pdfjs/web/viewer.html?file=';

    var ESTADO_DOC = {
        aceptado: {texto: 'Cargado', tono: 'ok', icono: 'fa-check'},
        rechazado: {texto: 'Observado', tono: 'critico', icono: 'fa-exclamation'},
        incompleto: {texto: 'Incompleto', tono: 'atencion', icono: 'fa-adjust'},
        falta: {texto: 'Sin cargar', tono: 'neutral', icono: 'fa-minus'},
        cubierto: {texto: 'En archivo único', tono: 'info', icono: 'fa-files-o'},
    };

    // ------------------------------------------------------------ utilidades

    function fecha(f) {
        return f ? moment(f, 'YYYY-MM-DD').format('DD/MM/YYYY') : '—';
    }

    function hace(f) {
        return f ? moment.utc(f).local().fromNow() : '';
    }

    function fechaHora(f) {
        return f ? moment.utc(f).local().format('DD/MM/YYYY HH:mm') : '';
    }

    function tamano(b) {
        if (!b) {
            return '';
        }
        return b < 1024 * 1024 ? Math.max(1, Math.round(b / 1024)) + ' KB' : (b / 1024 / 1024).toFixed(1) + ' MB';
    }

    function iniciales(nombre) {
        var p = (nombre || '?').trim().split(/\s+/);
        return ((p[0] || '')[0] + ((p[1] || '')[0] || '')).toUpperCase();
    }

    function mensajeError(err, porDefecto) {
        if (err && err.event && err.event.preventDefault) {
            err.event.preventDefault();
        }
        var m = err && err.message;
        return (m && m.data && m.data.message) || (typeof m === 'string' ? m : '') || porDefecto;
    }

    function porcentaje(av) {
        if (!av || av.cubierto) {
            return 100;
        }
        return av.requeridos ? Math.round(100 * av.completos / av.requeridos) : 0;
    }

    // ------------------------------------------------------------ acción

    var Expedientes = AbstractAction.extend({
        template: 'adt_flota_360.Expedientes',
        hasControlPanel: false,

        events: {
            'click [data-vista]': '_onVista',
            'input [data-ref="buscar"]': '_onBuscar',
            'click [data-action="limpiar"]': '_onLimpiar',
            'click [data-action="recargar"]': '_onRecargar',
            'click [data-action="mas"]': '_onMas',
            'click [data-exp]': '_onAbrir',
            'keydown [data-exp]': '_onAbrirTecla',
            'click [data-action="cerrar-detalle"]': '_onCerrarDetalle',
            'click [data-action="aprobar"]': '_onAprobar',
            'click [data-action="confirmar-aprobar"]': '_onConfirmarAprobar',
            'click [data-action="pdf"]': '_onPdf',
            'click [data-action="formulario"]': '_onFormulario',
            'click [data-ver]': '_onVer',
            'click [data-modal-close]': '_onCerrarModal',
            'click [data-visor="cerrar"]': '_cerrarVisor',
            'click [data-visor="prev"]': '_onVisorPrev',
            'click [data-visor="next"]': '_onVisorNext',
            'click [data-visor="zoom-in"]': '_onZoomIn',
            'click [data-visor="zoom-out"]': '_onZoomOut',
            'click [data-visor="girar"]': '_onGirar',
            'click [data-visor="ajustar"]': '_onAjustar',
            'click [data-visor-ir]': '_onVisorIr',
            'click .adt_fex__visor-stage': '_onStageClick',
            'wheel .adt_fex__visor-stage': '_onRueda',
        },

        init: function () {
            this._super.apply(this, arguments);
            this.vista = 'recepcion';
            this.busqueda = '';
            this.data = null;
            this.items = [];
            this.sel = null;
            this.detalle = null;
            this.cargandoDetalle = false;
            this.visor = null;
            this._onTeclaGlobal = this._onTecla.bind(this);
            this._buscarDiferido = _.debounce(this._cargar.bind(this, false), 300);
        },

        start: function () {
            document.addEventListener('keydown', this._onTeclaGlobal);
            return Promise.all([this._super.apply(this, arguments), this._cargar(false)]);
        },

        destroy: function () {
            document.removeEventListener('keydown', this._onTeclaGlobal);
            this._super.apply(this, arguments);
        },

        // ------------------------------------------------------------ datos

        _llamar: function (method, kwargs) {
            return this._rpc({model: 'adt.flota360', method: method, kwargs: kwargs || {}}, {shadow: true});
        },

        _ref: function (nombre) {
            return this.$('[data-ref="' + nombre + '"]');
        },

        _avisar: function (msg, tipo) {
            this.displayNotification({type: tipo || 'info', message: msg, sticky: false});
        },

        _cargar: function (masItems) {
            var self = this;
            var offset = masItems ? this.items.length : 0;
            if (!masItems) {
                this._ref('lista').addClass('is-loading');
            }
            return this._llamar('expedientes_listar', {vista: this.vista, busqueda: this.busqueda, offset: offset})
                .then(function (data) {
                    self.data = data;
                    self.items = masItems ? self.items.concat(data.items) : data.items;
                    self._renderTabs();
                    self._renderLista();
                    // Si el seleccionado ya no está en esta bandeja, se cierra el detalle.
                    if (self.sel && !_.findWhere(self.items, {id: self.sel})) {
                        self.sel = null;
                        self.detalle = null;
                    }
                    if (!self.sel && self.items.length && window.innerWidth > 1000) {
                        return self._abrir(self.items[0].id);
                    }
                    self._renderDetalle();
                })
                .guardedCatch(function (err) {
                    self._ref('lista').removeClass('is-loading').html(self._htmlVacio('fa-exclamation-triangle',
                        'No se pudo cargar', mensajeError(err, 'Intenta de nuevo.')));
                });
        },

        _abrir: function (id) {
            var self = this;
            this.sel = id;
            this.cargandoDetalle = true;
            this.$('[data-exp]').removeClass('is-active').filter('[data-exp="' + id + '"]').addClass('is-active');
            this.$el.addClass('has-detalle');
            this._renderDetalle();
            return this._llamar('expedientes_detalle', {expediente_id: id}).then(function (d) {
                if (self.sel !== id) {
                    return;
                }
                self.detalle = d;
                self.cargandoDetalle = false;
                self._renderDetalle();
                self._ref('detalle').scrollTop(0);
            }).guardedCatch(function (err) {
                self.cargandoDetalle = false;
                self.detalle = null;
                self._ref('detalle').html(self._htmlVacio('fa-exclamation-triangle', 'No se pudo abrir el expediente',
                    mensajeError(err, 'Intenta de nuevo.')));
            });
        },

        // ------------------------------------------------------------ render

        _renderTabs: function () {
            var c = (this.data && this.data.conteos) || {};
            var self = this;
            this.$('[data-vista]').each(function () {
                var v = this.getAttribute('data-vista');
                this.classList.toggle('is-active', v === self.vista);
                this.setAttribute('aria-selected', v === self.vista ? 'true' : 'false');
                $(this).find('.adt_fex__tab-count').text(c[v] !== undefined ? c[v] : '');
            });
            this._ref('hoy').html(c.hoy
                ? '<i class="fa fa-bolt" aria-hidden="true"></i> ' + c.hoy + (c.hoy === 1 ? ' recibido hoy' : ' recibidos hoy')
                : '');
        },

        _renderLista: function () {
            var $l = this._ref('lista').removeClass('is-loading');
            if (!this.items.length) {
                $l.html(this.busqueda
                    ? this._htmlVacio('fa-search', 'Sin resultados', 'No hay expedientes que coincidan con «' + this.busqueda + '».')
                    : (this.vista === 'aprobados'
                        ? this._htmlVacio('fa-check-circle-o', 'Aún no hay aprobados', 'Los expedientes que apruebes aparecerán aquí.')
                        : this._htmlVacio('fa-inbox', 'Bandeja al día', 'No hay expedientes pendientes de aprobar.')));
                return;
            }
            var self = this;
            var total = this.data ? this.data.total : this.items.length;
            $l.html(
                '<div class="adt_fex__list-meta">' + total + (total === 1 ? ' expediente' : ' expedientes') +
                    (this.vista === 'recepcion' ? ' · más recientes primero' : ' · aprobados recientemente') + '</div>' +
                this.items.map(function (e) { return self._htmlTarjeta(e); }).join('') +
                (this.data && this.data.hay_mas
                    ? '<button type="button" class="adt_fex__btn is-ghost is-block" data-action="mas">Cargar más</button>' : ''));
        },

        _htmlTarjeta: function (e) {
            var pct = porcentaje(e.avance);
            var av = e.avance || {};
            var progreso = av.cubierto ? 'Archivo único' : (av.completos + '/' + av.requeridos + ' obligatorios');
            var thumbs = e.miniaturas.map(function (m) {
                return '<img src="' + esc(m) + '" alt="" loading="lazy"/>';
            }).join('');
            var masDocs = e.cargados - e.miniaturas.length;
            return '<article class="adt_fex__card' + (e.id === this.sel ? ' is-active' : '') + '" data-exp="' + e.id + '" tabindex="0" role="button" ' +
                    'aria-label="Abrir expediente de ' + esc(e.cliente) + '">' +
                '<div class="adt_fex__card-top">' +
                    '<span class="adt_fex__avatar">' + esc(iniciales(e.cliente)) + '</span>' +
                    '<div class="adt_fex__card-id">' +
                        '<div class="adt_fex__card-name">' + esc(e.cliente) + '</div>' +
                        '<div class="adt_fex__card-sub">' + esc([e.documento, e.asesora].filter(Boolean).join(' · ') || '—') + '</div>' +
                    '</div>' +
                    this._htmlEstado(e.aprobado, true) +
                '</div>' +
                '<div class="adt_fex__card-progress"><span class="adt_fex__bar"><span style="width:' + pct + '%"' +
                    (pct >= 100 ? ' class="is-full"' : '') + '></span></span><span class="adt_fex__card-pct">' + esc(progreso) + '</span></div>' +
                '<div class="adt_fex__card-foot">' +
                    (thumbs ? '<span class="adt_fex__thumbs">' + thumbs +
                        (masDocs > 0 ? '<span class="adt_fex__thumbs-more">+' + masDocs + '</span>' : '') + '</span>'
                        : '<span class="adt_fex__muted">' + (e.consolidado ? '<i class="fa fa-file-pdf-o"></i> Expediente en un archivo' : 'Sin fotos') + '</span>') +
                    '<span class="adt_fex__card-time" title="' + esc(fechaHora(e.aprobado ? e.actualizado : e.subido)) + '">' +
                        '<i class="fa fa-clock-o" aria-hidden="true"></i> ' + esc(hace(e.aprobado ? e.actualizado : e.subido)) + '</span>' +
                '</div>' +
            '</article>';
        },

        _htmlEstado: function (aprobado, chico) {
            return aprobado
                ? '<span class="adt_fex__estado is-ok' + (chico ? ' is-small' : '') + '"><i class="fa fa-check-circle" aria-hidden="true"></i> Aprobado</span>'
                : '<span class="adt_fex__estado is-info' + (chico ? ' is-small' : '') + '"><i class="fa fa-inbox" aria-hidden="true"></i> Recepción</span>';
        },

        _htmlVacio: function (icono, titulo, texto) {
            return '<div class="adt_fex__empty"><span class="adt_fex__empty-icon"><i class="fa ' + icono + '" aria-hidden="true"></i></span>' +
                '<div class="adt_fex__empty-title">' + esc(titulo) + '</div><div class="adt_fex__muted">' + esc(texto) + '</div></div>';
        },

        _renderDetalle: function () {
            var $d = this._ref('detalle');
            this.$el.toggleClass('has-detalle', !!this.sel);
            if (!this.sel) {
                $d.html(this._htmlVacio('fa-folder-open-o', 'Elige un expediente', 'Selecciona un expediente de la lista para revisar sus documentos.'));
                return;
            }
            if (this.cargandoDetalle || !this.detalle) {
                $d.html('<div class="adt_fex__skeleton"><span class="is-title"></span><span></span><span></span>' +
                    '<div class="adt_fex__skeleton-grid"><span></span><span></span><span></span><span></span></div></div>');
                return;
            }
            var d = this.detalle;
            var pct = porcentaje(d.avance);
            var av = d.avance || {};
            var puedeAprobar = !d.aprobado && this.data && this.data.puede_aprobar;
            this._indexarArchivos(d);
            $d.html(
                '<header class="adt_fex__det-head">' +
                    '<button type="button" class="adt_fex__icon-btn adt_fex__det-back" data-action="cerrar-detalle" title="Volver a la lista">' +
                        '<i class="fa fa-arrow-left" aria-hidden="true"></i></button>' +
                    '<span class="adt_fex__avatar is-lg">' + esc(iniciales(d.cliente)) + '</span>' +
                    '<div class="adt_fex__det-id">' +
                        '<div class="adt_fex__det-kicker">Expediente #' + d.id + ' · ' + esc(fecha(d.fecha)) + '</div>' +
                        '<h2 class="adt_fex__det-name">' + esc(d.cliente) + '</h2>' +
                        '<div class="adt_fex__chips">' +
                            (d.documento ? '<span class="adt_fex__chip"><i class="fa fa-id-card-o"></i>' + esc(d.documento) + '</span>' : '') +
                            (d.telefono ? '<span class="adt_fex__chip"><i class="fa fa-phone"></i>' + esc(d.telefono) + '</span>' : '') +
                            (d.asesora ? '<span class="adt_fex__chip"><i class="fa fa-user-o"></i>' + esc(d.asesora) + '</span>' : '') +
                            (d.vehiculo ? '<span class="adt_fex__chip"><i class="fa fa-motorcycle"></i>' + esc(d.vehiculo) + '</span>' : '') +
                        '</div>' +
                    '</div>' +
                    '<div class="adt_fex__det-actions">' +
                        this._htmlEstado(d.aprobado) +
                        (d.pdf ? '<button type="button" class="adt_fex__icon-btn" data-action="pdf" title="Descargar PDF del expediente"><i class="fa fa-file-pdf-o"></i></button>' : '') +
                        '<button type="button" class="adt_fex__icon-btn" data-action="formulario" title="Abrir formulario completo"><i class="fa fa-external-link"></i></button>' +
                        (puedeAprobar ? '<button type="button" class="adt_fex__btn is-success" data-action="aprobar"><i class="fa fa-check" aria-hidden="true"></i> Aprobar</button>' : '') +
                    '</div>' +
                '</header>' +
                this._htmlFlujo(d) +
                '<section class="adt_fex__panel adt_fex__progress-panel">' +
                    '<div class="adt_fex__progress-head"><span class="adt_fex__label">Documentos obligatorios</span>' +
                        '<b>' + (av.cubierto ? 'Cubiertos por archivo único' : av.completos + ' de ' + av.requeridos) + '</b></div>' +
                    '<span class="adt_fex__bar is-lg"><span style="width:' + pct + '%"' + (pct >= 100 ? ' class="is-full"' : '') + '></span></span>' +
                    (av.rechazados ? '<div class="adt_fex__note is-critico"><i class="fa fa-exclamation-circle"></i> ' + av.rechazados +
                        (av.rechazados === 1 ? ' documento observado' : ' documentos observados') + ' en la revisión del formulario.</div>' : '') +
                    (!d.aprobado && pct < 100 ? '<div class="adt_fex__note is-atencion"><i class="fa fa-info-circle"></i> Faltan documentos obligatorios; puedes aprobar igual si ya los revisaste por otro medio.</div>' : '') +
                '</section>' +
                (d.consolidado ? this._htmlGrupo({titulo: 'Expediente en un solo archivo', documentos: [d.consolidado]}) : '') +
                d.grupos.map(this._htmlGrupo.bind(this)).join('') +
                this._htmlDatos(d.datos)
            );
        },

        // Recorrido de dos pasos: Recepción → Aprobado.
        _htmlFlujo: function (d) {
            return '<ol class="adt_fex__flow">' +
                '<li class="is-done"><span class="adt_fex__flow-dot"><i class="fa fa-inbox"></i></span>' +
                    '<div><b>Recepción</b><span>' + esc(fechaHora(d.subido) || fecha(d.fecha)) + '</span></div></li>' +
                '<li class="adt_fex__flow-line' + (d.aprobado ? ' is-done' : '') + '"></li>' +
                '<li class="' + (d.aprobado ? 'is-done' : 'is-next') + '"><span class="adt_fex__flow-dot"><i class="fa fa-check"></i></span>' +
                    '<div><b>Aprobado</b><span>' + (d.aprobado ? esc(fechaHora(d.actualizado)) : 'Pendiente') + '</span></div></li>' +
            '</ol>';
        },

        _htmlGrupo: function (g) {
            var self = this;
            var docs = g.documentos;
            return '<section class="adt_fex__panel"><h3 class="adt_fex__panel-title">' + esc(g.titulo) +
                '<span class="adt_fex__muted"> · ' + docs.filter(function (x) { return x.estado !== 'falta'; }).length + '/' + docs.length + '</span></h3>' +
                '<div class="adt_fex__docs">' + docs.map(function (doc) {
                    return doc.archivos.map(function (a) { return self._htmlArchivo(doc, a); }).join('');
                }).join('') + '</div></section>';
        },

        _htmlArchivo: function (doc, a) {
            var titulo = doc.label + (a.lado ? ' · ' + a.lado : '');
            var est = ESTADO_DOC[a.cargado ? (doc.estado === 'incompleto' ? 'aceptado' : doc.estado) : (doc.estado === 'cubierto' ? 'cubierto' : 'falta')] || ESTADO_DOC.falta;
            var vista;
            if (!a.cargado) {
                vista = '<div class="adt_fex__doc-thumb is-empty"><i class="fa fa-camera" aria-hidden="true"></i><span>Sin cargar</span></div>';
            } else {
                var idx = this._indice[a.url];
                var pdf = a.mimetype === 'application/pdf';
                var verAttr = idx !== undefined ? ' data-ver="' + idx + '"' : '';
                if (a.imagen) {
                    vista = '<button type="button" class="adt_fex__doc-thumb"' + verAttr + ' title="Ver ' + esc(titulo) + '">' +
                        '<img src="' + esc(a.miniatura) + '" alt="' + esc(titulo) + '" loading="lazy"/>' +
                        '<span class="adt_fex__doc-hover"><i class="fa fa-search-plus"></i> Ver</span></button>';
                } else if (pdf) {
                    vista = '<button type="button" class="adt_fex__doc-thumb is-file is-pdf"' + verAttr + ' title="Ver ' + esc(titulo) + '">' +
                        '<i class="fa fa-file-pdf-o" aria-hidden="true"></i><b>PDF</b>' +
                        (a.tamano ? '<span>' + tamano(a.tamano) + '</span>' : '') +
                        '<span class="adt_fex__doc-hover"><i class="fa fa-eye"></i> Vista previa</span></button>';
                } else {
                    vista = '<a class="adt_fex__doc-thumb is-file' + (a.word ? ' is-word' : '') + '" href="' + esc(a.descarga) + '" title="Descargar ' + esc(titulo) + '">' +
                        '<i class="fa ' + (a.word ? 'fa-file-word-o' : 'fa-file-o') + '" aria-hidden="true"></i><b>' + (a.word ? 'Word' : 'Archivo') + '</b>' +
                        '<span>Sin vista previa · descargar</span></a>';
                }
            }
            return '<figure class="adt_fex__doc is-' + est.tono + '">' + vista +
                '<figcaption><span class="adt_fex__doc-name" title="' + esc(titulo) + '">' + esc(doc.label) +
                    (a.lado ? ' <em>' + esc(a.lado) + '</em>' : '') + '</span>' +
                    '<span class="adt_fex__doc-meta">' +
                        '<span class="adt_fex__dot is-' + est.tono + '" title="' + esc(est.texto) + '"></span>' +
                        (a.cargado ? esc(fechaHora(a.fecha)) : (doc.obligatorio ? 'Obligatorio' : 'Opcional')) +
                        (a.cargado ? '<a href="' + esc(a.descarga) + '" class="adt_fex__doc-dl" title="Descargar"><i class="fa fa-download"></i></a>' : '') +
                    '</span>' +
                    (doc.obs && doc.estado === 'rechazado' ? '<span class="adt_fex__doc-obs">' + esc(doc.obs) + '</span>' : '') +
                '</figcaption></figure>';
        },

        _htmlDatos: function (datos) {
            if (!datos) {
                return '';
            }
            var campos = (datos.campos || []).map(function (c) {
                return '<div><dt>' + esc(c[0]) + '</dt><dd>' + esc(c[1]) + '</dd></div>';
            }).join('');
            var refs = (datos.referencias || []).map(function (r) {
                return '<li><i class="fa fa-user-circle-o" aria-hidden="true"></i>' + esc(r) + '</li>';
            }).join('');
            if (!campos && !refs) {
                return '';
            }
            return '<section class="adt_fex__panel"><h3 class="adt_fex__panel-title">Datos declarados</h3>' +
                (campos ? '<dl class="adt_fex__fields">' + campos + '</dl>' : '') +
                (refs ? '<div class="adt_fex__label adt_fex__refs-title">Referencias</div><ul class="adt_fex__refs">' + refs + '</ul>' : '') +
                '</section>';
        },

        // Archivos que se pueden previsualizar (imágenes y PDF), en el orden en que se muestran.
        _indexarArchivos: function (d) {
            var lista = [];
            var indice = {};
            var docs = (d.consolidado ? [d.consolidado] : []).concat(_.flatten(d.grupos.map(function (g) { return g.documentos; })));
            docs.forEach(function (doc) {
                doc.archivos.forEach(function (a) {
                    if (a.cargado && (a.imagen || a.mimetype === 'application/pdf')) {
                        indice[a.url] = lista.length;
                        lista.push({
                            url: a.url, descarga: a.descarga, miniatura: a.miniatura, pdf: !a.imagen,
                            titulo: doc.label + (a.lado ? ' · ' + a.lado : ''), fecha: a.fecha, tamano: a.tamano,
                        });
                    }
                });
            });
            this._archivos = lista;
            this._indice = indice;
        },

        // ------------------------------------------------------------ visor

        _abrirVisor: function (i) {
            this.visor = {i: i, zoom: 1, giro: 0};
            this._renderVisor();
            $('body').addClass('adt_fex--visor-open');
        },

        _cerrarVisor: function () {
            this.visor = null;
            this._ref('visor').empty().removeClass('is-open');
            $('body').removeClass('adt_fex--visor-open');
        },

        _renderVisor: function () {
            var v = this.visor;
            var lista = this._archivos || [];
            var a = lista[v.i];
            if (!a) {
                return this._cerrarVisor();
            }
            var multiple = lista.length > 1;
            var contenido = a.pdf
                ? '<iframe class="adt_fex__visor-pdf" src="' + esc(VISOR_PDF + encodeURIComponent(a.url)) + '" title="' + esc(a.titulo) + '"></iframe>'
                : '<img class="adt_fex__visor-img" src="' + esc(a.url) + '" alt="' + esc(a.titulo) + '" draggable="false" ' +
                    'style="transform: scale(' + v.zoom + ') rotate(' + v.giro + 'deg)"/>';
            var tira = multiple ? '<div class="adt_fex__visor-strip">' + lista.map(function (x, j) {
                return '<button type="button" class="adt_fex__visor-mini' + (j === v.i ? ' is-active' : '') + '" data-visor-ir="' + j + '" title="' + esc(x.titulo) + '">' +
                    (x.pdf ? '<i class="fa fa-file-pdf-o"></i>' : '<img src="' + esc(x.miniatura) + '" alt=""/>') + '</button>';
            }).join('') + '</div>' : '';
            this._ref('visor').addClass('is-open').html(
                '<div class="adt_fex__visor" role="dialog" aria-modal="true" aria-label="' + esc(a.titulo) + '">' +
                    '<header class="adt_fex__visor-bar">' +
                        '<div class="adt_fex__visor-title"><b>' + esc(a.titulo) + '</b>' +
                            '<span>' + (multiple ? (v.i + 1) + ' de ' + lista.length + ' · ' : '') + esc(this.detalle ? this.detalle.cliente : '') + '</span></div>' +
                        '<div class="adt_fex__visor-tools">' +
                            (a.pdf ? '' :
                                '<button type="button" data-visor="zoom-out" title="Alejar (−)"><i class="fa fa-search-minus"></i></button>' +
                                '<span class="adt_fex__visor-zoom">' + Math.round(v.zoom * 100) + '%</span>' +
                                '<button type="button" data-visor="zoom-in" title="Acercar (+)"><i class="fa fa-search-plus"></i></button>' +
                                '<button type="button" data-visor="ajustar" title="Ajustar (0)"><i class="fa fa-arrows-alt"></i></button>' +
                                '<button type="button" data-visor="girar" title="Girar (R)"><i class="fa fa-repeat"></i></button>' +
                                '<span class="adt_fex__visor-sep"></span>') +
                            '<a href="' + esc(a.pdf ? VISOR_PDF + encodeURIComponent(a.url) : a.url) + '" target="_blank" rel="noopener" title="Abrir en otra pestaña"><i class="fa fa-external-link"></i></a>' +
                            '<a href="' + esc(a.descarga) + '" title="Descargar"><i class="fa fa-download"></i></a>' +
                            '<button type="button" data-visor="cerrar" title="Cerrar (Esc)"><i class="fa fa-times"></i></button>' +
                        '</div>' +
                    '</header>' +
                    '<div class="adt_fex__visor-stage' + (a.pdf ? ' is-pdf' : '') + (v.zoom > 1 ? ' is-zoomed' : '') + '">' + contenido +
                        (multiple ? '<button type="button" class="adt_fex__visor-nav is-prev" data-visor="prev" title="Anterior (←)"><i class="fa fa-chevron-left"></i></button>' +
                            '<button type="button" class="adt_fex__visor-nav is-next" data-visor="next" title="Siguiente (→)"><i class="fa fa-chevron-right"></i></button>' : '') +
                    '</div>' +
                    tira +
                '</div>');
            var $act = this._ref('visor').find('.adt_fex__visor-mini.is-active');
            if ($act.length) {
                $act[0].scrollIntoView({block: 'nearest', inline: 'center'});
            }
        },

        _moverVisor: function (paso) {
            var n = (this._archivos || []).length;
            if (!this.visor || n < 2) {
                return;
            }
            this.visor = {i: (this.visor.i + paso + n) % n, zoom: 1, giro: 0};
            this._renderVisor();
        },

        _aplicarTransform: function () {
            var v = this.visor;
            var $stage = this._ref('visor').find('.adt_fex__visor-stage');
            $stage.toggleClass('is-zoomed', v.zoom > 1);
            $stage.find('.adt_fex__visor-img').css('transform', 'scale(' + v.zoom + ') rotate(' + v.giro + 'deg)');
            this._ref('visor').find('.adt_fex__visor-zoom').text(Math.round(v.zoom * 100) + '%');
        },

        _zoom: function (factor) {
            if (!this.visor || this._archivos[this.visor.i].pdf) {
                return;
            }
            this.visor.zoom = Math.min(5, Math.max(0.25, Math.round(this.visor.zoom * factor * 100) / 100));
            this._aplicarTransform();
        },

        _onVisorPrev: function (ev) { ev.stopPropagation(); this._moverVisor(-1); },
        _onVisorNext: function (ev) { ev.stopPropagation(); this._moverVisor(1); },
        _onZoomIn: function () { this._zoom(1.25); },
        _onZoomOut: function () { this._zoom(0.8); },
        _onAjustar: function () {
            if (this.visor) {
                this.visor.zoom = 1;
                this._aplicarTransform();
            }
        },
        _onGirar: function () {
            if (this.visor) {
                this.visor.giro = (this.visor.giro + 90) % 360;
                this._aplicarTransform();
            }
        },
        _onVisorIr: function (ev) {
            this.visor = {i: parseInt(ev.currentTarget.getAttribute('data-visor-ir'), 10), zoom: 1, giro: 0};
            this._renderVisor();
        },
        // Clic en el fondo (fuera de la imagen) cierra; doble acción sobre la imagen: acercar / ajustar.
        _onStageClick: function (ev) {
            if (ev.target.classList.contains('adt_fex__visor-stage')) {
                this._cerrarVisor();
            } else if (ev.target.classList.contains('adt_fex__visor-img')) {
                if (this.visor.zoom > 1) {
                    this.visor.zoom = 1;
                    this._aplicarTransform();
                } else {
                    this._zoom(2);
                }
            }
        },
        _onRueda: function (ev) {
            if (!this.visor || this._archivos[this.visor.i].pdf) {
                return;
            }
            ev.preventDefault();
            this._zoom(ev.originalEvent.deltaY < 0 ? 1.1 : 0.9);
        },

        _onTecla: function (ev) {
            if (this.visor) {
                var mapa = {
                    Escape: this._cerrarVisor, ArrowLeft: this._moverVisor.bind(this, -1), ArrowRight: this._moverVisor.bind(this, 1),
                    '+': this._zoom.bind(this, 1.25), '=': this._zoom.bind(this, 1.25), '-': this._zoom.bind(this, 0.8),
                    '0': this._onAjustar, r: this._onGirar, R: this._onGirar,
                };
                if (mapa[ev.key]) {
                    ev.preventDefault();
                    ev.stopPropagation();
                    mapa[ev.key].call(this);
                }
            } else if (ev.key === 'Escape' && this._ref('modal').hasClass('is-open')) {
                this._cerrarModal();
            }
        },

        // ------------------------------------------------------------ modal de aprobación

        _mostrarModal: function (html) {
            this._ref('modal').addClass('is-open').html(
                '<div class="adt_fex__modal-backdrop" data-modal-close></div>' +
                '<div class="adt_fex__modal" role="dialog" aria-modal="true">' + html + '</div>');
        },

        _cerrarModal: function () {
            this._ref('modal').removeClass('is-open').empty();
        },

        _onCerrarModal: function () {
            this._cerrarModal();
        },

        _onAprobar: function () {
            var d = this.detalle;
            if (!d) {
                return;
            }
            var av = d.avance || {};
            var faltan = av.cubierto ? 0 : Math.max(0, av.requeridos - av.completos);
            this._mostrarModal(
                '<div class="adt_fex__modal-icon is-ok"><i class="fa fa-check" aria-hidden="true"></i></div>' +
                '<h3 class="adt_fex__modal-title">¿Aprobar el expediente?</h3>' +
                '<p class="adt_fex__modal-text"><b>' + esc(d.cliente) + '</b>' + (d.asesora ? ' · asesora ' + esc(d.asesora) : '') + '</p>' +
                '<p class="adt_fex__modal-text adt_fex__muted">El expediente pasa a <b>Aprobados</b> y la asesora recibe una notificación en la app.</p>' +
                (faltan ? '<div class="adt_fex__note is-atencion"><i class="fa fa-exclamation-triangle"></i> Aún faltan ' + faltan +
                    (faltan === 1 ? ' documento obligatorio.' : ' documentos obligatorios.') + '</div>' : '') +
                '<div class="adt_fex__modal-error" data-ref="modal-error"></div>' +
                '<footer class="adt_fex__modal-foot">' +
                    '<button type="button" class="adt_fex__btn is-ghost" data-modal-close>Cancelar</button>' +
                    '<button type="button" class="adt_fex__btn is-success" data-action="confirmar-aprobar"><i class="fa fa-check"></i> Sí, aprobar</button>' +
                '</footer>');
            this._ref('modal').find('[data-action="confirmar-aprobar"]').trigger('focus');
        },

        _onConfirmarAprobar: function (ev) {
            var self = this;
            var id = this.detalle && this.detalle.id;
            var nombre = this.detalle && this.detalle.cliente;
            var btn = ev.currentTarget;
            btn.disabled = true;
            btn.innerHTML = '<i class="fa fa-circle-o-notch fa-spin"></i> Aprobando…';
            this._llamar('expedientes_aprobar', {expediente_id: id}).then(function () {
                self._cerrarModal();
                self._avisar('Expediente de ' + nombre + ' aprobado. Se notificó a la asesora.', 'success');
                // Sale de la bandeja de recepción: se abre el siguiente.
                var i = _.findIndex(self.items, {id: id});
                var siguiente = self.items[i + 1] || self.items[i - 1];
                self.sel = siguiente ? siguiente.id : null;
                self.detalle = null;
                if (!self.sel) {
                    self._renderDetalle();
                }
                return self._cargar(false).then(function () {
                    if (self.sel && (!self.detalle || self.detalle.id !== self.sel)) {
                        return self._abrir(self.sel);
                    }
                });
            }).guardedCatch(function (err) {
                btn.disabled = false;
                btn.innerHTML = '<i class="fa fa-check"></i> Sí, aprobar';
                self._ref('modal').find('[data-ref="modal-error"]').text(mensajeError(err, 'No se pudo aprobar el expediente.'));
            });
        },

        // ------------------------------------------------------------ eventos

        _onVista: function (ev) {
            var v = ev.currentTarget.getAttribute('data-vista');
            if (v === this.vista) {
                return;
            }
            this.vista = v;
            this.sel = null;
            this.detalle = null;
            this.items = [];
            this._renderTabs();
            this._cargar(false);
        },

        _onBuscar: function (ev) {
            this.busqueda = ev.currentTarget.value.trim();
            this.$('[data-action="limpiar"]').toggleClass('d-none', !this.busqueda);
            this._buscarDiferido();
        },

        _onLimpiar: function () {
            this._ref('buscar').val('').trigger('focus');
            this.busqueda = '';
            this.$('[data-action="limpiar"]').addClass('d-none');
            this._cargar(false);
        },

        _onRecargar: function () {
            var self = this;
            var $i = this.$('[data-action="recargar"] i').addClass('fa-spin');
            this._cargar(false).then(function () {
                if (self.sel) {
                    return self._abrir(self.sel);
                }
            }).finally(function () { $i.removeClass('fa-spin'); });
        },

        _onMas: function () {
            this._cargar(true);
        },

        _onAbrir: function (ev) {
            var id = parseInt(ev.currentTarget.getAttribute('data-exp'), 10);
            if (id !== this.sel || !this.detalle) {
                this._abrir(id);
            }
        },

        _onAbrirTecla: function (ev) {
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                this._onAbrir(ev);
            }
        },

        _onCerrarDetalle: function () {
            this.sel = null;
            this.detalle = null;
            this.$('[data-exp]').removeClass('is-active');
            this._renderDetalle();
        },

        _onVer: function (ev) {
            this._abrirVisor(parseInt(ev.currentTarget.getAttribute('data-ver'), 10));
        },

        _onPdf: function () {
            var self = this;
            this._rpc({model: 'adt.expediente', method: 'action_print_expediente_pdf', args: [[this.detalle.id]]})
                .then(function (accion) {
                    if (accion) {
                        return self.do_action(accion);
                    }
                }).guardedCatch(function (err) {
                    self._avisar(mensajeError(err, 'No se pudo generar el PDF.'), 'danger');
                });
        },

        _onFormulario: function () {
            this.do_action({
                type: 'ir.actions.act_window', res_model: 'adt.expediente', res_id: this.detalle.id,
                views: [[false, 'form']], target: 'current',
            });
        },
    });

    core.action_registry.add('adt_flota_360_expedientes', Expedientes);
    return Expedientes;
});
