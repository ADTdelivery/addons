odoo.define('adt_flota_360.Contactos', function (require) {
    'use strict';

    /**
     * Contactos (con el diseño del CRM comercial).
     *
     *   Lista    personas y empresas, con buscador (nombre, documento, celular o correo) y dos cuadros
     *            que filtran: clientes con datos incompletos y documentos sin verificar.
     *   Nuevo    en un panel lateral, primero el documento: el DNI / CE se consulta en RENIEC / Migraciones y los nombres
     *            llegan completos; si ya existe, se abre ese contacto en lugar de duplicarlo.
     *   Editar   el mismo panel, al tocar una fila. Todos los campos son obligatorios (salvo el teléfono fijo y el
     *            apellido materno con CE) y el botón de guardar se activa cuando están llenos; cada error se explica debajo de su campo y en un cuadro al pie.
     *
     * Las personas se guardan con las reglas únicas de cliente (res.partner.adt_guardar_cliente);
     * los errores vuelven por campo y se marcan en el formulario.
     */
    var AbstractAction = require('web.AbstractAction');
    var core = require('web.core');
    var Exito = require('adt_flota_360.Exito');

    var esc = _.escape;
    var MODELO = 'adt.flota360';
    var FUENTES = 'https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Manrope:wght@600;700;800&display=swap';
    var PAGINA = 60;
    var TIPOS = [['', 'Todos'], ['persona', 'Personas'], ['empresa', 'Empresas']];
    var CUADROS = [['incompletos', 'Con datos incompletos', 'vencidas'], ['sin_verificar', 'Documento sin verificar', 'hoy']];
    // Países del selector de celular: [bandera (ISO), nombre, código]. Perú primero: es el de casi todos.
    var PAISES = [
        ['pe', 'Perú', '51'], ['ar', 'Argentina', '54'], ['bo', 'Bolivia', '591'], ['br', 'Brasil', '55'], ['cl', 'Chile', '56'],
        ['co', 'Colombia', '57'], ['cr', 'Costa Rica', '506'], ['cu', 'Cuba', '53'], ['ec', 'Ecuador', '593'], ['sv', 'El Salvador', '503'],
        ['es', 'España', '34'], ['us', 'Estados Unidos', '1'], ['gt', 'Guatemala', '502'], ['ht', 'Haití', '509'], ['hn', 'Honduras', '504'],
        ['it', 'Italia', '39'], ['mx', 'México', '52'], ['ni', 'Nicaragua', '505'], ['pa', 'Panamá', '507'], ['py', 'Paraguay', '595'],
        ['do', 'República Dominicana', '1'], ['uy', 'Uruguay', '598'], ['ve', 'Venezuela', '58'],
    ];
    var ICONOS = {
        mas: '<path d="M12 5v14M5 12h14"/>',
        buscar: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
        cerrar: '<path d="M6 6l12 12M18 6L6 18"/>',
        check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
        abajo: '<path d="M6 9l6 6 6-6"/>',
        alerta: '<path d="M12 8v5M12 16.5v.5"/><path d="M10.3 3.9L2.6 17.5a2 2 0 001.7 3h15.4a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z"/>',
        pin: '<path d="M12 21s7-6.2 7-11.5a7 7 0 10-14 0C5 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>',
        persona: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0116 0"/>',
        empresa: '<path d="M4 21V5l8-2v18M12 8h8v13M3 21h18M8 8v.01M8 12v.01M8 16v.01M16 12v.01M16 16v.01"/>',
    };

    function svg(nombre, tam, trazo) {
        return '<svg aria-hidden="true" width="' + (tam || 16) + '" height="' + (tam || 16) + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="' +
            (trazo || 2) + '" stroke-linecap="round" stroke-linejoin="round">' + ICONOS[nombre] + '</svg>';
    }
    function telefono(t) {
        var d = String(t || '').replace(/\D/g, '');
        return d.length === 9 ? d.replace(/(\d{3})(\d{3})(\d{3})/, '$1 $2 $3') : (t || '');
    }
    function iniciales(nombre) {
        var p = (nombre || '?').trim().split(/\s+/);
        return ((p[0] || '')[0] || '?').toUpperCase() + ((p[1] || '')[0] || '').toUpperCase();
    }
    function opciones(lista, actual, vacio) {
        return (vacio ? '<option value="">' + esc(vacio) + '</option>' : '') + lista.map(function (o) {
            return '<option value="' + esc(o[0]) + '"' + (String(o[0]) === String(actual || '') ? ' selected' : '') + '>' + esc(o[1]) + '</option>';
        }).join('');
    }
    /** Campo con su etiqueta, la marca de obligatorio y el lugar de su mensaje de error. */
    function campo(etiqueta, control, ancho, obligatorio) {
        return '<label class="adt_fcrm__campo' + (ancho ? ' is-ancho' : '') + '" data-etiqueta="' + esc(etiqueta) + '"' + (obligatorio ? ' data-req="1"' : '') + '><span>' + esc(etiqueta) +
            (obligatorio ? ' <i class="adt_fcon__req" title="Obligatorio">*</i>' : '') + '</span>' + control + '<small class="adt_fcon__error"></small></label>';
    }
    function texto(nombre, valor, extra) {
        return '<input class="adt_fcrm__input" type="text" autocomplete="off" name="' + nombre + '" value="' + esc(valor || '') + '" ' + (extra || '') + '/>';
    }
    function mensajeError(err, porDefecto) {
        if (err && err.event && err.event.preventDefault) {
            err.event.preventDefault();
        }
        var m = err && err.message;
        return (m && m.data && m.data.message) || (typeof m === 'string' ? m : '') || porDefecto;
    }
    function bandera(iso) {
        return '<img src="/base/static/img/country_flags/' + iso + '.png" alt="" width="22" height="16"/>';
    }
    /** «+573001234567» -> {pais: Colombia, numero: '3001234567'}; sin «+» es de Perú. */
    function partirCelular(valor) {
        var v = String(valor || '').replace(/[\s-]/g, '');
        var pais = PAISES[0];
        if (v.charAt(0) === '+') {
            var resto = v.slice(1);
            pais = _.max(PAISES.filter(function (p) { return resto.indexOf(p[2]) === 0; }), function (p) { return p[2].length; });
            if (!pais || pais === -Infinity) {
                return {pais: PAISES[0], numero: v};
            }
            v = resto.slice(pais[2].length);
        }
        return {pais: pais, numero: v};
    }
    function esRuc(n) {
        return /^(10|15|16|17|20)\d{9}$/.test(n);
    }

    var Contactos = AbstractAction.extend({
        template: 'adt_flota_360.Contactos',
        hasControlPanel: false,

        events: {
            'click [data-action="nuevo"]': '_onNuevo',
            'click [data-tipo]': '_onTipo',
            'click [data-filtro]': '_onFiltro',
            'input [data-ref="buscar"]': '_onBuscar',
            'click [data-action="mas"]': '_onMas',
            'click [data-action="limpiar"]': '_onLimpiar',
            'click [data-abrir]': '_onAbrir',
            'keydown [data-abrir]': '_onAbrirTecla',
            // panel lateral
            'click [data-modal-close]': '_cerrarModal',
            'click [data-nuevo-tipo]': '_onNuevoTipo',
            'click [data-action="continuar"]': '_onContinuar',
            'keydown [data-ref="documento"]': '_onDocumentoTecla',
            'click [data-action="guardar"]': '_onGuardar',
            'click [data-existente]': '_onExistente',
            'input .adt_fcon__body [name]': '_onCampo',
            'change .adt_fcon__body [name]': '_onCampo',
            'focusout .adt_fcrm__form [name]': '_onCampoSalir',
            // celular
            'click [data-action="paises"]': '_onPaises',
            'click [data-pais]': '_onPais',
            'input [data-ref="celular"]': '_armarCelular',
            'focusout [data-ref="tel"]': '_onCelularSalir',
            // distrito
            'focusin [data-ref="distrito"]': '_onDistritoFoco',
            'focusout [data-ref="combo"]': '_onDistritoSalir',
            'input [data-ref="distrito"]': '_onDistrito',
            'keydown [data-ref="distrito"]': '_onDistritoTecla',
            'keydown [data-distrito]': '_onOpcionTecla',
            'click [data-distrito]': '_onElegirDistrito',
            'click [data-action="quitar-distrito"]': '_onQuitarDistrito',
        },

        init: function () {
            this._super.apply(this, arguments);
            this.busqueda = '';
            this.tipo = '';
            this.filtro = '';
            this.limite = PAGINA;
            this.data = null;
            this.cat = null;
            this.modal = null;
            this._onTeclaGlobal = this._onTecla.bind(this);
            this._buscarDiferido = _.debounce(this._cargar.bind(this), 300);
            this._distritosDiferido = _.debounce(this._buscarDistritos.bind(this), 250);
        },

        start: function () {
            if (!document.getElementById('adt_fcrm_fuentes')) {
                $('<link>', {id: 'adt_fcrm_fuentes', rel: 'stylesheet', href: FUENTES}).appendTo('head');
            }
            document.addEventListener('keydown', this._onTeclaGlobal);
            this._tema(true);
            this._ref('main').html('<div class="adt_fcrm__cargando">Cargando…</div>');
            return Promise.all([this._super.apply(this, arguments), this._cargar()]);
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
        _tema: function (activo) {
            $('body').toggleClass('adt_fcrm--tema', activo);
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
            return this._llamar('contactos_catalogos').then(function (c) {
                self.cat = c;
                return c;
            });
        },
        _cargar: function () {
            var self = this;
            var pedido = this._seq = (this._seq || 0) + 1;
            return this._llamar('contactos_lista', {buscar: this.busqueda, tipo: this.tipo || null, filtro: this.filtro || null, limite: this.limite}).then(function (d) {
                if (pedido === self._seq) {
                    self.data = d;
                    self._render();
                }
            });
        },

        // ------------------------------------------------------------ lista

        _render: function () {
            var self = this;
            var d = this.data;
            var c = d.cifras;
            if (!this._ref('lista').length) {  // armazón: el buscador no pierde el foco al escribir
                this._ref('main').html(
                    '<div class="adt_fcrm__head"><div><span class="adt_fcrm__kicker">Flota 360</span><h1>Contactos</h1>' +
                        '<p>Personas y empresas. Toca un contacto para ver o corregir sus datos.</p></div>' +
                        '<div class="adt_fcrm__row" data-ref="acciones"></div></div>' +
                    '<div class="adt_fcrm__cols"><section class="adt_fcrm__kpis" aria-label="Resumen" data-ref="kpis"></section>' +
                        '<section class="adt_fcrm__atender"><h2>Para completar · toca un cuadro para filtrar la lista</h2><div data-ref="cuadros"></div></section></div>' +
                    '<div class="adt_fcrm__toolbar"><h2>Lista <span data-ref="n"></span></h2>' +
                        '<div class="adt_fcrm__segs" role="group" aria-label="Tipo de contacto" data-ref="tipos"></div>' +
                        '<div class="adt_fcrm__search">' + svg('buscar') + '<input type="search" class="adt_fcrm__input" data-ref="buscar" autocomplete="off" ' +
                            'aria-label="Buscar contacto" placeholder="Buscar por nombre, documento, celular o correo"/></div></div>' +
                    '<div data-ref="lista" aria-live="polite"></div>');
                this._ref('buscar').val(this.busqueda);
            }
            this._ref('acciones').html(d.puede_crear ? '<button type="button" class="adt_fcrm__btn is-primary" data-action="nuevo">' + svg('mas') + 'Nuevo contacto</button>' : '');
            this._ref('kpis').html(
                '<div><span>Contactos</span><b>' + c.total.toLocaleString('es-PE') + '</b><span>en total</span></div>' +
                '<div><span>Personas</span><b>' + c.personas.toLocaleString('es-PE') + '</b><span>clientes y prospectos</span></div>' +
                '<div><span>Empresas</span><b>' + c.empresas.toLocaleString('es-PE') + '</b><span>con RUC</span></div>');
            this._ref('cuadros').html(CUADROS.map(function (q) {
                var n = c[q[0]];
                return '<button type="button" class="adt_fcrm__tile is-' + q[2] + (n ? '' : ' is-cero') + '" data-filtro="' + q[0] + '" aria-pressed="' + (self.filtro === q[0]) +
                    '"><b>' + n + '</b><span>' + q[1] + '</span></button>';
            }).join(''));
            this._ref('tipos').html(TIPOS.map(function (t) {
                return '<button type="button" data-tipo="' + t[0] + '" aria-pressed="' + (self.tipo === t[0]) + '">' + (t[0] ? svg(t[0], 15) : '') + t[1] + '</button>';
            }).join(''));
            this._ref('n').text('· ' + d.total.toLocaleString('es-PE'));
            this._ref('lista').html(this._htmlLista());
        },

        _htmlLista: function () {
            var d = this.data;
            if (!d.items.length) {
                var filtrado = this.busqueda || this.tipo || this.filtro;
                return '<div class="adt_fcrm__panel"><div class="adt_fcrm__vacio"><b>' + (filtrado ? 'Sin resultados' : 'Aún no hay contactos') + '</b>' +
                    (filtrado ? 'Ningún contacto coincide con la búsqueda. <button type="button" class="adt_fcrm__link" data-action="limpiar">Quitar filtros</button>'
                        : 'Registra el primero con «Nuevo contacto».') + '</div></div>';
            }
            var editable = d.puede_editar;
            return '<div class="adt_fcrm__table-wrap"><table class="adt_fcrm__table"><thead><tr><th scope="col">Contacto</th><th scope="col">Documento</th>' +
                '<th scope="col">Celular</th><th scope="col">Distrito</th><th scope="col">Estado de los datos</th></tr></thead><tbody>' +
                d.items.map(function (i) {
                    return '<tr' + (editable ? ' data-abrir="' + i.id + '" tabindex="0" role="button" aria-label="Abrir ' + esc(i.nombre) + '"' : '') + '>' +
                        '<td><div class="adt_fcrm__who"><span class="adt_fcrm__avatar is-36 av-' + (i.id % 3) + '">' + (i.empresa ? svg('empresa', 17) : esc(iniciales(i.nombre))) + '</span>' +
                            '<div><b>' + esc(i.nombre || 'Sin nombre') + '</b><span>' + esc(i.empresa ? 'Empresa' : (i.ocupacion || i.correo || 'Persona')) + '</span></div></div></td>' +
                        '<td>' + (i.documento ? '<span class="adt_fcrm__small">' + esc(i.tipo_documento) + '</span> ' + esc(i.documento) : '<span class="adt_fcrm__muted">Sin documento</span>') + '</td>' +
                        '<td>' + (i.celular ? esc(telefono(i.celular)) : '<span class="adt_fcrm__muted">—</span>') + '</td>' +
                        '<td>' + (i.distrito ? esc(i.distrito) : '<span class="adt_fcrm__muted">—</span>') + '</td>' +
                        '<td>' + htmlEstado(i) + '</td></tr>';
                }).join('') + '</tbody></table></div>' +
                (d.total > d.items.length ? '<button type="button" class="adt_fcrm__btn adt_fcrm__mas" data-action="mas">Ver más (' + (d.total - d.items.length).toLocaleString('es-PE') + ' restantes)</button>' : '');
        },

        _onTipo: function (ev) {
            this.tipo = ev.currentTarget.getAttribute('data-tipo');
            this.limite = PAGINA;
            this._cargar();
        },
        _onFiltro: function (ev) {
            var f = ev.currentTarget.getAttribute('data-filtro');
            this.filtro = this.filtro === f ? '' : f;
            this.limite = PAGINA;
            this._cargar();
        },
        _onBuscar: function (ev) {
            this.busqueda = ev.currentTarget.value;
            this.limite = PAGINA;
            this._buscarDiferido();
        },
        _onMas: function () {
            this.limite += PAGINA;
            this._cargar();
        },
        _onLimpiar: function () {
            this.busqueda = this.tipo = this.filtro = '';
            this.limite = PAGINA;
            this._ref('buscar').val('');
            this._cargar();
        },
        _onAbrir: function (ev) {
            this._abrir(parseInt(ev.currentTarget.getAttribute('data-abrir'), 10));
        },
        _onAbrirTecla: function (ev) {
            if (ev.key === 'Enter' || ev.key === ' ') {
                ev.preventDefault();
                this._onAbrir(ev);
            }
        },

        // ------------------------------------------------------------ nuevo: primero el documento

        _onNuevo: function () {
            this._paso1(false, '');
        },
        _paso1: function (empresa, documento) {
            this.modal = {accion: 'paso1', empresa: empresa};
            this._mostrarPanel('Nuevo contacto', 'Paso 1 de 2 · Documento',
                '<div class="adt_fcrm__segs" role="group" aria-label="Tipo de contacto">' +
                    '<button type="button" data-nuevo-tipo="persona" aria-pressed="' + !empresa + '">' + svg('persona', 15) + 'Persona</button>' +
                    '<button type="button" data-nuevo-tipo="empresa" aria-pressed="' + empresa + '">' + svg('empresa', 15) + 'Empresa</button></div>' +
                '<p class="adt_fcrm__muted">' + (empresa ? 'Escribe el RUC de la empresa (11 dígitos).'
                    : 'Empieza por el documento: con el DNI o el Carnet de Extranjería se completan los nombres y se evita registrar dos veces a la misma persona.') + '</p>' +
                campo(empresa ? 'RUC' : 'DNI o Carnet de Extranjería', '<input class="adt_fcrm__input" type="text" inputmode="numeric" autocomplete="off" name="documento" data-ref="documento" value="' +
                    esc(documento || '') + '" placeholder="' + (empresa ? '11 dígitos' : '8 dígitos (DNI) o 9 a 12 (CE)') + '"/>', true, true) +
                '<div data-ref="existente"></div>',
                '<button type="button" class="adt_fcrm__btn is-primary" data-action="continuar">Continuar</button>');
            this._validar();
        },
        _onNuevoTipo: function (ev) {
            this._paso1(ev.currentTarget.getAttribute('data-nuevo-tipo') === 'empresa', this._ref('documento').val());
        },
        _onDocumentoTecla: function (ev) {
            if (ev.key === 'Enter') {
                ev.preventDefault();
                this._onContinuar();
            }
        },
        _onContinuar: function () {
            var self = this;
            var m = this.modal;
            var btn = this._ref('drawer').find('[data-action="continuar"]')[0];
            var $campo = this._ref('documento').closest('.adt_fcrm__campo');
            var numero = String(this._ref('documento').val() || '').replace(/[\s.-]/g, '');
            this._limpiarErrores();
            this._ref('existente').empty();
            if (!numero) {
                return;
            }
            if (m.empresa) {
                if (!esRuc(numero)) {
                    return this._errorCampo($campo, 'El RUC tiene 11 dígitos y empieza con 10, 15, 16, 17 o 20.');
                }
                return this._formulario({empresa: true, datos: {document_number: numero}});
            }
            if (!/^\d{8,12}$/.test(numero)) {
                return this._errorCampo($campo, 'El DNI tiene 8 dígitos y el Carnet de Extranjería de 9 a 12.');
            }
            if (esRuc(numero)) {
                return this._errorCampo($campo, 'Ese número parece un RUC. Si es una empresa, elige «Empresa» arriba.');
            }
            btn.disabled = true;
            $(btn).text('Consultando…');
            this._llamar('consultar_documento', {documento: numero}).then(function (r) {
                btn.disabled = false;
                $(btn).text('Continuar');
                if (r.estado === 'invalido') {
                    self._errorCampo($campo, r.mensaje);
                } else if (r.estado === 'existente') {
                    self._ref('existente').html('<p class="adt_fcrm__aviso">' + esc(r.mensaje) + ' <button type="button" class="adt_fcrm__link" data-existente="' +
                        r.cliente_existente.id + '">Abrir ese contacto</button></p>');
                } else {
                    var d = r.m2o && r.m2o.l10n_pe_district;
                    var encontrado = r.estado === 'encontrado';
                    self._formulario({
                        verificado: encontrado, dni: numero.length === 8,
                        aviso: encontrado ? ['Documento encontrado en RENIEC / Migraciones: los nombres ya están completos.', '']
                            : [r.mensaje + (r.estado === 'no_encontrado' ? ' Si el número es correcto, completa los datos a mano.' : ''), 'is-warn'],
                        datos: {document_number: numero, nombre_completo: r.nombres, apellido_paterno: r.apellido_paterno, apellido_materno: r.apellido_materno,
                                nationality: numero.length === 8 ? 'peruana' : '', street: r.direccion, distrito_id: d && d[0], distrito_nombre: d && d[1]},
                    });
                }
            }).guardedCatch(function (err) {
                btn.disabled = false;
                $(btn).text('Continuar');
                self._errorGeneral([mensajeError(err, 'No se pudo consultar el documento.')]);
            });
        },
        _onExistente: function (ev) {
            this._abrir(parseInt(ev.currentTarget.getAttribute('data-existente'), 10));
        },

        // ------------------------------------------------------------ formulario

        _abrir: function (id) {
            var self = this;
            return this._llamar('contactos_ficha', {partner_id: id}).then(function (d) {
                var dni = d.tipo_documento === 'DNI';
                if (dni) {
                    d.nationality = 'peruana';
                }
                return self._formulario({
                    id: id, empresa: d.empresa, verificado: d.verificado, dni: dni, datos: d,
                    aviso: d.faltantes.length ? ['Para aprobar un crédito o imprimir documentos falta: ' + d.faltantes.join(', ') + '.', 'is-warn']
                        : (d.verificado ? ['Documento verificado con RENIEC / Migraciones: el documento y los nombres no se pueden cambiar.', ''] : null),
                });
            }).guardedCatch(function (err) {
                self._avisar(mensajeError(err, 'No se pudo abrir el contacto.'), 'danger');
            });
        },

        /** m: {id, empresa, verificado, dni, aviso: [texto, clase], datos}. Sin id es un contacto nuevo. */
        _formulario: function (m) {
            var self = this;
            return this._catalogos().then(function (c) {
                var d = m.datos || {};
                var nuevo = !m.id;
                var fijo = m.verificado ? ' disabled' : '';
                if (nuevo && !m.empresa && !d.marital_status) {
                    d.marital_status = 'soltero';
                }
                var sel = function (n, lista, vacio, extra) {
                    return '<select class="adt_fcrm__input" name="' + n + '"' + (extra || '') + '>' + opciones(lista, d[n], vacio) + '</select>';
                };
                var cel = partirCelular(d.mobile);
                var contacto = '<div class="adt_fcrm__campo" data-etiqueta="Celular" data-req="1" data-ref="tel"><label for="adt_fcon_celular">Celular <i class="adt_fcon__req" title="Obligatorio">*</i></label>' +
                        '<input type="hidden" name="mobile" value="' + esc(d.mobile || '') + '"/>' +
                        '<div class="adt_fcon__tel"><button type="button" class="adt_fcon__pais" data-action="paises" data-ref="pais" aria-haspopup="listbox" aria-expanded="false" title="País del celular">' +
                                self._htmlPais(cel.pais) + '</button>' +
                            '<input class="adt_fcrm__input" type="text" id="adt_fcon_celular" inputmode="tel" autocomplete="off" data-ref="celular" value="' + esc(cel.numero) + '" placeholder="9XX XXX XXX"/></div>' +
                        '<div class="adt_fcon__opciones adt_fcon__paises" role="listbox" aria-label="País del celular" data-ref="paises"></div><small class="adt_fcon__error"></small></div>' +
                    campo('Teléfono fijo', texto('phone', d.phone === d.mobile ? '' : d.phone, 'inputmode="tel" placeholder="Opcional"')) +
                    campo('Correo', texto('email', d.email, 'placeholder="correo@ejemplo.com"'), true, true);
                var elegido = !!d.distrito_id;
                var ubicacion = campo('Dirección', texto('street', d.street, 'placeholder="Av., calle o jirón, número, Mz/Lt, urbanización"'), true, true) +
                    campo('Referencia', texto('street2', d.street2, 'placeholder="Cerca de…, frente a…"'), true, true) +
                    '<div class="adt_fcrm__campo is-ancho adt_fcon__combo' + (elegido ? ' is-elegido' : '') + '" data-ref="combo" data-req="1"><label for="adt_fcon_distrito">Distrito <i class="adt_fcon__req" title="Obligatorio">*</i></label>' +
                        '<input type="hidden" name="l10n_pe_district" value="' + (d.distrito_id || '') + '"/>' +
                        '<div class="adt_fcon__caja"><span class="adt_fcon__lupa">' + svg('buscar') + '</span><span class="adt_fcon__ok">' + svg('check', 16, 2.6) + '</span>' +
                            '<input class="adt_fcrm__input" type="text" id="adt_fcon_distrito" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="adt_fcon_distritos" ' +
                                'data-ref="distrito" value="' + esc(d.distrito_nombre || '') + '" placeholder="Buscar distrito…"/>' +
                            '<button type="button" class="adt_fcon__quitar" data-action="quitar-distrito" title="Quitar el distrito" aria-label="Quitar el distrito">' + svg('cerrar', 15, 2.4) + '</button>' +
                            '<span class="adt_fcon__flecha">' + svg('abajo') + '</span></div>' +
                        '<div class="adt_fcon__opciones" id="adt_fcon_distritos" role="listbox" data-ref="distritos"></div>' +
                        '<small class="adt_fcon__ayuda">Escribe el nombre o el ubigeo y elige el distrito de la lista.</small><small class="adt_fcon__error"></small></div>';
                var cuerpo;
                if (m.empresa) {
                    cuerpo = campo('RUC', texto('document_number', d.document_number, nuevo ? 'readonly' : ''), false, true) +
                        campo('Razón social', texto('name', d.name || (nuevo ? '' : d.nombre)), true, true) + contacto + ubicacion;
                } else {
                    cuerpo = campo('Documento de identidad', texto('document_number', d.document_number, nuevo ? 'readonly' : fijo.trim()), false, true) +
                        campo('Nacionalidad', sel('nationality', c.nacionalidades, 'Elegir…', m.dni ? ' disabled' : ''), false, true) +
                        campo('Nombres', texto('nombre_completo', d.nombre_completo, fijo), false, true) +
                        campo('Apellido paterno', texto('apellido_paterno', d.apellido_paterno, fijo), false, true) +
                        campo('Apellido materno', texto('apellido_materno', d.apellido_materno, fijo), false, !!m.dni) +
                        campo('Ocupación', sel('occupation', c.ocupaciones, 'Elegir…'), false, true) + contacto +
                        campo('Estado civil', sel('marital_status', c.estados_civiles, 'Elegir…'), false, true) +
                        campo('Hijos', sel('children_count', c.hijos, 'Elegir…'), false, true) + ubicacion;
                }
                self.modal = {accion: 'form', id: m.id || null, empresa: !!m.empresa};
                self._mostrarPanel(nuevo ? (m.empresa ? 'Nueva empresa' : 'Nuevo contacto') : (d.nombre || 'Contacto'),
                    nuevo ? 'Paso 2 de 2 · Datos' : (m.empresa ? 'Empresa' : 'Persona'),
                    (m.aviso ? '<p class="adt_fcrm__aviso ' + m.aviso[1] + '">' + esc(m.aviso[0]) + '</p>' : '') + '<div class="adt_fcrm__form">' + cuerpo + '</div>',
                    '<button type="button" class="adt_fcrm__btn is-primary" data-action="guardar">' + (nuevo ? 'Crear contacto' : 'Guardar cambios') + '</button>');
                self._validar();
                if (nuevo) {
                    self._ref('drawer').find('input:not([readonly]):not([disabled]):not([type="hidden"]), select:not([disabled])').filter(function () { return !this.value; }).first().trigger('focus');
                }
            });
        },

        // ------------------------------------------------------------ obligatorios y errores

        /** Campos obligatorios aún vacíos (los bloqueados ya vienen llenos). */
        _pendientes: function () {
            return this._ref('drawer').find('[data-req] [name]:not(:disabled)').filter(function () { return !this.value.trim(); });
        },
        /** El botón principal se activa cuando no queda ningún obligatorio vacío. */
        _validar: function () {
            var n = this._pendientes().length;
            this._ref('drawer').find('[data-action="guardar"], [data-action="continuar"]').prop('disabled', !!n);
            this._ref('pendiente').text(!n ? '' : (this.modal && this.modal.accion === 'paso1' ? 'Escribe el documento para continuar'
                : (n === 1 ? 'Falta 1 campo obligatorio (*)' : 'Faltan ' + n + ' campos obligatorios (*)')));
        },
        _errorCampo: function ($campo, mensaje) {
            $campo.addClass('is-error').find('.adt_fcon__error').html(svg('alerta', 14, 2.2) + '<span>' + esc(mensaje) + '</span>');
            $campo.find('.adt_fcrm__input').attr('aria-invalid', 'true');
        },
        _quitarError: function ($campo) {
            $campo.removeClass('is-error').find('.adt_fcon__error').empty();
            $campo.find('.adt_fcrm__input').removeAttr('aria-invalid');
        },
        /** Cuadro con lo que impide guardar: [{message, partner_id}] o textos. */
        _errorGeneral: function (errores) {
            this._ref('modal-error').html('<div class="adt_fcon__errores" role="alert">' + svg('alerta', 20) + '<div><b>' +
                (errores.length === 1 ? 'Revisa este dato para poder guardar' : 'Revisa estos ' + errores.length + ' datos para poder guardar') + '</b><ul>' +
                errores.map(function (e) {
                    return '<li>' + esc(e.message || e) + (e.partner_id ? ' <button type="button" class="adt_fcrm__link" data-existente="' + e.partner_id + '">Abrir ese contacto</button>' : '') + '</li>';
                }).join('') + '</ul></div></div>');
        },
        _limpiarErrores: function () {
            var self = this;
            this._ref('modal-error').empty();
            this._ref('drawer').find('.adt_fcrm__campo.is-error').each(function () { self._quitarError($(this)); });
        },
        /** Lo que se puede revisar sin ir al servidor; devuelve el mensaje o ''. */
        _revisar: function (el) {
            var v = el.value.trim();
            if (!v) {
                return $(el).closest('[data-req]').length && !el.disabled ? 'Este dato es obligatorio.' : '';
            }
            if (el.name === 'mobile' && v.charAt(0) !== '+' && !/^9\d{8}$/.test(v)) {
                return 'El celular de Perú tiene 9 dígitos y empieza con 9.';
            }
            if (el.name === 'mobile' && v.charAt(0) === '+' && !/^\+\d{7,15}$/.test(v)) {
                return 'Revisa el celular: le faltan o le sobran dígitos.';
            }
            if (el.name === 'email' && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v)) {
                return 'El correo no está completo (ejemplo: nombre@correo.com).';
            }
            return '';
        },
        _onCampo: function (ev) {
            var $campo = $(ev.currentTarget).closest('.adt_fcrm__campo');
            if ($campo.hasClass('is-error')) {
                this._quitarError($campo);
            }
            this._validar();
        },
        _onCampoSalir: function (ev) {
            var mensaje = this._revisar(ev.currentTarget);
            if (mensaje) {
                this._errorCampo($(ev.currentTarget).closest('.adt_fcrm__campo'), mensaje);
            }
        },

        // ------------------------------------------------------------ celular con el país

        _htmlPais: function (p) {
            return bandera(p[0]) + '<span data-codigo="' + p[2] + '">+' + p[2] + '</span>' + svg('abajo', 14);
        },
        /** El valor que se guarda: 9 dígitos si es de Perú, «+código número» si es de otro país. */
        _armarCelular: function () {
            var codigo = this._ref('pais').find('[data-codigo]').attr('data-codigo');
            var numero = String(this._ref('celular').val() || '').replace(/\D/g, '');
            this._ref('tel').find('[name="mobile"]').val(!numero ? '' : (codigo === '51' ? numero : '+' + codigo + numero));
            this._quitarError(this._ref('tel'));
            this._validar();
        },
        _listaPaises: function (abierta) {
            var actual = this._ref('pais').find('img').attr('src');
            this._ref('paises').html(!abierta ? '' : PAISES.map(function (p, i) {
                return '<button type="button" role="option" data-pais="' + i + '" aria-selected="' + (actual.indexOf('/' + p[0] + '.png') !== -1) + '">' + bandera(p[0]) +
                    '<b>' + esc(p[1]) + '</b><i>+' + p[2] + '</i></button>';
            }).join(''));
            this._ref('pais').attr('aria-expanded', abierta ? 'true' : 'false');
            if (abierta) {
                this._ref('paises')[0].scrollIntoView({block: 'nearest'});
            }
        },
        _onPaises: function () {
            this._listaPaises(!this._ref('paises').children().length);
        },
        _onPais: function (ev) {
            var p = PAISES[parseInt(ev.currentTarget.getAttribute('data-pais'), 10)];
            this._ref('pais').html(this._htmlPais(p));
            this._ref('celular').attr('placeholder', p[2] === '51' ? '9XX XXX XXX' : 'Número sin el código').trigger('focus');
            this._listaPaises(false);
            this._armarCelular();
        },
        _onCelularSalir: function () {
            var self = this;
            setTimeout(function () {  // deja pasar el clic sobre un país
                if (self.isDestroyed() || !self._ref('tel').length || self._ref('tel').find(':focus').length) {
                    return;
                }
                self._listaPaises(false);
                var mensaje = self._revisar(self._ref('tel').find('[name="mobile"]')[0]);
                if (mensaje) {
                    self._errorCampo(self._ref('tel'), mensaje);
                }
            }, 180);
        },

        // ------------------------------------------------------------ distrito

        _listaDistritos: function (html) {
            this._ref('distritos').html(html);
            this._ref('distrito').attr('aria-expanded', html ? 'true' : 'false');
            if (html) {  // el distrito es el último campo: la lista no debe quedar bajo el pie
                this._ref('distritos')[0].scrollIntoView({block: 'nearest'});
            }
        },
        _onDistritoFoco: function (ev) {
            if (!this._ref('combo').hasClass('is-elegido')) {
                this._buscarDistritos(ev.currentTarget.value);
            } else {
                ev.currentTarget.select();
            }
        },
        _onDistritoSalir: function () {
            var self = this;
            // Deja pasar el clic sobre una opción antes de cerrar la lista.
            setTimeout(function () {
                if (!self.isDestroyed() && !self._ref('combo').find(':focus').length) {
                    self._listaDistritos('');
                }
            }, 180);
        },
        _onDistrito: function (ev) {
            // Lo escrito ya no es el distrito elegido.
            this._ref('drawer').find('[name="l10n_pe_district"]').val('');
            this._quitarError(this._ref('combo').removeClass('is-elegido'));
            this._validar();
            this._listaDistritos('<span>Buscando…</span>');
            this._distritosDiferido(ev.currentTarget.value);
        },
        _onDistritoTecla: function (ev) {
            var $opciones = this._ref('distritos').find('[data-distrito]');
            if (ev.key === 'ArrowDown' && $opciones.length) {
                ev.preventDefault();
                $opciones.first().trigger('focus');
            } else if (ev.key === 'Enter' && $opciones.length) {
                ev.preventDefault();
                this._elegirDistrito($opciones[0]);
            }
        },
        _onOpcionTecla: function (ev) {
            var destino = ev.key === 'ArrowDown' ? $(ev.currentTarget).next('[data-distrito]') : (ev.key === 'ArrowUp' ? $(ev.currentTarget).prev('[data-distrito]') : null);
            if (destino) {
                ev.preventDefault();
                (destino.length ? destino : this._ref('distrito')).trigger('focus');
            }
        },
        _buscarDistritos: function (termino) {
            var self = this;
            var pedido = this._seqDistrito = (this._seqDistrito || 0) + 1;
            if ((termino || '').trim().length < 2) {
                return this._listaDistritos('<span>' + svg('buscar', 15) + 'Escribe 2 letras o más y aquí aparecerán los distritos para elegir.</span>');
            }
            this._llamar('contactos_distritos', {buscar: termino}).then(function (lista) {
                if (pedido !== self._seqDistrito || !self._ref('combo').find(':focus').length) {
                    return;
                }
                self._listaDistritos(lista.length ? '<small>Elige un distrito</small>' + lista.map(function (o) {
                    var p = o.nombre.split(' - ');
                    return '<button type="button" role="option" data-distrito="' + o.id + '" data-nombre="' + esc(o.nombre) + '">' + svg('pin', 16) +
                        '<b>' + esc(p[0]) + '</b><i>' + esc(p.slice(1).join(' · ')) + '</i></button>';
                }).join('') : '<span>No hay un distrito con ese nombre. Revisa cómo está escrito.</span>');
            });
        },
        _onElegirDistrito: function (ev) {
            this._elegirDistrito(ev.currentTarget);
        },
        _elegirDistrito: function (opcion) {
            this._ref('drawer').find('[name="l10n_pe_district"]').val(opcion.getAttribute('data-distrito'));
            this._ref('distrito').val(opcion.getAttribute('data-nombre'));
            this._quitarError(this._ref('combo').addClass('is-elegido'));
            this._listaDistritos('');
            this._validar();
        },
        _onQuitarDistrito: function () {
            this._ref('drawer').find('[name="l10n_pe_district"]').val('');
            this._ref('combo').removeClass('is-elegido');
            this._validar();
            this._ref('distrito').val('').trigger('focus');
        },

        // ------------------------------------------------------------ guardar

        _onGuardar: function (ev) {
            var self = this;
            var m = this.modal;
            var btn = ev.currentTarget;
            var $panel = this._ref('drawer');
            var errores = [];
            this._limpiarErrores();
            $panel.find('.adt_fcrm__form [name]:not(:disabled):not([type="hidden"])').each(function () {
                var mensaje = self._revisar(this);
                if (mensaje) {
                    self._errorCampo($(this).closest('.adt_fcrm__campo'), mensaje);
                    errores.push($(this).closest('.adt_fcrm__campo').attr('data-etiqueta') + ': ' + mensaje);
                }
            });
            var celular = this._revisar($panel.find('[name="mobile"]')[0]);
            if (celular) {
                this._errorCampo(this._ref('tel'), celular);
                errores.push('Celular: ' + celular);
            }
            if (this._ref('distrito').val() && !$panel.find('[name="l10n_pe_district"]').val()) {
                this._errorCampo(this._ref('combo'), 'Elige el distrito de la lista que aparece al escribir.');
                errores.push('Distrito: elige uno de la lista que aparece al escribir.');
            }
            if (errores.length) {
                this._errorGeneral(errores);
                return $panel.find('.is-error .adt_fcrm__input').first().trigger('focus');
            }
            var v = {};
            $panel.find('.adt_fcrm__form [name]:not(:disabled)').each(function () {
                v[this.name] = this.value.trim();
            });
            btn.disabled = true;
            this._llamar('contactos_guardar', {valores: v, partner_id: m.id, empresa: m.empresa}).then(function (r) {
                if (r.errores) {
                    r.errores.forEach(function (e) {
                        var $campo = $panel.find('[name="' + e.field + '"]').closest('.adt_fcrm__campo');
                        if ($campo.length) {
                            self._errorCampo($campo, e.message);
                        }
                    });
                    self._errorGeneral(r.errores);
                    self._validar();
                    $panel.find('.is-error .adt_fcrm__input').first().trigger('focus');
                    return;
                }
                self._mostrarExito(m, r.nombre);
                return self._cargar();
            }).guardedCatch(function (err) {
                self._validar();
                self._errorGeneral([mensajeError(err, 'No se pudo guardar el contacto.')]);
            });
        },

        /** Confirmación con el check animado común; al editar se cierra sola. */
        _mostrarExito: function (m, nombre) {
            var self = this;
            var modal = this.modal = {accion: 'exito'};
            this._ref('drawer').find('.adt_fcon__head .adt_fcrm__kicker').text(m.id ? 'Guardado' : 'Registrado');
            this._ref('drawer').find('.adt_fcon__body').addClass('is-exito').html(Exito.html({
                titulo: m.id ? 'Cambios guardados' : (m.empresa ? 'Empresa creada' : 'Contacto creado'), detalle: nombre}));
            this._ref('drawer').find('.adt_fcon__pie').html('<div class="adt_fcrm__pie">' +
                (m.id ? '' : '<button type="button" class="adt_fcrm__btn" data-action="nuevo">Crear otro</button>') +
                '<button type="button" class="adt_fcrm__btn is-primary" data-modal-close>Listo</button></div>').find('.is-primary').trigger('focus');
            if (m.id) {
                setTimeout(function () {
                    if (!self.isDestroyed() && self.modal === modal) {
                        self._cerrarModal();
                    }
                }, 1800);
            }
        },

        // ------------------------------------------------------------ panel lateral

        _mostrarPanel: function (titulo, detalle, cuerpo, boton) {
            this._ref('drawer').addClass('is-open').html('<div class="adt_fcrm__drawer-backdrop"></div>' +
                '<aside class="adt_fcrm__drawer adt_fcon__drawer" role="dialog" aria-modal="true" aria-label="' + esc(titulo) + '">' +
                    '<header class="adt_fcon__head"><div><span class="adt_fcrm__kicker">' + esc(detalle) + '</span><h2 class="adt_fcrm__h2">' + esc(titulo) + '</h2></div>' +
                        '<button type="button" class="adt_fcrm__icon-btn" data-modal-close title="Cerrar" aria-label="Cerrar">' + svg('cerrar', 20) + '</button></header>' +
                    '<div class="adt_fcon__body">' + cuerpo + '</div>' +
                    '<footer class="adt_fcon__pie"><div data-ref="modal-error"></div><div class="adt_fcrm__pie"><span class="adt_fcon__pendiente" data-ref="pendiente" aria-live="polite"></span>' +
                        '<button type="button" class="adt_fcrm__btn" data-modal-close>Cancelar</button>' + boton + '</div></footer></aside>');
            $('body').addClass('adt_fcrm--lock');
            this._ref('drawer').find('.adt_fcon__body').find('input:not([type="hidden"]), select').first().trigger('focus');
        },
        _cerrarModal: function () {
            this.modal = null;
            this._ref('drawer').removeClass('is-open').empty();
            $('body').removeClass('adt_fcrm--lock');
        },
        _onTecla: function (ev) {
            if (ev.key === 'Escape' && this._ref('drawer').hasClass('is-open')) {
                this._cerrarModal();
            }
        },
    });

    function htmlEstado(i) {
        if (i.empresa) {
            return '<span class="adt_fcrm__pill">Empresa</span>';
        }
        if (!i.cliente) {
            return '<span class="adt_fcrm__pill">Sin datos de cliente</span>';
        }
        if (i.faltantes.length) {
            return '<span class="adt_fcrm__pill is-crit" title="Falta: ' + esc(i.faltantes.join(', ')) + '">' + (i.faltantes.length === 1 ? 'Falta 1 dato' : 'Faltan ' + i.faltantes.length + ' datos') + '</span>';
        }
        return i.verificado ? '<span class="adt_fcrm__pill is-ok">Completo y verificado</span>' : '<span class="adt_fcrm__pill is-warn">Documento sin verificar</span>';
    }

    core.action_registry.add('adt_flota_360_contactos', Contactos);
    return Contactos;
});
