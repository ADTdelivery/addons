/* Expedientes web: las mismas pantallas de la app de ventas (sell/presentation/flujo), sobre la
 * misma API (/adt_expedientes/mobile/..., /adt/v1/clientes/...). JS sin dependencias. */
(function () {
    'use strict';

    var root = document.getElementById('app');
    var USER = { id: Number(root.dataset.userId), name: root.dataset.userName || '' };
    var BASE = '/adt_expedientes/static/src/webapp/';
    var RUTA = '/adt/expedientes';
    var TACTIL = window.matchMedia && window.matchMedia('(pointer: coarse)').matches;
    /** Escritorio: expediente a dos paneles, rejillas y diálogos centrados (ver app.css). */
    var ANCHO = window.matchMedia('(min-width: 900px)');

    // ───────────────────────── DOM ─────────────────────────

    function add(el, kids) {
        for (var i = 0; i < kids.length; i++) {
            var k = kids[i];
            if (k == null || k === false) continue;
            if (Array.isArray(k)) add(el, k);
            else el.appendChild(k.nodeType ? k : document.createTextNode(String(k)));
        }
    }

    function h(tag, attrs) {
        var el = document.createElement(tag);
        if (attrs) {
            Object.keys(attrs).forEach(function (k) {
                var v = attrs[k];
                if (v == null || v === false) return;
                if (k === 'class') el.className = v;
                else if (k === 'style') el.style.cssText = v;
                else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
                else el.setAttribute(k, v === true ? '' : v);
            });
        }
        add(el, Array.prototype.slice.call(arguments, 2));
        return el;
    }

    function boton(attrs) {
        attrs = attrs || {};
        attrs.type = 'button';
        return h.apply(null, ['button', attrs].concat(Array.prototype.slice.call(arguments, 1)));
    }

    // ───────────────────────── Íconos (mismos trazos que AdtIcons.kt) ─────────────────────────

    function circ(cx, cy, r) { return 'M' + (cx - r) + ' ' + cy + 'a' + r + ' ' + r + ' 0 1 0 ' + (2 * r) + ' 0a' + r + ' ' + r + ' 0 1 0 ' + (-2 * r) + ' 0z'; }
    function rect(x, y, w, hh, r) {
        return 'M' + (x + r) + ' ' + y + 'h' + (w - 2 * r) + 'a' + r + ' ' + r + ' 0 0 1 ' + r + ' ' + r + 'v' + (hh - 2 * r) +
            'a' + r + ' ' + r + ' 0 0 1 ' + (-r) + ' ' + r + 'h' + (-(w - 2 * r)) + 'a' + r + ' ' + r + ' 0 0 1 ' + (-r) + ' ' + (-r) +
            'v' + (-(hh - 2 * r)) + 'a' + r + ' ' + r + ' 0 0 1 ' + r + ' ' + (-r) + 'z';
    }
    var GLYPHS = {
        Search: [circ(11, 11, 6.5), 'M16 16l4.5 4.5'],
        Plus: ['M12 5v14M5 12h14'],
        ChevronRight: ['M9 5l7 7-7 7'],
        ChevronLeft: ['M15 5l-7 7 7 7'],
        ChevronDown: ['M6 9l6 6 6-6'],
        Check: ['M5 12.5l4.5 4.5L19 7.5'],
        Close: ['M6 6l12 12M18 6L6 18'],
        Doc: ['M6 3h9l4 4v14H6zM9 12h7M9 16h7'],
        Repeat: ['M4 12a8 8 0 0 1 13.7-5.6L20 8M20 4v4h-4M20 12a8 8 0 0 1-13.7 5.6L4 16M4 20v-4h4'],
        Retry: ['M20 12a8 8 0 1 1-2.3-5.7L20 8M20 4v4h-4'],
        RotateRight: ['M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8', 'M21 3v5h-5'],
        Crop: ['M6 2v14a2 2 0 0 0 2 2h14', 'M18 22V8a2 2 0 0 0-2-2H2'],
        Camera: ['M4 8h3l2-3h6l2 3h3v11H4z', circ(12, 13, 3.5)],
        Gallery: [rect(3, 4, 18, 16, 3), circ(9, 10, 1.8), 'M4 18l5-5 4 4 3-3 4 4'],
        Logout: ['M14 4h4a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-4M10 16l-4-4 4-4M6 12h10'],
        AlertCircle: [circ(12, 12, 9), 'M12 7.5v5.5M12 16.5v.01'],
        Clock: [circ(12, 12, 9), 'M12 7v5l3 2'],
        Trash: ['M5 7h14M10 7V5h4v2M7 7l1 13h8l1-13'],
        WifiOff: ['M2 8.5a15 15 0 0 1 20 0M5.5 12a10 10 0 0 1 13 0M9 15.5a5 5 0 0 1 6 0M12 19h.01M3 3l18 18'],
        CloudAlert: ['M7 18a4.5 4.5 0 0 1-.5-9A6 6 0 0 1 18 8a4 4 0 0 1-1 10z', 'M12 11v3M12 16.5v.01'],
        Spinner: ['M12 3a9 9 0 1 0 9 9']
    };

    function icon(name, size, color, stroke, cls) {
        var t = document.createElement('template');
        t.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="' + size + '" height="' + size +
            '" fill="none" stroke="' + (color || 'currentColor') + '" stroke-width="' + (stroke || 2) +
            '" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"' + (cls ? ' class="' + cls + '"' : '') + '>' +
            GLYPHS[name].map(function (d) { return '<path d="' + d + '"/>'; }).join('') + '</svg>';
        return t.content.firstChild;
    }
    function spinner(size, color) { return icon('Spinner', size || 22, color, 3, 'giro'); }

    // ───────────────────────── Textos y fechas ─────────────────────────

    function normalizar(s) { return String(s || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]+/g, ''); }
    function cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : ''; }
    function primerNombre(n) { return cap(String(n || '').trim().split(/\s+/)[0].toLowerCase()); }
    function iniciales(n) {
        var p = String(n || '').trim().split(/\s+/).filter(Boolean);
        var a = p[0] ? p[0][0] : '';
        var b = p.length >= 3 ? p[p.length - 2][0] : (p[1] ? p[1][0] : '');
        return (a + b).toUpperCase();
    }
    function fecha(s) {
        var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || '');
        return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null;
    }
    var MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
    function fechaCorta(s) { var d = fecha(s); return d ? d.getDate() + ' ' + MESES[d.getMonth()] : (s || ''); }
    function fechaLarga(s) { var d = fecha(s); return d ? fechaCorta(s) + ' ' + d.getFullYear() : (s || ''); }
    function fechaRelativa(s) {
        var d = fecha(s);
        if (!d) return s || '';
        var hoy = new Date(); hoy.setHours(0, 0, 0, 0);
        var dif = Math.round((hoy - d) / 86400000);
        return dif === 0 ? 'Hoy' : dif === 1 ? 'Ayer' : fechaCorta(s);
    }
    function hoyLargo() {
        var t = new Intl.DateTimeFormat('es-PE', { weekday: 'long', day: 'numeric', month: 'long' }).format(new Date());
        return cap(t.replace(',', ''));
    }
    function soles(n) { return 'S/ ' + Math.round(n).toLocaleString('en-US'); }
    function codigo(id) { return 'OD-' + String(id).padStart(4, '0'); }
    function titulo(s) {
        s = String(s || '');
        if (/[a-záéíóúñ]/.test(s)) return s;
        var menores = ['de', 'del', 'la', 'las', 'los', 'el', 'y'];
        return cap(s.toLowerCase().split(' ').map(function (w) { return menores.indexOf(w) >= 0 ? w : cap(w); }).join(' '));
    }

    // ───────────────────────── API ─────────────────────────

    function ApiError(message, extra) {
        this.message = message || 'No se pudo completar la operación';
        this.campos = {};
        if (extra) Object.assign(this, extra);
    }

    function xhr(path, params, opts) {
        opts = opts || {};
        return new Promise(function (resolve, reject) {
            var x = new XMLHttpRequest();
            x.open('POST', path);
            x.setRequestHeader('Content-Type', 'application/json');
            if (opts.token) x.setRequestHeader('Authorization', 'Bearer ' + opts.token);
            x.timeout = opts.timeout || 120000;
            if (opts.onProgress) {
                x.upload.onprogress = function (e) { if (e.lengthComputable) opts.onProgress(Math.min(0.96, e.loaded / e.total * 0.96)); };
            }
            x.onload = function () {
                var j = null;
                try { j = JSON.parse(x.responseText); } catch (e) { /* no era JSON */ }
                if (j) resolve(j);
                else if (x.status === 413) reject(new ApiError('La foto pesa demasiado'));
                else reject(new ApiError('El servidor respondió ' + x.status));
            };
            x.onerror = x.ontimeout = function () { reject(new ApiError('Sin conexión', { offline: true })); };
            x.send(JSON.stringify({ jsonrpc: '2.0', method: 'call', params: params || {} }));
        });
    }

    function rpcError(j) {
        var e = j.error || {};
        if (e.code === 100) { sesionTerminada(); return new ApiError('Tu sesión terminó', { sesion: true }); }
        return new ApiError((e.data && e.data.message) || e.message || 'Error del servidor');
    }

    /** Rutas de Odoo con la sesión del navegador (token y stock). */
    function sesion(path, params) {
        return xhr(path, params).then(function (j) {
            if (j.error) throw rpcError(j);
            return j.result;
        });
    }

    var K_TOKEN = 'adt_web_token_' + USER.id, K_DEV = 'adt_web_device';
    var pidiendoToken = null;
    function deviceId() {
        var d = sessionStorage.getItem(K_DEV);
        if (!d) {
            d = Array.prototype.map.call(crypto.getRandomValues(new Uint8Array(12)), function (b) { return b.toString(16).padStart(2, '0'); }).join('');
            sessionStorage.setItem(K_DEV, d);
        }
        return d;
    }
    function token(nuevo) {
        var t = !nuevo && sessionStorage.getItem(K_TOKEN);
        if (t) return Promise.resolve(t);
        if (!pidiendoToken) {
            pidiendoToken = sesion(RUTA + '/token', { device_id: deviceId() }).then(function (r) {
                if (!r || !r.success) throw new ApiError((r && r.message) || 'Tu usuario no tiene acceso a esta pantalla');
                sessionStorage.setItem(K_TOKEN, r.data.token);
                return r.data.token;
            }).finally(function () { pidiendoToken = null; });
        }
        return pidiendoToken;
    }

    function errorDe(r) {
        var e = r && r.error, msg, campos = {}, code = r && r.code, extra = {};
        if (e && typeof e === 'object') {
            msg = e.message; code = e.code;
            (e.details || []).forEach(function (d) { if (d.field) campos[d.field] = d.message || ''; });
        } else {
            msg = (r && (code === 401 || code === 403) && r.message) || e || (r && r.message);
        }
        if (r && r.expediente_en_curso) extra.enCurso = r.expediente_en_curso;
        return new ApiError(msg, Object.assign({ campos: campos, code: code }, extra));
    }

    /** La API de la app, con el token móvil de esta pestaña (se renueva con la sesión). */
    function api(path, params, opts) {
        function intento(n) {
            return token(n > 0).then(function (t) {
                return xhr(path, params, { token: t, onProgress: opts && opts.onProgress });
            }).then(function (j) {
                if (j.error) throw rpcError(j);
                var r = j.result;
                if (r && r.success === false && r.code === 401 && n === 0) {
                    sessionStorage.removeItem(K_TOKEN);
                    return intento(1);
                }
                if (!r || r.success === false) throw errorDe(r);
                return r.data;
            });
        }
        return intento(0);
    }

    // ───────────────────────── Capas: sheet, popup, toast ─────────────────────────

    var capas = [];
    function capa(contenido, opts) {
        opts = opts || {};
        var velo = h('div', { class: 'velo' });
        var el = h('div', { class: 'capa', role: 'dialog', 'aria-modal': 'true' }, velo, contenido);
        var antes = document.activeElement;
        document.body.appendChild(el);
        document.body.style.overflow = 'hidden';
        requestAnimationFrame(function () { requestAnimationFrame(function () { el.classList.add('on'); }); });
        var ctl = {
            el: el, cerrable: opts.cerrable !== false, fija: !!opts.fija, cerrada: false,
            cerrar: function () {
                if (ctl.cerrada) return;
                ctl.cerrada = true;
                el.classList.remove('on');
                capas.splice(capas.indexOf(ctl), 1);
                if (!capas.length) document.body.style.overflow = '';
                setTimeout(function () { el.remove(); }, 330);
                if (antes && antes.focus && document.contains(antes)) antes.focus({ preventScroll: true });
                if (opts.onClose) opts.onClose();
            }
        };
        velo.addEventListener('click', function () { if (ctl.cerrable) ctl.cerrar(); });
        capas.push(ctl);
        return ctl;
    }
    document.addEventListener('keydown', function (e) {
        if (e.key !== 'Escape' || !capas.length) return;
        var c = capas[capas.length - 1];
        if (c.cerrable) c.cerrar();
    });
    function cerrarCapas() { capas.slice().forEach(function (c) { if (!c.fija) c.cerrar(); }); }

    function sheet(cls, kids, opts) {
        return capa(h('div', { class: 'sheet ' + (cls || '') }, h('div', { class: 'asa' }), kids), opts);
    }

    var toastEl = null, toastT = 0;
    function toast(msg) {
        if (!toastEl) {
            toastEl = h('div', { class: 'toast', role: 'status' }, h('i', null, icon('Check', 15, '#12142B', 3.6)), h('span', { class: 'clip' }));
            document.body.appendChild(toastEl);
        }
        toastEl.lastChild.textContent = msg;
        requestAnimationFrame(function () { toastEl.classList.add('on'); });
        clearTimeout(toastT);
        toastT = setTimeout(function () { toastEl.classList.remove('on'); }, 3000);
    }

    function confirmar(o) {
        var c = capa(h('div', { class: 'popup' },
            h('div', null, h('h2', null, o.title), h('p', null, o.body)),
            h('div', { class: 'botones' },
                boton({ class: 'no t', onclick: function () { c.cerrar(); } }, o.cancel),
                boton({ class: 'si t', onclick: function () { c.cerrar(); o.onConfirm(); } }, o.ok))));
        return c;
    }

    function sheetMensaje(o) {
        var c = sheet('centro', [
            h('div', { class: 'circulo', style: 'background:' + o.bg }, icon(o.icono, 34, o.fg, 2)),
            h('div', { class: 'col g6' }, h('h2', null, o.title), h('p', null, o.body)),
            h('div', { class: 'col g6', style: 'width:100%;margin-top:6px' }, o.botones(function () { c.cerrar(); }))
        ], { cerrable: o.cerrable, fija: o.fija });
        return c;
    }

    var fallando = false;
    /** E2 · Error que frena el trabajo: sin conexión o el sistema no responde. */
    function fallo(err, reintentar, sistema) {
        if ((err && err.sesion) || fallando) return;
        fallando = true;
        var offline = !navigator.onLine || (err && err.offline);
        var c = sheetMensaje({
            icono: offline ? 'WifiOff' : 'CloudAlert',
            bg: offline ? 'var(--error-soft)' : 'var(--warning-soft)',
            fg: offline ? 'var(--error)' : 'var(--warning-text)',
            title: offline ? 'Sin conexión' : 'No pudimos completar la acción',
            body: offline ? 'Revisa tu internet. Lo que escribiste no se pierde.'
                : ((err && err.message) || ((sistema || 'Odoo') + ' no responde en este momento. Intenta en unos segundos.')),
            botones: function (cerrar) {
                return [
                    reintentar && boton({ class: 'btn h56 t', onclick: function () { cerrar(); reintentar(); } }, icon('Retry', 20, null, 2.4), 'Reintentar'),
                    boton({ class: 'btn-txt t', onclick: cerrar }, 'Cerrar')
                ];
            }
        });
        var cerrarOriginal = c.cerrar;
        c.cerrar = function () { fallando = false; cerrarOriginal(); };
    }

    var sinSesion = false;
    function sesionTerminada() {
        if (sinSesion) return;
        sinSesion = true;
        sessionStorage.removeItem(K_TOKEN);
        sheetMensaje({
            icono: 'Clock', bg: 'var(--primary-soft)', fg: 'var(--primary)', cerrable: false, fija: true,
            title: 'Tu sesión terminó',
            body: 'Por seguridad, vuelve a ingresar. Tus expedientes siguen guardados.',
            botones: function () {
                return boton({ class: 'btn h56 t', onclick: function () {
                    location.href = '/web/login?redirect=' + encodeURIComponent(RUTA + location.hash);
                } }, 'Ingresar de nuevo');
            }
        });
    }

    /** 3a · Selector con buscador. `options` puede ser una promesa (distritos). */
    function elegir(o) {
        var lista = h('div', { class: 'opciones' });
        var input = h('input', { type: 'search', placeholder: 'Buscar', 'aria-label': 'Buscar ' + o.title.toLowerCase(), autocomplete: 'off' });
        var c = sheet('alto', [
            h('div', { class: 'row between' }, h('h2', null, o.title),
                boton({ class: 'cerrar t-l', 'aria-label': 'Cerrar', onclick: function () { c.cerrar(); } }, icon('Close', 22, null, 2.4))),
            o.searchable !== false && h('div', { class: 'buscador' }, icon('Search', 22, 'var(--primary)', 2.4), input),
            lista
        ]);
        var todas = null, filtradas = [], pintadas = 0;
        function mas() {
            var hasta = Math.min(filtradas.length, pintadas + 60);
            for (; pintadas < hasta; pintadas++) (function (op) {
                lista.appendChild(boton({ class: 'opcion t-s', onclick: function () { c.cerrar(); o.onPick(op); } },
                    h('div', { class: 'grow' }, h('b', { class: 'clip' }, op.name), op.where && h('small', { class: 'clip' }, op.where)),
                    op.id === o.selectedId && h('span', { class: 'sel' }, icon('Check', 15, '#fff', 3.4))));
            })(filtradas[pintadas]);
        }
        function pinta() {
            lista.replaceChildren();
            if (!todas) {
                for (var i = 0; i < 6; i++) {
                    lista.appendChild(h('div', { class: 'opcion', style: 'flex-direction:column;align-items:flex-start;justify-content:center;gap:8px' },
                        h('div', { class: 'sk', style: 'width:60%;height:14px' }), h('div', { class: 'sk', style: 'width:35%;height:10px' })));
                }
                return;
            }
            var q = normalizar(input.value.trim());
            filtradas = q ? todas.filter(function (op) { return normalizar(op.name + ' ' + (op.where || '')).indexOf(q) >= 0; }) : todas;
            pintadas = 0;
            if (!filtradas.length) lista.appendChild(h('div', { class: 'vacio' }, 'Sin resultados'));
            else mas();
            lista.scrollTop = 0;
        }
        lista.addEventListener('scroll', function () { if (lista.scrollTop + lista.clientHeight > lista.scrollHeight - 200) mas(); });
        input.addEventListener('input', pinta);
        pinta();
        Promise.resolve(o.options).then(function (ops) { todas = ops || []; pinta(); }, function () { todas = []; pinta(); });
        if (o.searchable !== false && !TACTIL) setTimeout(function () { input.focus(); }, 340);
        return c;
    }

    function visor(tituloTxt, src) {
        var el = h('div', { class: 'visor', role: 'dialog', 'aria-modal': 'true' },
            h('header', null, h('span', { class: 'clip' }, tituloTxt),
                boton({ class: 'cerrar t-l', style: 'margin:0', 'aria-label': 'Cerrar', onclick: cerrar }, icon('Close', 24, '#fff', 2.4))),
            h('div', { class: 'img', onclick: function (e) { if (e.target === e.currentTarget) cerrar(); } }, h('img', { src: src, alt: tituloTxt })));
        function tecla(e) { if (e.key === 'Escape') { e.stopPropagation(); cerrar(); } }
        function cerrar() { el.remove(); document.removeEventListener('keydown', tecla, true); }
        document.addEventListener('keydown', tecla, true);
        document.body.appendChild(el);
    }

    // ───────────────────────── Componentes ─────────────────────────

    function btnPrimario(texto, onClick, o) {
        o = o || {};
        var b = boton({ class: 'btn t ' + (o.cls || ''), onclick: function () { if (!b.disabled) onClick(); } });
        var cargando = false;
        function pinta() {
            b.classList.toggle('cargando', cargando);
            b.replaceChildren();
            if (cargando) add(b, [spinner(22), o.loadingText || texto]);
            else add(b, [o.icono && icon(o.icono, o.iconoSize || 22, null, o.iconoStroke || 2.6), texto]);
        }
        var habilitado = o.enabled !== false;
        function estado() { b.disabled = cargando || !habilitado; }
        pinta(); estado();
        return {
            el: b,
            cargando: function (v) { cargando = !!v; pinta(); estado(); },
            habilitar: function (v) { habilitado = !!v; estado(); },
            texto: function (t) { texto = t; pinta(); }
        };
    }

    function etiqueta(texto, opcional) { return h('div', { class: 'etq' }, h('span', null, texto), opcional && h('small', null, 'Opcional')); }

    function ponerError(el, errEl, m) {
        el.classList.toggle('err', m != null && m !== '');
        var visible = !!(m && m.trim());
        errEl.classList.toggle('hidden', !visible);
        errEl.replaceChildren();
        if (visible) add(errEl, [icon('AlertCircle', 16, null, 2.4), h('span', null, m)]);
    }

    function campoTexto(o) {
        var input = h('input', {
            type: o.type || 'text', inputmode: o.inputmode, placeholder: o.placeholder || '', maxlength: o.max,
            autocomplete: 'off', autocapitalize: o.mayus ? 'characters' : null, 'aria-label': o.label, enterkeyhint: 'next'
        });
        input.value = o.value || '';
        var err = h('div', { class: 'error hidden', role: 'alert' });
        var el = h('div', { class: 'campo' }, o.label && etiqueta(o.label, o.optional),
            h('div', { class: 'caja' }, input, h('span', { class: 'ok-ico' }, icon('Check', 22, 'var(--success)', 2.8))), err);
        input.addEventListener('input', function () {
            if (o.transformar) {
                var v = o.transformar(input.value);
                if (v !== input.value) input.value = v;
            }
            if (o.onInput) o.onInput(input.value);
        });
        input.addEventListener('blur', function () { if (o.onBlur) o.onBlur(); });
        return {
            el: el, input: input,
            error: function (m) { ponerError(el, err, m); },
            valido: function (v) { el.classList.toggle('ok', !!v); }
        };
    }

    function campoSelect(o) {
        var v = h('span', { class: 'v clip' }), sec = h('span', { class: 'sec' });
        var err = h('div', { class: 'error hidden', role: 'alert' });
        var caja = boton({ class: 'caja sel t-s', onclick: function () { o.onClick(); } }, v, sec, icon('ChevronDown', 22, 'var(--ink2)', 2.2));
        var el = h('div', { class: 'campo' }, etiqueta(o.label), caja, err);
        function set(valor, secundario) {
            v.textContent = valor || o.placeholder || 'Elegir';
            v.classList.toggle('ph', !valor);
            sec.textContent = valor && secundario ? secundario : '';
        }
        set(o.value, o.secondary);
        return { el: el, set: set, error: function (m) { ponerError(el, err, m); } };
    }

    function grupoChips(label, opciones, valor, onPick) {
        var cont = h('div', { class: 'chips', role: 'radiogroup', 'aria-label': label });
        function pinta() {
            cont.replaceChildren();
            opciones.forEach(function (o) {
                cont.appendChild(boton({ class: 'chip t' + (o[0] === valor ? ' on' : ''), role: 'radio', 'aria-checked': o[0] === valor ? 'true' : 'false',
                    onclick: function () { valor = onPick(o[0], valor); pinta(); } }, o[1]));
            });
        }
        pinta();
        return { el: h('div', { class: 'col g8' }, etiqueta(label), cont), set: function (v) { valor = v; pinta(); } };
    }

    // ── Teléfono con código de país (Telefono en AdtTelefonoTiempo.kt) ──
    var PAISES = [
        ['PE', 'Perú', '51', '🇵🇪'], ['VE', 'Venezuela', '58', '🇻🇪'], ['CO', 'Colombia', '57', '🇨🇴'], ['EC', 'Ecuador', '593', '🇪🇨'],
        ['BO', 'Bolivia', '591', '🇧🇴'], ['CL', 'Chile', '56', '🇨🇱'], ['AR', 'Argentina', '54', '🇦🇷'], ['BR', 'Brasil', '55', '🇧🇷'],
        ['PY', 'Paraguay', '595', '🇵🇾'], ['UY', 'Uruguay', '598', '🇺🇾'], ['MX', 'México', '52', '🇲🇽'], ['PA', 'Panamá', '507', '🇵🇦'],
        ['CR', 'Costa Rica', '506', '🇨🇷'], ['CU', 'Cuba', '53', '🇨🇺'], ['HT', 'Haití', '509', '🇭🇹'], ['DO', 'República Dominicana', '1', '🇩🇴'],
        ['US', 'Estados Unidos / Canadá', '1', '🇺🇸'], ['ES', 'España', '34', '🇪🇸'], ['IT', 'Italia', '39', '🇮🇹'], ['CN', 'China', '86', '🇨🇳'],
        ['JP', 'Japón', '81', '🇯🇵'], ['KR', 'Corea del Sur', '82', '🇰🇷']
    ].map(function (p) { return { iso: p[0], nombre: p[1], codigo: p[2], bandera: p[3] }; });
    var PERU = PAISES[0];
    var Tel = {
        separar: function (valor, elegido) {
            var v = String(valor || '').trim(), d = v.replace(/\D/g, '');
            if (v[0] !== '+') return [PERU, d];
            if (elegido && d.indexOf(elegido.codigo) === 0) return [elegido, d.slice(elegido.codigo.length)];
            var p = null;
            PAISES.forEach(function (x) { if (d.indexOf(x.codigo) === 0 && (!p || x.codigo.length > p.codigo.length)) p = x; });
            return p ? [p, d.slice(p.codigo.length)] : [PERU, d];
        },
        unir: function (p, n) { n = String(n).replace(/\D/g, ''); return p === PERU || !n ? n : '+' + p.codigo + n; },
        max: function (p) { return p === PERU ? 9 : 15 - p.codigo.length; },
        errorCelular: function (valor, obligatorio) {
            var s = Tel.separar(valor), p = s[0], n = s[1];
            if (!n) return obligatorio === false ? null : 'Ingresa el celular';
            if (p !== PERU) return n.length < 6 ? 'Revisa el número' : null;
            if (n[0] !== '9') return 'El celular empieza con 9';
            return n.length !== 9 ? 'El celular tiene 9 dígitos' : null;
        },
        errorFijo: function (valor) {
            var s = Tel.separar(valor), p = s[0], n = s[1];
            if (!n) return null;
            if (p !== PERU) return n.length < 6 ? 'Revisa el número' : null;
            return n.length < 6 ? 'Revisa el teléfono' : null;
        },
        agrupar: function (d) { return d.replace(/(\d{3})(?=\d)/g, '$1 '); },
        mostrar: function (valor) { var s = Tel.separar(valor); return (s[0] === PERU ? '' : '+' + s[0].codigo + ' ') + Tel.agrupar(s[1]); }
    };

    function campoTelefono(o) {
        var s = Tel.separar(o.value), pais = s[0], numero = s[1];
        var input = h('input', { type: 'tel', inputmode: 'numeric', autocomplete: 'off', 'aria-label': o.label });
        var bPais = boton({ class: 'pais t', onclick: function () {
            elegir({
                title: 'País del número', selectedId: pais.iso,
                options: PAISES.map(function (p) { return { id: p.iso, name: p.bandera + '  ' + p.nombre, where: '+' + p.codigo }; }),
                onPick: function (op) {
                    pais = PAISES.filter(function (p) { return p.iso === op.id; })[0];
                    numero = numero.slice(0, Tel.max(pais));
                    pinta(); o.onChange(Tel.unir(pais, numero));
                }
            });
        } });
        var err = h('div', { class: 'error hidden', role: 'alert' });
        var el = h('div', { class: 'campo' }, etiqueta(o.label, o.optional),
            h('div', { class: 'tel' }, bPais, h('div', { class: 'caja' }, input, h('span', { class: 'ok-ico' }, icon('Check', 22, 'var(--success)', 2.8)))), err);
        function pinta() {
            bPais.replaceChildren();
            add(bPais, [h('b', null, pais.bandera), '+' + pais.codigo, icon('ChevronDown', 18, 'var(--ink2)', 2.2)]);
            bPais.setAttribute('aria-label', 'Código de país ' + pais.nombre + ' +' + pais.codigo + '. Toca para cambiar');
            input.placeholder = pais !== PERU ? 'Número' : (o.fijo ? '01 000 0000' : '9 dígitos');
            input.value = Tel.agrupar(numero);
        }
        input.addEventListener('input', function () {
            var antes = input.value.slice(0, input.selectionStart).replace(/\D/g, '').length;
            numero = input.value.replace(/\D/g, '').slice(0, Tel.max(pais));
            input.value = Tel.agrupar(numero);
            var i = 0, c = 0;
            while (c < antes && i < input.value.length) { if (/\d/.test(input.value[i])) c++; i++; }
            try { input.setSelectionRange(i, i); } catch (e) { /* tipo sin selección */ }
            o.onChange(Tel.unir(pais, numero));
        });
        input.addEventListener('blur', function () { if (o.onBlur) o.onBlur(); });
        pinta();
        return { el: el, input: input, error: function (m) { ponerError(el, err, m); }, valido: function (v) { el.classList.toggle('ok', !!v); } };
    }

    var TIEMPOS = (function () {
        var l = ['Menos de 1 mes'], i;
        for (i = 1; i <= 11; i++) l.push(i === 1 ? '1 mes' : i + ' meses');
        for (i = 1; i <= 10; i++) l.push(i === 1 ? '1 año' : i + ' años');
        l.push('Más de 10 años');
        return l;
    })();
    function campoTiempo(label, valor, onChange) {
        var c = campoSelect({
            label: label, value: valor, placeholder: 'Elegir meses o años',
            onClick: function () {
                elegir({
                    title: label, searchable: false, selectedId: valor,
                    options: TIEMPOS.map(function (t) { return { id: t, name: t }; }),
                    onPick: function (op) { valor = op.id; c.set(valor); onChange(valor); }
                });
            }
        });
        return c;
    }

    function segmentos(colores, gap) {
        return h('div', { class: 'segs', style: 'gap:' + gap + 'px' }, colores.map(function (c) { return h('i', { style: 'background:' + c }); }));
    }
    function pill(texto, bg, fg, cls, ico) {
        return h('span', { class: 'pill ' + (cls || ''), style: 'background:' + bg + ';color:' + fg }, ico && icon(ico, 13, null, 3.6), texto);
    }
    function sk(estilo) { return h('div', { class: 'sk', style: estilo }); }
    function atrasBtn(onClick, label) {
        return boton({ class: 'back t-l', 'aria-label': label || 'Volver', onclick: onClick }, icon('ChevronLeft', 24, null, 2.2));
    }
    function aviso(tituloTxt, detalle) {
        return h('div', { class: 'aviso' }, icon('AlertCircle', 22, 'var(--warning-text)', 2.2), h('div', null, h('b', null, tituloTxt), h('span', null, detalle)));
    }

    // ───────────────────────── Datos: expedientes ─────────────────────────

    var MOTOS = [
        { id: 1, model: 'Deluxe', nombre: 'Deluxe 200', code: 'moto_deluxe_200', price: 9749, img: 'deluxe.jpg' },
        { id: 2, model: 'Duramax', nombre: 'Duramax 225', code: 'moto_duramax_225', price: 10749, img: 'duramax.jpg' }
    ];
    function motoDe(code) { return MOTOS.filter(function (m) { return m.code === code; })[0]; }

    function doc(d) { return { present: !!(d && d.present), state: (d && d.state) || null, obs: (d && d.obs) || '' }; }
    function val(d) { var v = d && d.value; return v == null || v === false ? '' : String(v); }

    /** Resumen de Odoo → expediente plano. `f` = fotos por nombre de campo. */
    function mapear(d) {
        var m = d.meta || {}, c = m.cliente || {}, idn = d.identity || {}, ing = d.ingresos || {}, viv = d.vivienda || {};
        var ref = d.referencias || {}, ben = d.beneficiario || {}, adi = d.documentos_adicionales || {}, sen = d.sentinel || {};
        var tipoDoc = idn.dni_frente ? 'dni' : idn.ce_frente ? 'ce' : null;
        var mototaxi = 'foto_moto' in ing;
        var e = {
            id: m.expediente_id, state: m.state || '', fecha: m.fecha || '', motivoRechazo: m.motivo_rechazo || '',
            vehiculo: m.vehiculo || (ing.vehiculo && ing.vehiculo.value) || '',
            cliente: {
                id: c.id, name: c.nombre_completo || '', doc: c.numero_documento || '', mobile: c.mobile || '',
                street: c.direccion_domicilio || '', occupation: c.ocupacion || ''
            },
            tipoDoc: tipoDoc, identidadPendiente: idn.pendiente || '', mototaxi: mototaxi,
            licenciaReversoObligatorio: !!d.licencia_reverso_obligatorio,
            f: {
                foto_licencia: doc(d.licencia), foto_licencia_reverso: doc(d.licencia_reverso), foto_recibo: doc(d.recibo),
                foto_sentinel_1: doc(sen.sentinel_1), foto_sentinel_2: doc(sen.sentinel_2),
                foto_ubicacion_actual: doc(viv.foto_ubicacion_actual), foto_fachada_domicilio: doc(viv.foto_fachada_domicilio),
                foto_contrato_alquiler: doc(viv.foto_contrato_alquiler),
                foto_beneficiario_documento: doc(ben.foto_documento),
                archivo_filtro_licencia: doc(adi.filtro_licencia), archivo_no_adeudo: doc(adi.no_adeudo)
            },
            v: {
                tipo_vivienda: val(viv.tipo_vivienda).toLowerCase(), tiempo_viviendo: val(viv.tiempo_viviendo),
                propietario_contacto: val(viv.propietario_contacto),
                beneficiario_celular: val(ben.celular), beneficiario_parentesco: val(ben.parentesco),
                beneficiario_parentesco_label: (ben.parentesco && ben.parentesco.label) || ''
            },
            refs: [1, 2, 3, 4].map(function (n) {
                var r = ref['ref_' + n] || {};
                return { n: n, name: r.name || '', phone: r.phone || '', vinculo: r.vinculo || '' };
            })
        };
        if (tipoDoc) {
            e.f['foto_' + tipoDoc + '_frente'] = doc(idn[tipoDoc + '_frente']);
            e.f['foto_' + tipoDoc + '_reverso'] = doc(idn[tipoDoc + '_reverso']);
        }
        if (mototaxi) {
            e.f.foto_moto = doc(ing.foto_moto); e.f.foto_soat = doc(ing.foto_soat);
            e.f.foto_tarjeta_propiedad_frente = doc(ing.foto_tarjeta_frente);
            e.f.foto_tarjeta_propiedad_reverso = doc(ing.foto_tarjeta_reverso);
            ['ganancia_diaria_mensual', 'tiempo_trabajando', 'moto_empresa', 'moto_propiedad'].forEach(function (k) { e.v[k] = val(ing[k]); });
        } else {
            ['foto_lugar_trabajo', 'foto_lugar_negocio', 'foto_boletas', 'foto_estado_cuenta'].forEach(function (k) { e.f[k] = doc(ing[k]); });
            ['ganancia_diaria_mensual_no', 'tiempo_trabajando_no'].forEach(function (k) { e.v[k] = val(ing[k]); });
        }
        var mt = motoDe(e.vehiculo);
        e.moto = mt ? mt.nombre : cap(e.vehiculo.replace('moto_', '').replace(/_/g, ' '));
        e.precio = mt ? soles(mt.price) : '';
        // Una foto recién subida cuenta aunque este resumen se haya pedido antes de guardarse.
        Object.keys(e.f).forEach(function (k) { if (Subidas.hecha(e.id + '|' + k)) e.f[k].present = true; });
        return e;
    }

    var Datos = {
        lista: null, porId: {}, pidiendo: null, oyentes: [],
        cargar: function () {
            if (!Datos.pidiendo) {
                Datos.pidiendo = api('/adt_expedientes/mobile/expediente/summary_by_asesora', { asesora_id: USER.id }).then(function (data) {
                    Subidas.limpiarHechas();
                    Datos.lista = (data || []).map(mapear);
                    Datos.porId = {};
                    Datos.lista.forEach(function (e) { Datos.porId[e.id] = e; });
                    Datos.oyentes.slice().forEach(function (f) { f(); });
                    return Datos.lista;
                }).finally(function () { Datos.pidiendo = null; });
            }
            return Datos.pidiendo;
        },
        exp: function (id) { return Datos.porId[id] || null; },
        actualizar: function (id, vals, opts) { return api('/adt_expedientes/mobile/expediente/update', { expediente_id: id, vals: vals }, opts); }
    };

    // ── Requisitos (Requisitos.kt) ──
    function req(id, tituloTxt, sub, partes, opcional) {
        var hechas = partes.filter(function (p) { return p[1]; }).length, total = partes.length;
        var falta = partes.filter(function (p) { return !p[1]; })[0];
        var estado = hechas >= total ? 'completo' : opcional ? 'opcional' : hechas > 0 ? 'parcial' : 'pendiente';
        return {
            id: id, titulo: tituloTxt, sub: sub, estado: estado, obligatorio: !opcional, falta: falta ? falta[0] : null,
            etiqueta: estado === 'completo' ? 'Completo' : estado === 'parcial' ? hechas + ' de ' + total : estado === 'opcional' ? 'Opcional' : 'Pendiente'
        };
    }
    function porCompletar(s) { return s === 'incompleto_expediente' || s === 'incompleto_fase_final' || s === 'incompleto'; }
    function aprobado(s) { return s === 'completo' || s === 'aprobado_sin_desembolso'; }
    function estadoEtq(s) { return porCompletar(s) ? 'Por completar' : s === 'por_revisar' ? 'En revisión' : aprobado(s) ? 'Aprobado' : 'Rechazado'; }
    function estadoColor(s) {
        return porCompletar(s) ? ['var(--warning-soft)', 'var(--warning-text)'] : s === 'por_revisar' ? ['var(--primary-soft)', 'var(--primary)']
            : aprobado(s) ? ['var(--success-soft)', 'var(--success-text)'] : ['var(--error-soft)', 'var(--error)'];
    }

    function requisitosDe(e) {
        function p(k) { return !!(e.f[k] && e.f[k].present); }
        var alquilada = e.v.tipo_vivienda === 'alquilada';
        var D = e.tipoDoc === 'ce' ? 'CE' : 'DNI', t = e.tipoDoc || 'dni';
        var lic = [['Licencia frente', p('foto_licencia')]];
        if (e.licenciaReversoObligatorio) lic.push(['Licencia reverso', p('foto_licencia_reverso')]);
        var viv = [['Tipo de vivienda', !!e.v.tipo_vivienda], ['Tiempo viviendo', !!e.v.tiempo_viviendo],
            ['Ubicación actual', p('foto_ubicacion_actual')], ['Fachada', p('foto_fachada_domicilio')]];
        if (alquilada) viv.push(['Contrato de alquiler', p('foto_contrato_alquiler')], ['Contacto del dueño', !!e.v.propietario_contacto]);
        var l = [
            req('datos', 'Datos generales', 'Información del cliente',
                [['Celular', !!e.cliente.mobile], ['Ocupación', !!e.cliente.occupation], ['Dirección', !!e.cliente.street]]),
            req('identidad', 'Documento de identidad', e.tipoDoc === 'ce' ? 'Carné de extranjería, por ambos lados' : 'DNI por ambos lados',
                [[D + ' frente', p('foto_' + t + '_frente')], [D + ' reverso', p('foto_' + t + '_reverso')]]),
            req('licencia', 'Licencia de conducir', 'Vigente, por ambos lados', lic),
            req('recibo', 'Recibo de luz o agua', 'Últimos 2 meses', [['Recibo', p('foto_recibo')]]),
            req('sentinel', 'Sentinel', 'Score y deudas', [['Sentinel score', p('foto_sentinel_1')], ['Sentinel deudas', p('foto_sentinel_2')]]),
            e.mototaxi
                ? req('ingresos', 'Ingresos y ocupación', 'Moto, SOAT y tarjeta de propiedad',
                    [['Foto de la moto', p('foto_moto')], ['SOAT', p('foto_soat')], ['Tarjeta frente', p('foto_tarjeta_propiedad_frente')], ['Tarjeta reverso', p('foto_tarjeta_propiedad_reverso')]])
                : req('ingresos', 'Ingresos y ocupación', 'Boletas o sustento',
                    [['Lugar de trabajo', p('foto_lugar_trabajo')], ['Lugar de negocio', p('foto_lugar_negocio')], ['Boletas', p('foto_boletas')], ['Estado de cuenta', p('foto_estado_cuenta')]]),
            req('vivienda', 'Domicilio y vivienda', 'Ubicación y fotos', viv),
            req('referencias', 'Referencias', 'Familiares y comerciales', e.refs.map(function (r) { return ['Referencia ' + r.n, !!r.name]; })),
            req('beneficiario', 'Beneficiario', 'Opcional · documento, celular y parentesco',
                [['Documento', p('foto_beneficiario_documento')], ['Celular', !!e.v.beneficiario_celular], ['Parentesco', !!e.v.beneficiario_parentesco]], true),
            req('adicionales', 'Documentos adicionales', 'Opcional · filtro de licencia y no adeudo',
                [['Filtro de licencia', p('archivo_filtro_licencia')], ['Carta de no adeudo', p('archivo_no_adeudo')]], true)
        ];
        if (e.state === 'incompleto_fase_final') {
            l.push({ id: 'entrega', titulo: 'Entrega final', sub: 'Foto de entrega, placa y chasis', estado: 'pendiente', obligatorio: true, falta: 'Entrega final', etiqueta: 'Pendiente' });
        }
        return l;
    }
    function obligatorios(l) { return l.filter(function (r) { return r.obligatorio && r.id !== 'entrega'; }); }
    /** En escritorio el expediente abre directo en lo primero que falta. */
    function primerRequisito(e) {
        var r = requisitosDe(e).filter(function (x) { return x.id !== 'datos' && x.obligatorio && x.estado !== 'completo'; })[0];
        return r ? r.id : 'identidad';
    }
    function todoCompleto(e) { return obligatorios(requisitosDe(e)).every(function (r) { return r.estado === 'completo'; }); }
    /**
     * Estado que ve la vendedora. El expediente nace «por_revisar» en Odoo; mientras le falten
     * requisitos obligatorios sigue siendo trabajo suyo («Por completar»), no «En revisión».
     */
    function estadoDe(e) {
        var s = e.state || 'por_revisar';
        return s === 'por_revisar' && !todoCompleto(e) ? 'incompleto_expediente' : s;
    }

    // ───────────────────────── Subida de fotos (PhotoUploader) ─────────────────────────

    /** Trozo (sx, sy, sw, sh) de una imagen o lienzo, reducido a `max` px de lado mayor, sobre fondo blanco. */
    function aLienzo(src, sx, sy, sw, sh, max) {
        var k = Math.min(1, max / Math.max(sw, sh));
        var c = document.createElement('canvas');
        c.width = Math.max(1, Math.round(sw * k)); c.height = Math.max(1, Math.round(sh * k));
        var ctx = c.getContext('2d');
        ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, c.width, c.height);
        ctx.drawImage(src, sx, sy, sw, sh, 0, 0, c.width, c.height);
        return c;
    }
    function aJpeg(src, sx, sy, sw, sh) { return aLienzo(src, sx, sy, sw, sh, 1600).toDataURL('image/jpeg', 0.85); }

    /** Archivo → JPEG (data URL). Una foto que ya pasó por el recorte llega como data URL y se usa tal cual. */
    function leerImagen(file) {
        if (typeof file === 'string') return Promise.resolve(file);
        function aCanvas(img, w, hh) { return aJpeg(img, 0, 0, w, hh); }
        return new Promise(function (resolve, reject) {
            var url = URL.createObjectURL(file), img = new Image();
            img.onload = function () {
                try { resolve(aCanvas(img, img.naturalWidth, img.naturalHeight)); } catch (e) { reject(e); }
                URL.revokeObjectURL(url);
            };
            img.onerror = function () { URL.revokeObjectURL(url); reject(new Error('No se pudo leer la foto')); };
            img.src = url;
        });
    }

    // ───────────────────────── Recorte de fotos ─────────────────────────

    /**
     * Editor previo a la subida: recortar (arrastrando bordes y esquinas) y girar.
     * Resuelve el JPEG final (data URL) o null si la vendedora cancela.
     */
    function recortar(file, tituloTxt) {
        return new Promise(function (resolve) {
            var url = URL.createObjectURL(file), img = new Image();
            img.onload = function () {
                var base = null;
                try { base = aLienzo(img, 0, 0, img.naturalWidth, img.naturalHeight, 2400); } catch (e) { base = null; }
                URL.revokeObjectURL(url);
                if (base) editorRecorte(base, tituloTxt, resolve); else { toast('No se pudo leer la foto'); resolve(null); }
            };
            img.onerror = function () { URL.revokeObjectURL(url); toast('No se pudo leer la foto'); resolve(null); };
            img.src = url;
        });
    }

    function editorRecorte(base, tituloTxt, resolve) {
        var MODOS = ['n', 's', 'e', 'o', 'no', 'ne', 'so', 'se'], MIN = 56;
        var r = { x0: 0, y0: 0, x1: 1, y1: 1 }, arr = null, cerrado = false;
        var marco = h('div', { class: 'rc-marco' }, MODOS.map(function (m) { return h('i', { class: 'rc-asa ' + m, 'data-m': m }); }));
        var caja = h('div', { class: 'rc-caja' }, base, marco), area = h('div', { class: 'rc-area' }, caja);
        var completa = boton({ class: 'rc-btn t', onclick: function () { r = { x0: 0, y0: 0, x1: 1, y1: 1 }; pintaMarco(); } }, icon('Crop', 20, null, 2.2), 'Foto completa');
        var usar = btnPrimario('Usar foto', function () {
            var sx = Math.round(r.x0 * base.width), sy = Math.round(r.y0 * base.height);
            var sw = Math.max(1, Math.round((r.x1 - r.x0) * base.width)), sh = Math.max(1, Math.round((r.y1 - r.y0) * base.height));
            var salida = null;
            try { salida = aJpeg(base, sx, sy, sw, sh); } catch (e) { salida = null; }
            if (!salida) toast('No se pudo recortar la foto');
            cerrar(salida);
        }, { cls: 'h56', icono: 'Check', iconoStroke: 3 });
        var el = h('div', { class: 'visor recorte', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Recortar ' + tituloTxt },
            h('header', null, h('span', { class: 'clip' }, tituloTxt),
                boton({ class: 'cerrar t-l', style: 'margin:0', 'aria-label': 'Cancelar', onclick: function () { cerrar(null); } }, icon('Close', 24, '#fff', 2.4))),
            h('p', { class: 'rc-ayuda' }, 'Arrastra los bordes para recortar la foto'),
            area,
            h('footer', null,
                boton({ class: 'rc-btn t', onclick: girar }, icon('RotateRight', 20, null, 2.2), 'Girar'),
                completa, usar.el));

        function lim(v, a, b) { return Math.max(a, Math.min(b, v)); }
        function entera() { return r.x0 <= 0 && r.y0 <= 0 && r.x1 >= 1 && r.y1 >= 1; }
        function pintaMarco() {
            marco.style.left = r.x0 * 100 + '%'; marco.style.top = r.y0 * 100 + '%';
            marco.style.width = (r.x1 - r.x0) * 100 + '%'; marco.style.height = (r.y1 - r.y0) * 100 + '%';
            completa.disabled = entera();
        }
        /** La foto ocupa todo el espacio libre sin deformarse. */
        function ajustar() {
            var aw = area.clientWidth - 24, ah = area.clientHeight - 24;
            if (aw <= 0 || ah <= 0) return;
            var k = Math.min(aw / base.width, ah / base.height);
            caja.style.width = Math.round(base.width * k) + 'px'; caja.style.height = Math.round(base.height * k) + 'px';
        }
        function girar() {
            var g = document.createElement('canvas');
            g.width = base.height; g.height = base.width;
            var ctx = g.getContext('2d');
            ctx.translate(g.width, 0); ctx.rotate(Math.PI / 2); ctx.drawImage(base, 0, 0);
            // El recorte gira con la foto.
            r = { x0: 1 - r.y1, y0: r.x0, x1: 1 - r.y0, y1: r.x1 };
            caja.replaceChild(g, base); base = g;
            ajustar(); pintaMarco();
        }
        marco.addEventListener('pointerdown', function (ev) {
            if (ev.button) return;
            ev.preventDefault();
            arr = { m: (ev.target.getAttribute && ev.target.getAttribute('data-m')) || 'mover', x: ev.clientX, y: ev.clientY,
                r: { x0: r.x0, y0: r.y0, x1: r.x1, y1: r.y1 }, w: caja.clientWidth || 1, h: caja.clientHeight || 1 };
            try { marco.setPointerCapture(ev.pointerId); } catch (e) { /* sin captura: se sigue con los eventos normales */ }
        });
        marco.addEventListener('pointermove', function (ev) {
            if (!arr) return;
            var dx = (ev.clientX - arr.x) / arr.w, dy = (ev.clientY - arr.y) / arr.h, o = arr.r, m = arr.m;
            var mw = Math.min(1, MIN / arr.w), mh = Math.min(1, MIN / arr.h);
            if (m === 'mover') {
                var w = o.x1 - o.x0, hh = o.y1 - o.y0, x = lim(o.x0 + dx, 0, 1 - w), y = lim(o.y0 + dy, 0, 1 - hh);
                r = { x0: x, y0: y, x1: x + w, y1: y + hh };
            } else {
                r = { x0: o.x0, y0: o.y0, x1: o.x1, y1: o.y1 };
                if (m.indexOf('o') >= 0) r.x0 = lim(o.x0 + dx, 0, o.x1 - mw);
                if (m.indexOf('e') >= 0) r.x1 = lim(o.x1 + dx, o.x0 + mw, 1);
                if (m.indexOf('n') >= 0) r.y0 = lim(o.y0 + dy, 0, o.y1 - mh);
                if (m.indexOf('s') >= 0) r.y1 = lim(o.y1 + dy, o.y0 + mh, 1);
            }
            pintaMarco();
        });
        function soltar() { arr = null; }
        marco.addEventListener('pointerup', soltar);
        marco.addEventListener('pointercancel', soltar);

        function tecla(e) {
            if (e.key === 'Escape') { e.stopPropagation(); cerrar(null); }
            else if (e.key === 'Enter' && !(e.target && e.target.tagName === 'BUTTON')) { e.preventDefault(); usar.el.click(); }
        }
        var overflowAntes = document.body.style.overflow;
        function cerrar(resultado) {
            if (cerrado) return;
            cerrado = true;
            el.remove();
            document.removeEventListener('keydown', tecla, true);
            window.removeEventListener('resize', ajustar);
            document.body.style.overflow = overflowAntes;
            resolve(resultado);
        }
        document.addEventListener('keydown', tecla, true);
        window.addEventListener('resize', ajustar);
        document.body.style.overflow = 'hidden';
        document.body.appendChild(el);
        ajustar(); pintaMarco();
        usar.el.focus({ preventScroll: true });
    }

    var Subidas = {
        entradas: {}, locales: {}, hechas: {}, oyentes: [], alTerminar: [], cola: Promise.resolve(),
        hecha: function (k) { return !!Subidas.hechas[k]; },
        limpiarHechas: function () { Subidas.hechas = {}; },
        avisar: function (k) { Subidas.oyentes.slice().forEach(function (f) { f(k); }); },
        poner: function (k, e) { Subidas.entradas[k] = e; Subidas.avisar(k); },
        descartar: function (k) { delete Subidas.entradas[k]; delete Subidas.locales[k]; delete Subidas.hechas[k]; delete Miniaturas.cache[k]; Subidas.avisar(k); },
        enviar: function (clave, file) {
            var k = clave.exp + '|' + clave.field;
            Subidas.poner(k, { clave: clave, estado: 'subiendo', progreso: 0 });
            leerImagen(file).then(function (dataUrl) {
                Subidas.locales[k] = dataUrl;
                delete Miniaturas.cache[k];
                Subidas.entradas[k].b64 = dataUrl.slice(dataUrl.indexOf(',') + 1);
                Subidas.avisar(k);
                Subidas.cola = Subidas.cola.then(function () { return Subidas.correr(k); });
            }, function () {
                Subidas.poner(k, { clave: clave, estado: 'fallo', mensaje: 'No se pudo leer la foto', sinArchivo: true });
            });
        },
        reintentar: function (k) {
            var e = Subidas.entradas[k];
            if (!e || !e.b64 || e.estado === 'subiendo') return;
            e.estado = 'subiendo'; e.progreso = 0; Subidas.avisar(k);
            Subidas.cola = Subidas.cola.then(function () { return Subidas.correr(k); });
        },
        mandar: function (e, onProgress) {
            var c = e.clave, o = { onProgress: onProgress };
            if (c.kind === 'imagen') return api('/adt_expedientes/mobile/expediente/upload_image', { expediente_id: c.exp, field_name: c.field, image_base64: e.b64 }, o);
            if (c.kind === 'adicional') return api('/adt_expedientes/mobile/expediente/upload_document', { expediente_id: c.exp, field_name: c.field, file_base64: e.b64, file_name: c.field + '.jpg' }, o);
            var vals = {}; vals[c.field] = e.b64;
            return Datos.actualizar(c.exp, vals, o);
        },
        correr: function (k) {
            var e = Subidas.entradas[k];
            if (!e || e.estado !== 'subiendo') return Promise.resolve();
            function intento(n) {
                if (Subidas.entradas[k] !== e) return Promise.resolve();
                if (!navigator.onLine) { e.estado = 'espera'; Subidas.avisar(k); return Promise.resolve(); }
                e.progreso = 0; Subidas.avisar(k);
                return Subidas.mandar(e, function (p) { e.progreso = p; Subidas.avisar(k); }).then(function () {
                    if (Subidas.entradas[k] !== e) return;
                    delete Subidas.entradas[k];
                    Subidas.hechas[k] = true;
                    Subidas.avisar(k);
                    Subidas.alTerminar.slice().forEach(function (f) { f(e.clave); });
                }, function (err) {
                    if (Subidas.entradas[k] !== e || err.sesion) { if (err.sesion) { e.estado = 'fallo'; Subidas.avisar(k); } return; }
                    if (err.offline) { e.estado = 'espera'; Subidas.avisar(k); return; }
                    if (n < 2) return new Promise(function (r) { setTimeout(r, 1500 * (n + 1)); }).then(function () { return intento(n + 1); });
                    e.estado = 'fallo'; e.mensaje = err.message; Subidas.avisar(k);
                });
            }
            return intento(0);
        }
    };
    window.addEventListener('online', function () {
        Object.keys(Subidas.entradas).forEach(function (k) { if (Subidas.entradas[k].estado === 'espera') Subidas.reintentar(k); });
    });
    window.addEventListener('beforeunload', function (ev) {
        if (Object.keys(Subidas.entradas).some(function (k) { return Subidas.entradas[k].estado !== 'fallo' || Subidas.entradas[k].b64; })) {
            ev.preventDefault(); ev.returnValue = '';
        }
    });

    var Miniaturas = {
        cache: {},
        cargar: function (exp, field) {
            var k = exp + '|' + field;
            if (!Miniaturas.cache[k]) {
                Miniaturas.cache[k] = api('/adt_expedientes/mobile/expediente/download_document', { expediente_id: exp, field_name: field }).then(function (d) {
                    if (!d || !d.content_base64 || String(d.mimetype || '').indexOf('image/') !== 0) return null;
                    return 'data:' + d.mimetype + ';base64,' + d.content_base64;
                }).catch(function () { delete Miniaturas.cache[k]; return null; });
            }
            return Miniaturas.cache[k];
        }
    };

    function elegirArchivo(camara, onFile) {
        var input = h('input', { type: 'file', accept: 'image/*', capture: camara ? 'environment' : null, style: 'display:none' });
        input.addEventListener('change', function () { if (input.files && input.files[0]) onFile(input.files[0]); input.remove(); });
        document.body.appendChild(input);
        input.click();
    }

    /**
     * Tarjeta de foto (AdtPhotoCard): vacía, subiendo, no se pudo subir, pendiente de subir y guardada.
     * La foto se sube sola al elegirla. o: {title, exp, field, kind, art, doc, onDelete}
     */
    function tarjetaFoto(o, vista) {
        var k = o.exp + '|' + o.field, d = o.doc || doc(null);
        var estadoEl = h('div', { class: 'estado' }), marco = h('div', { class: 'marco' }), obsEl = h('div', { class: 'observacion hidden' });
        var tituloEl = h('b', { class: 'grow', style: 'font-size:16px;font-weight:700' }, o.title);
        var el = h('div', { class: 'foto' }, h('div', { class: 'row between g8' }, tituloEl, estadoEl), marco, obsEl);
        var pintado = null;

        /** Toda foto pasa por el recorte antes de subirse; si se cancela, no se sube nada. */
        function subir(f) { recortar(f, o.title).then(function (foto) { if (foto) Subidas.enviar({ exp: o.exp, field: o.field, kind: o.kind || 'campo' }, foto); }); }
        function tomar(camara) { elegirArchivo(camara, subir); }
        function estado(texto, color, ico) {
            estadoEl.style.color = color;
            estadoEl.replaceChildren();
            add(estadoEl, [ico && icon(ico, 14, null, ico === 'Check' ? 3.6 : 2.6), texto]);
        }
        function miniatura(alpha) {
            var id = o.art && o.art !== 'generica';
            var b = boton({ class: 'mini' + (id ? ' id' : ''), style: alpha ? 'opacity:' + alpha : null, 'aria-label': 'Ver foto de ' + o.title });
            var src = Subidas.locales[k];
            function poner(s) {
                b.replaceChildren(h('img', { src: s, alt: '' }));
                b.onclick = function () { visor(o.title, s); };
            }
            if (src) poner(src);
            else {
                b.appendChild(h('div', { class: 'falso' }, o.art !== 'reverso' && h('b'),
                    h('div', null, [85, 60, 72, 45].map(function (w) { return h('i', { style: 'width:' + w + '%' }); }))));
                Miniaturas.cargar(o.exp, o.field).then(function (s) { if (s && document.contains(b)) poner(s); });
            }
            return b;
        }
        function dibujo() {
            if (o.art === 'reverso') return h('div', { class: 'dibujo', style: 'flex-direction:column;justify-content:space-between;gap:0' }, h('i', { style: 'width:70%' }), h('i', { style: 'width:45%' }), h('div', { class: 'barras' }));
            if (o.art === 'frente') return h('div', { class: 'dibujo' }, h('div', { class: 'ft' }), h('div', { class: 'grow col g8' }, h('i', { style: 'width:90%' }), h('i', { style: 'width:60%' }), h('i', { style: 'width:75%' })));
            return h('div', { class: 'dibujo', style: 'align-items:center;justify-content:center' }, icon('Gallery', 40, 'var(--primary-illus)', 2));
        }

        function pinta() {
            var e = Subidas.entradas[k];
            var s = e ? e.estado : (d.present || Subidas.hecha(k)) ? 'guardada' : 'vacia';
            var observada = s === 'guardada' && (d.state === 'rechazado' || d.state === 'observed');
            var firma = s + '|' + observada + '|' + (Subidas.locales[k] ? 1 : 0);
            if (s === 'subiendo' && pintado === firma) {
                var p = Math.round((e.progreso || 0) * 100);
                marco.querySelector('.barra i').style.width = Math.max(2, p) + '%';
                marco.querySelector('.pct').textContent = 'Subiendo · ' + p + '%';
                return;
            }
            pintado = firma;
            marco.className = 'marco';
            marco.replaceChildren();
            obsEl.classList.add('hidden');
            if (s === 'vacia') {
                estado('Pendiente', 'var(--warning-text)');
                marco.classList.add('vacia');
                add(marco, [dibujo(),
                    !TACTIL && h('div', { class: 'arrastra' }, 'o arrastra la imagen aquí'),
                    h('div', { class: 'acciones' }, TACTIL
                        ? [boton({ class: 'cam t', onclick: function () { tomar(true); } }, icon('Camera', 22, null, 2), 'Cámara'),
                            boton({ class: 'gal t', onclick: function () { tomar(false); } }, icon('Gallery', 22, null, 2), 'Galería')]
                        : boton({ class: 'cam t', onclick: function () { tomar(false); } }, icon('Gallery', 22, null, 2), 'Subir foto'))]);
            } else if (s === 'subiendo') {
                estado('Subiendo', 'var(--muted)');
                marco.classList.add('subiendo');
                add(marco, [miniatura(0.6), h('div', { class: 'progreso' }, h('div', { class: 'barra', role: 'progressbar', 'aria-label': 'Subiendo foto' }, h('i', { style: 'width:2%' })), h('span', { class: 'pct' }, 'Subiendo · 0%'))]);
            } else if (s === 'fallo') {
                estado('No se pudo subir', 'var(--error)');
                marco.classList.add('fallo');
                add(marco, [!e.sinArchivo && miniatura(), h('span', { class: 'insignia', style: 'background:var(--error)' }, '!'),
                    h('div', { class: 'abajo' }, e.sinArchivo
                        ? boton({ class: 'accion prim t', onclick: function () { Subidas.descartar(k); } }, icon('Retry', 18, null, 2.2), 'Elegir otra')
                        : boton({ class: 'accion prim t', onclick: function () { Subidas.reintentar(k); } }, icon('Retry', 18, null, 2.2), 'Reintentar'))]);
                if (e.mensaje) { obsEl.classList.remove('hidden'); obsEl.replaceChildren(icon('AlertCircle', 18, null, 2.4), h('span', null, e.mensaje)); }
            } else if (s === 'espera') {
                estado('Guardada en este equipo', 'var(--warning-text)', 'Clock');
                marco.classList.add('espera');
                add(marco, [miniatura(), h('div', { class: 'pendiente-subir' }, icon('Clock', 16, null, 2.4), 'Pendiente de subir')]);
            } else {
                if (observada) estado('Observada', 'var(--error)', 'AlertCircle'); else estado('Lista', 'var(--success-text)', 'Check');
                if (observada) marco.classList.add('obs');
                add(marco, [miniatura(),
                    h('span', { class: 'insignia', style: 'background:' + (observada ? 'var(--error)' : 'var(--success)') }, observada ? '!' : icon('Check', 15, '#fff', 3.6)),
                    h('div', { class: 'abajo' },
                        o.onDelete && boton({ class: 'borrar t-l', 'aria-label': 'Eliminar foto', onclick: function () {
                            confirmar({ title: '¿Eliminar esta foto?', body: 'Tendrás que subirla de nuevo.', cancel: 'Cancelar', ok: 'Eliminar', onConfirm: function () { o.onDelete(o.field); } });
                        } }, icon('Trash', 20, 'var(--error)', 2)),
                        boton({ class: 'accion t', onclick: function () { tomar(TACTIL); } }, icon('Repeat', 18, null, 2.2), 'Repetir'))]);
                if (observada && d.obs) { obsEl.classList.remove('hidden'); obsEl.replaceChildren(icon('AlertCircle', 18, null, 2.4), h('span', null, d.obs)); }
            }
        }

        // Arrastrar y soltar (escritorio).
        marco.addEventListener('dragover', function (ev) { if (marco.classList.contains('vacia')) { ev.preventDefault(); marco.classList.add('sobre'); } });
        marco.addEventListener('dragleave', function () { marco.classList.remove('sobre'); });
        marco.addEventListener('drop', function (ev) {
            if (!marco.classList.contains('vacia')) return;
            ev.preventDefault(); marco.classList.remove('sobre');
            var f = ev.dataTransfer.files && ev.dataTransfer.files[0];
            if (f && f.type.indexOf('image/') === 0) subir(f);
            else toast('Solo se aceptan imágenes');
        });

        function oir(clave) { if (clave === k) pinta(); }
        Subidas.oyentes.push(oir);
        vista.alSalir(function () { Subidas.oyentes.splice(Subidas.oyentes.indexOf(oir), 1); });
        pinta();
        return {
            el: el,
            actualizar: function (nuevo, tituloNuevo) { d = nuevo || doc(null); if (tituloNuevo) tituloEl.textContent = tituloNuevo; pintado = null; pinta(); }
        };
    }

    // ───────────────────────── Navegación ─────────────────────────

    var vistaActual = null, quiereInicio = false;
    function profundidad() { return (history.state && history.state.d) || 0; }
    function ruta() { return location.hash.replace(/^#/, '') || '/'; }
    /** Si la pantalla tiene cambios sin guardar, pregunta antes de salir. */
    function conGuardia(fn) {
        if (vistaActual && vistaActual.pendiente && vistaActual.pendiente()) {
            confirmar({ title: '¿Salir sin guardar?', body: 'Los datos que escribiste no se guardarán.', cancel: 'Seguir aquí', ok: 'Salir', onConfirm: fn });
        } else fn();
    }
    function ir(path, reemplazar, forzar) {
        if (!forzar) { conGuardia(function () { ir(path, reemplazar, true); }); return; }
        if (reemplazar) history.replaceState({ d: profundidad() }, '', '#' + path);
        else history.pushState({ d: profundidad() + 1 }, '', '#' + path);
        pintar();
    }
    function atras(alternativa) {
        if (profundidad() > 0) history.back(); else ir(alternativa, true, true);
    }
    function irInicio() {
        conGuardia(function () {
            var d = profundidad();
            if (d > 0) { quiereInicio = true; history.go(-d); } else ir('/', true, true);
        });
    }
    window.addEventListener('popstate', function () {
        if (quiereInicio) {
            quiereInicio = false;
            if (ruta() !== '/') { history.replaceState({ d: 0 }, '', '#/'); }
        }
        pintar();
    });

    function pintar() {
        if (vistaActual) vistaActual.salidas.forEach(function (f) { try { f(); } catch (e) { /* nada */ } });
        cerrarCapas();
        var vista = { salidas: [], viva: true, alSalir: function (f) { if (vista.viva) vista.salidas.push(f); else f(); } };
        vista.alSalir(function () { vista.viva = false; });
        vistaActual = vista;
        var p = ruta().split('/').filter(Boolean), el;
        if (p[0] === 'nuevo' && p[1] === 'cliente') el = pantallaCliente(vista, { modo: 'crear' });
        else if (p[0] === 'nuevo') el = pantallaDocumento(vista);
        else if (p[0] === 'cliente' && +p[1]) el = pantallaCliente(vista, { modo: 'editar', partnerId: +p[1], paraExpediente: p[2] === 'moto' });
        else if (p[0] === 'exp' && +p[1]) {
            // Lista de requisitos y requisito abierto: en celular se ve uno a la vez, en escritorio los dos.
            var expId = +p[1], reqId = p[2] || null, exp = Datos.exp(expId);
            if (!reqId && ANCHO.matches && exp) { ir('/exp/' + expId + '/' + primerRequisito(exp), true, true); return; }
            var der = reqId ? pantallaRequisito(vista, expId, reqId)
                : h('div', { class: 'hueco-req' }, sk('width:40%;height:22px'), sk('height:200px;border-radius:20px'));
            if (!der || vistaActual !== vista) return;
            el = h('div', { class: 'split' + (reqId ? ' con-req' : '') }, pantallaExpediente(vista, expId, reqId), der);
        }
        else el = pantallaInicio(vista);
        if (!el || vistaActual !== vista) return; // la pantalla redirigió
        root.replaceChildren(el);
        window.scrollTo(0, 0);
    }

    // ───────────────────────── 1 · Inicio ─────────────────────────

    var CARTERAS = [['por_completar', 'Por completar'], ['en_revision', 'En revisión'], ['aprobados', 'Aprobados'], ['rechazados', 'Rechazados']];
    function carteraDe(e) { var s = estadoDe(e); return porCompletar(s) ? 'por_completar' : s === 'por_revisar' ? 'en_revision' : aprobado(s) ? 'aprobados' : 'rechazados'; }
    var inicio = { tab: 'por_completar', buscar: '' };

    function pantallaInicio(vista) {
        var tabs = h('div', { class: 'cartera', role: 'tablist' }), lista = h('div', { class: 'a-lista' });
        var input = h('input', { type: 'search', placeholder: 'Buscar por nombre o DNI', 'aria-label': 'Buscar expediente por nombre o DNI', autocomplete: 'off' });
        input.value = inicio.buscar;
        var limpiar = boton({ class: 'icono-btn t-l', style: 'width:32px;height:32px;margin-right:-6px', 'aria-label': 'Borrar búsqueda', onclick: function () { input.value = ''; inicio.buscar = ''; pinta(); input.focus(); } }, icon('Close', 18, 'var(--muted)', 2.4));
        input.addEventListener('input', function () { inicio.buscar = input.value; pinta(); });

        function pinta() {
            limpiar.classList.toggle('hidden', !inicio.buscar);
            tabs.replaceChildren(); lista.replaceChildren();
            var todos = Datos.lista;
            if (!todos) {
                CARTERAS.forEach(function () { tabs.appendChild(sk('flex:1;height:72px;border-radius:16px')); });
                lista.appendChild(h('div', { class: 'lista' }, [[62, 38], [54, 32], [66, 40]].map(function (w) {
                    return h('div', { class: 'fila', style: 'height:72px;flex-direction:column;align-items:flex-start;justify-content:center' }, sk('width:' + w[0] + '%;height:14px'), sk('width:' + w[1] + '%;height:10px'));
                })));
                return;
            }
            CARTERAS.forEach(function (c) {
                var n = todos.filter(function (e) { return carteraDe(e) === c[0]; }).length, on = c[0] === inicio.tab;
                tabs.appendChild(boton({ class: 't' + (on ? ' on' : ''), role: 'tab', 'aria-selected': on ? 'true' : 'false', onclick: function () { inicio.tab = c[0]; pinta(); } }, h('b', null, n), h('span', null, c[1])));
            });
            var q = normalizar(inicio.buscar.trim());
            var filas = todos.filter(function (e) { return carteraDe(e) === inicio.tab; }).filter(function (e) {
                return !q || normalizar(e.cliente.name).indexOf(q) >= 0 || e.cliente.doc.indexOf(q) >= 0 || codigo(e.id).toLowerCase().indexOf(q) >= 0;
            }).sort(function (a, b) { return a.fecha < b.fecha ? 1 : a.fecha > b.fecha ? -1 : b.id - a.id; });
            var card = h('div', { class: 'lista rejilla' });
            if (!filas.length) {
                card.appendChild(h('div', { class: 'vacio' }, q ? 'Sin resultados' : inicio.tab === 'aprobados' ? 'Aún no tienes aprobados'
                    : inicio.tab === 'rechazados' ? 'Sin rechazos' : inicio.tab === 'en_revision' ? 'Nada en revisión' : 'Todo al día'));
            }
            filas.forEach(function (e, i) {
                var abrir = function () { ir('/exp/' + e.id); }, retraso = 'animation-delay:' + Math.min(i, 10) * 40 + 'ms';
                if (inicio.tab === 'por_completar') {
                    var reqs = obligatorios(requisitosDe(e));
                    var hechos = reqs.filter(function (r) { return r.estado === 'completo'; }).length;
                    var falta = reqs.filter(function (r) { return r.estado !== 'completo'; })[0];
                    card.appendChild(boton({ class: 'fila f-pc t-s', style: retraso, onclick: abrir },
                        h('div', { class: 'grow col g8' },
                            h('div', { class: 'row g8', style: 'align-items:flex-end' }, h('b', { class: 'grow clip', style: 'font-size:16px;font-weight:700' }, e.cliente.name),
                                h('span', { class: 'nowrap muted', style: 'font-size:12px;font-weight:600' }, fechaRelativa(e.fecha))),
                            segmentos(reqs.map(function (r) { return r.estado === 'completo' ? 'var(--success)' : r.estado === 'parcial' ? 'var(--warning)' : 'var(--border-soft)'; }), 4),
                            h('div', { class: 'row g8' }, h('span', { class: 'grow clip muted', style: 'font-size:13px' }, [e.moto, hechos + ' de ' + reqs.length].filter(Boolean).join(' · ')),
                                falta && falta.falta && h('span', { class: 'nowrap', style: 'font-size:13px;font-weight:700;color:var(--warning-text)' }, 'Falta: ' + falta.falta))),
                        icon('ChevronRight', 18, 'var(--chevron)', 2.2)));
                } else {
                    card.appendChild(boton({ class: 'fila f-simple t-s', style: retraso, onclick: abrir },
                        h('div', { class: 'grow col g3' }, h('b', { class: 'clip', style: 'font-size:15px;font-weight:700' }, e.cliente.name),
                            h('span', { class: 'clip muted', style: 'font-size:13px' }, [e.moto || codigo(e.id), fechaCorta(e.fecha)].filter(Boolean).join(' · '))),
                        icon('ChevronRight', 18, 'var(--chevron)', 2.2)));
                }
            });
            lista.appendChild(card);
        }

        function cargar() {
            Datos.cargar().then(function () { if (vista.viva) pinta(); }, function (err) { if (vista.viva) { fallo(err, cargar); } });
        }
        function alVolver() { if (document.visibilityState === 'visible') cargar(); }
        document.addEventListener('visibilitychange', alVolver);
        vista.alSalir(function () { document.removeEventListener('visibilitychange', alVolver); });

        pinta(); cargar();
        return h('div', { class: 'page inicio' },
            h('div', { class: 'row between g8 a-hola' },
                h('div', { class: 'col g2 grow' }, h('span', { class: 'muted', style: 'font-size:14px;font-weight:600' }, hoyLargo()),
                    h('h1', { class: 'hola clip' }, 'Hola, ' + (primerNombre(USER.name) || USER.name))),
                boton({ class: 'icono-btn solo-movil t-l', 'aria-label': 'Cerrar sesión', title: 'Cerrar sesión', onclick: salir }, icon('Logout', 24, 'var(--muted)', 2))),
            h('div', { class: 'buscar a-buscar' }, icon('Search', 20, 'var(--muted)', 2.4), input, limpiar),
            boton({ class: 'nuevo a-nuevo t', onclick: function () { flujo = nuevoFlujo(); ir('/nuevo'); } }, h('i', null, icon('Plus', 22, null, 2.6)), 'Nuevo expediente'),
            h('div', { class: 'col g10 a-cartera' }, h('h2', { class: 'seccion' }, 'Tu cartera'), tabs),
            lista);
    }

    function salir() {
        confirmar({
            title: '¿Cerrar sesión?', body: 'Tendrás que ingresar de nuevo con tu correo y contraseña.', cancel: 'Cancelar', ok: 'Salir',
            onConfirm: function () {
                var t = sessionStorage.getItem(K_TOKEN);
                sessionStorage.removeItem(K_TOKEN);
                var fin = function () { location.href = '/web/session/logout?redirect=/web/login'; };
                if (t) xhr('/adt_expedientes/mobile/token/revoke', { token: t }, { timeout: 4000 }).then(fin, fin); else fin();
            }
        });
    }

    // ───────────────────────── 2 · Documento y 3 · Cliente (ClienteFlowViewModel) ─────────────────────────

    function clienteVacio(modo) {
        return {
            partnerId: null, docVerificado: false, tipo: 'dni', documento: '', nombres: '', apellidoPaterno: '', apellidoMaterno: '',
            nationality: '', occupation: '', maritalStatus: modo === 'crear' ? 'soltero' : '', childrenCount: '',
            mobile: '', phone: '', email: '', street: '', street2: '', distrito: null, provincia: '', sucio: false
        };
    }
    function nuevoFlujo() {
        return { tipo: 'dni', documento: '', docError: null, existente: null, expedientes: null, enCurso: null, docCliente: null, cli: clienteVacio('crear') };
    }
    var flujo = nuevoFlujo();

    function docValido(tipo, v) { return tipo === 'dni' ? /^\d{8}$/.test(v) : /^\d{9,12}$/.test(v); }
    function ubicacionDe(r) {
        if (!r || !r.departamento_codigo || !r.provincia_codigo || !r.ubigeo) return null;
        return { distrito: { codigo: r.ubigeo, nombre: r.distrito || '' }, provincia: r.provincia || '' };
    }
    function aplicarCliente(s, c) {
        s.partnerId = c.id; s.tipo = c.tipo_documento === 'ce' ? 'ce' : 'dni'; s.documento = c.document_number || '';
        s.docVerificado = !!c.doc_verificado; s.nombres = c.nombres || ''; s.apellidoPaterno = c.apellido_paterno || '';
        s.apellidoMaterno = c.apellido_materno || ''; s.nationality = c.nationality || ''; s.occupation = c.occupation || '';
        s.maritalStatus = c.marital_status || ''; s.childrenCount = c.children_count || ''; s.mobile = c.mobile || '';
        s.phone = c.phone || ''; s.email = c.email || ''; s.street = c.street || ''; s.street2 = c.street2 || '';
        var u = ubicacionDe(c);
        if (u) { s.distrito = u.distrito; s.provincia = u.provincia; }
    }

    var Catalogos = {
        opciones: null, distritos: null, parentescos: null,
        cargarOpciones: function () {
            if (!Catalogos.opciones) Catalogos.opciones = api('/adt/v1/clientes/opciones', {}).catch(function (e) { Catalogos.opciones = null; throw e; });
            return Catalogos.opciones;
        },
        cargarDistritos: function () {
            if (!Catalogos.distritos) {
                Catalogos.distritos = fetch(BASE + 'ubigeo_distritos.tsv').then(function (r) { if (!r.ok) throw new Error(); return r.text(); }).then(function (t) {
                    return t.split('\n').map(function (l) { var c = l.split('\t'); return c.length === 3 ? { id: c[0], name: c[1], where: c[2].trim() } : null; }).filter(Boolean);
                }).catch(function (e) { Catalogos.distritos = null; throw e; });
            }
            return Catalogos.distritos;
        },
        cargarParentescos: function () {
            if (!Catalogos.parentescos) Catalogos.parentescos = api('/adt_expedientes/mobile/expediente/parentesco_options', {}).catch(function (e) { Catalogos.parentescos = null; throw e; });
            return Catalogos.parentescos;
        }
    };

    function cabeceraPasos(paso, onBack) {
        return h('div', { class: 'col g8 cab' }, h('div', null, atrasBtn(onBack)),
            paso && h('div', { class: 'stepbar', role: 'img', 'aria-label': 'Paso ' + paso + ' de 3' }, [1, 2, 3].map(function (i) { return h('i', { class: i <= paso ? 'on' : '' }); })));
    }

    /** 3b · Moto: las dos motos y "Crear expediente". */
    function abrirMoto(partnerId) {
        var elegida = null, creando = false, bloqueo = null, entrega = null;
        var cont = h('div', { class: 'col g14', style: 'overflow-y:auto;min-height:0' }), avisoEl = h('div');
        var crear = btnPrimario('Crear expediente', function () {
            var m = MOTOS.filter(function (x) { return x.id === elegida; })[0];
            if (!m || creando) return;
            creando = true; crear.cargando(true); c.cerrable = false;
            api('/adt_expedientes/mobile/expediente/create', { vals: { cliente_id: partnerId, vehiculo: m.code, asesora_id: USER.id, state: 'por_revisar' } }).then(function (d) {
                c.cerrar();
                toast('Expediente ' + codigo(d.id) + ' creado');
                Datos.cargar().then(nada, nada);
                ir('/exp/' + d.id);
            }, function (err) {
                creando = false; crear.cargando(false); c.cerrable = true;
                if (err.code === 'EXPEDIENTE_EN_CURSO' || String(err.message).indexOf('El cliente ya tiene el expediente') === 0) { bloqueo = err.message; pinta(); }
                else fallo(err, null);
            });
        }, { loadingText: 'Guardando', enabled: false });
        crear.el.style.marginTop = '6px';
        function pinta() {
            cont.replaceChildren();
            MOTOS.forEach(function (m) {
                var hoy = entrega ? entrega.some(function (x) { return x.indexOf(m.model.toLowerCase()) >= 0; }) : null;
                cont.appendChild(boton({ class: 'moto t-s' + (m.id === elegida ? ' on' : ''), role: 'radio', 'aria-checked': m.id === elegida ? 'true' : 'false',
                    onclick: function () { if (!creando) { elegida = m.id; pinta(); } } },
                    h('img', { src: BASE + m.img, alt: '' }),
                    h('div', { class: 'grow col g6', style: 'align-items:flex-start' }, h('b', { style: 'font-size:19px;font-weight:800' }, m.nombre),
                        h('span', { style: 'font-size:20px;font-weight:700;color:var(--primary)' }, soles(m.price)),
                        hoy === true ? pill('Entrega hoy', 'var(--success-soft)', 'var(--success-text)') : hoy === false ? pill('En 7 días', 'var(--divider)', 'var(--ink3)') : null),
                    h('span', { class: 'chk' }, icon('Check', 16, '#fff', 3.4))));
            });
            avisoEl.replaceChildren();
            if (bloqueo) avisoEl.appendChild(aviso('Expediente en curso con otra asesora', bloqueo));
            crear.habilitar(elegida != null && !bloqueo);
        }
        var c = sheet('gris', [
            h('div', { class: 'row between' }, h('h2', null, 'Moto'),
                boton({ class: 'cerrar t-l', 'aria-label': 'Cerrar', onclick: function () { if (!creando) c.cerrar(); } }, icon('Close', 22, null, 2.4))),
            cont, avisoEl, crear.el
        ]);
        pinta();
        // Entrega inmediata: stock listo para entregar (si el usuario puede consultarlo).
        sesion('/api/operacion/motos', { alcance: 'stock', filtros: { lista_para_entregar: true }, limite: 100, offset: 0 }).then(function (r) {
            if (r && r.ok && Array.isArray(r.motos) && !c.cerrada) { entrega = r.motos.map(function (x) { return String(x.modelo || '').toLowerCase(); }); pinta(); }
        }, nada);
    }
    function nada() { }

    /** 2 · Documento (DNI o CE) y 2b · Cliente ya existe. */
    function pantallaDocumento(vista) {
        var s = flujo, consultando = false;
        var input = h('input', { type: 'text', inputmode: 'numeric', autocomplete: 'off', 'aria-label': 'Número de documento', enterkeyhint: 'done' });
        input.value = s.documento;
        var caja = h('div', { class: 'doc-caja' }, input), msg = h('div', { style: 'padding-left:4px;min-height:17px' });
        var seg = h('div', { class: 'segmented', role: 'tablist', 'aria-label': 'Tipo de documento' }), existeEl = h('div', { class: 'doc-res' }), pie = h('div', { class: 'doc-pie' });
        var page = h('div', { class: 'page forma doc' });

        function limpiar() { s.docError = null; s.existente = null; s.expedientes = null; s.enCurso = null; }
        function pintaSeg() {
            seg.replaceChildren(h('span', { class: 'ind', style: 'width:calc(50% - 6px);transform:translateX(' + (s.tipo === 'ce' ? 'calc(100% + 4px)' : '0') + ')' }));
            [['dni', 'DNI'], ['ce', 'Carné de extranjería']].forEach(function (o) {
                seg.appendChild(boton({ class: s.tipo === o[0] ? 'on' : '', role: 'tab', 'aria-selected': s.tipo === o[0] ? 'true' : 'false', onclick: function () {
                    if (s.tipo === o[0]) return;
                    s.tipo = o[0]; s.documento = ''; input.value = ''; limpiar(); pintaSeg(); pinta(); input.focus();
                } }, o[1]));
            });
        }
        var continuar = btnPrimario('Continuar', consultar, { loadingText: 'Consultando' });
        var nuevo = btnPrimario('Nuevo expediente', function () {
            var c = s.existente;
            if (!c || s.enCurso) return;
            var incompleto = !c.mobile || !c.occupation || !c.street || !ubicacionDe(c) || (c.tipo_documento === 'ce' && !c.nationality);
            if (incompleto) ir('/cliente/' + c.id + '/moto'); else abrirMoto(c.id);
        }, { icono: 'Plus' });

        function pinta() {
            input.placeholder = s.tipo === 'dni' ? '8 dígitos' : '9 a 12 dígitos';
            input.maxLength = s.tipo === 'dni' ? 8 : 12;
            caja.classList.toggle('err', !!s.docError);
            msg.replaceChildren();
            if (s.docError) msg.appendChild(h('span', { role: 'alert', style: 'font-size:14px;font-weight:700;color:var(--error)' }, s.docError));
            else if (!s.existente) msg.appendChild(h('span', { class: 'muted', style: 'font-size:13px;font-weight:600' }, s.documento.length + (s.tipo === 'dni' ? ' de 8' : ' de 9 a 12')));
            page.classList.toggle('g20', !!s.existente);
            existeEl.replaceChildren();
            var c = s.existente;
            if (c) {
                var nombre = c.nombre_completo || [c.nombres, c.apellido_paterno, c.apellido_materno].filter(Boolean).join(' ');
                existeEl.appendChild(h('div', { class: 'col', style: 'gap:20px;animation:aparece .3s ease both' },
                    h('div', { class: 'tarjeta' },
                        h('div', { class: 'row between' }, pill('Ya es cliente', 'var(--success-soft)', 'var(--success-text)'),
                            boton({ class: 't', style: 'height:26px;font-size:14px;font-weight:700;color:var(--primary)', onclick: function () { ir('/cliente/' + c.id); } }, 'Editar datos')),
                        h('div', { class: 'row g14' }, h('span', { class: 'avatar' }, iniciales(nombre)),
                            h('div', { class: 'col g3 grow' }, h('b', { style: 'font-size:18px;font-weight:800;line-height:1.25' }, nombre),
                                c.mobile && h('span', { class: 'muted', style: 'font-size:14px' }, Tel.mostrar(c.mobile))))),
                    s.enCurso && aviso('Expediente en curso con otra asesora',
                        (s.enCurso.codigo || codigo(s.enCurso.id)) + ' · ' + (s.enCurso.estado_label || '') + ' · ' + (s.enCurso.asesora || 'Otra asesora') + '. No puedes abrir otro expediente hasta que ese se cierre.'),
                    susExpedientes(s.expedientes)));
            } else {
                // Solo en escritorio: el panel derecho explica el flujo mientras no hay resultado.
                existeEl.appendChild(h('div', { class: 'doc-ayuda' },
                    h('div', { class: 'circulo', style: 'background:var(--primary-soft)' }, icon('Search', 32, 'var(--primary)', 2.2)),
                    h('h2', null, 'Busca al cliente por su documento'),
                    h('p', null, 'Si ya es cliente verás aquí sus datos y sus expedientes. Si es nuevo, lo registras en el siguiente paso.'),
                    h('ol', null, [['Documento', 'DNI o carné de extranjería'], ['Cliente', 'Contacto, datos personales y domicilio'], ['Moto', 'Modelo y creación del expediente']].map(function (x, i) {
                        return h('li', { class: i === 0 ? 'on' : '' }, h('span', { class: 'num' }, i + 1), h('div', null, h('b', null, x[0]), h('small', null, x[1])));
                    }))));
            }
            pie.replaceChildren(c ? nuevo.el : continuar.el);
            nuevo.habilitar(!s.enCurso);
            continuar.habilitar(docValido(s.tipo, s.documento));
            continuar.cargando(consultando);
        }
        function susExpedientes(l) {
            var card = h('div', { class: 'lista rejilla' });
            if (!l) [45, 60].forEach(function () { card.appendChild(h('div', { class: 'fila', style: 'height:72px;flex-direction:column;align-items:flex-start;justify-content:center' }, sk('width:45%;height:14px'), sk('width:60%;height:10px'))); });
            else if (!l.length) card.appendChild(h('div', { class: 'vacio', style: 'height:72px' }, 'Aún no tiene expedientes contigo'));
            else l.forEach(function (e) {
                var est = estadoDe(e), col = estadoColor(est);
                card.appendChild(boton({ class: 'fila t-s', style: 'height:72px', onclick: function () { ir('/exp/' + e.id); } },
                    h('div', { class: 'grow col g3' }, h('b', { class: 'clip', style: 'font-size:16px;font-weight:700' }, e.moto || 'Expediente'),
                        h('span', { class: 'clip muted', style: 'font-size:13px' }, codigo(e.id) + ' · ' + fechaLarga(e.fecha))),
                    pill(estadoEtq(est), col[0], col[1], 'h28'), icon('ChevronRight', 18, 'var(--muted)', 2.2)));
            });
            return h('div', { class: 'col g10' }, h('h2', { class: 'seccion' }, 'Sus expedientes'), card);
        }
        function cargarExpedientes(partnerId) {
            Datos.cargar().then(function (l) {
                if (!vista.viva || !s.existente || s.existente.id !== partnerId) return;
                s.expedientes = l.filter(function (e) { return e.cliente.id === partnerId; }).sort(function (a, b) { return a.fecha < b.fecha ? 1 : -1; });
                pinta();
            }, function () { if (vista.viva) { s.expedientes = []; pinta(); } });
        }
        function consultar() {
            if (consultando || !docValido(s.tipo, s.documento)) return;
            input.blur();
            consultando = true; limpiar(); pinta();
            var sistema = s.tipo === 'dni' ? 'RENIEC' : 'Migraciones', documento = s.documento;
            api('/adt/v1/clientes/consultar-documento', { documento: documento }).then(function (r) {
                consultando = false;
                if (!vista.viva) return;
                if (r.estado === 'existente') {
                    s.existente = r.cliente_existente || null; s.enCurso = r.expediente_en_curso || null;
                    if (s.existente) cargarExpedientes(s.existente.id);
                    else s.docError = r.mensaje || 'Este documento ya está registrado';
                    pinta();
                } else if (r.estado === 'encontrado') {
                    // Otro documento: se parte de cero para no arrastrar datos del cliente anterior.
                    var base = s.docCliente === documento ? s.cli : clienteVacio('crear');
                    base.partnerId = null; base.docVerificado = false; base.tipo = s.tipo; base.documento = documento;
                    base.nombres = r.nombres || ''; base.apellidoPaterno = r.apellido_paterno || ''; base.apellidoMaterno = r.apellido_materno || '';
                    base.nationality = (r.tipo === 'dni' || s.tipo === 'dni') ? 'peruana' : (base.nationality !== 'peruana' ? base.nationality : '');
                    if (!base.street) base.street = r.direccion || '';
                    if (!base.distrito) { var u = ubicacionDe(r); if (u) { base.distrito = u.distrito; base.provincia = u.provincia; } }
                    base.sucio = false;
                    s.cli = base; s.docCliente = documento;
                    pinta();
                    ir('/nuevo/cliente');
                } else if (r.estado === 'no_encontrado' || r.estado === 'invalido') {
                    s.docError = 'No encontramos este documento'; pinta();
                } else {
                    pinta(); fallo(new ApiError(r.mensaje || (sistema + ' no responde en este momento. Intenta en unos segundos.')), consultar, sistema);
                }
            }, function (err) { consultando = false; if (vista.viva) { pinta(); fallo(err, consultar, sistema); } });
        }
        input.addEventListener('input', function () {
            var v = input.value.replace(/\D/g, '').slice(0, s.tipo === 'dni' ? 8 : 12);
            input.value = v;
            if (v === s.documento) return;
            s.documento = v; limpiar(); pinta();
        });
        input.addEventListener('keydown', function (e) { if (e.key === 'Enter') consultar(); });

        pintaSeg(); pinta();
        if (s.existente && !s.expedientes) cargarExpedientes(s.existente.id);
        if (!TACTIL && !s.existente) setTimeout(function () { if (vista.viva) input.focus(); }, 250);
        add(page, [h('div', { class: 'doc-izq' }, cabeceraPasos(1, function () { atras('/'); }), h('h1', { class: 'titulo' }, 'Documento'), seg,
            h('div', { class: 'col g8' }, caja, msg), pie), existeEl, h('div', { class: 'spacer' })]);
        return page;
    }

    var ESTADOS_CIVILES = [['soltero', 'Soltero'], ['casado', 'Casado'], ['conviviente', 'Conviviente'], ['divorciado', 'Divorciado'], ['viudo', 'Viudo']];
    var HIJOS = ['0', '1', '2', '3', '4+'];

    /** 3 · Cliente nuevo, o editar los datos de un cliente existente. */
    function pantallaCliente(vista, o) {
        var crear = o.modo === 'crear';
        if (crear && !flujo.docCliente) { ir('/nuevo', true); return null; }
        var s = crear ? flujo.cli : clienteVacio('editar');
        var page = h('div', { class: 'page forma' }), cuerpo = h('div', { class: 'col cuerpo-cli', style: 'gap:24px;flex:1' });
        var guardando = false, opciones = null, C = {};
        var paso = crear || o.paraExpediente ? 2 : null;

        function volver() {
            var salirDeAqui = function () { atras(crear ? '/nuevo' : '/'); };
            if (s.sucio && !guardando) {
                confirmar({ title: crear ? '¿Salir del registro?' : '¿Salir sin guardar?', body: 'Los datos que escribiste no se guardarán.', cancel: 'Seguir aquí', ok: 'Salir', onConfirm: salirDeAqui });
            } else salirDeAqui();
        }
        function esCe() { return s.tipo === 'ce'; }
        function validar() {
            var e = {};
            if (!s.docVerificado && !crear) {
                if (!s.nombres.trim()) e.nombre_completo = 'Ingresa los nombres';
                if (!s.apellidoPaterno.trim()) e.apellido_paterno = 'Ingresa el apellido paterno';
                if (!esCe() && !s.apellidoMaterno.trim()) e.apellido_materno = 'Ingresa el apellido materno';
            }
            var m = Tel.errorCelular(s.mobile); if (m) e.mobile = m;
            m = Tel.errorFijo(s.phone); if (m) e.phone = m;
            if (s.email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(s.email)) e.email = 'Correo no válido';
            if (esCe() && (!s.nationality || s.nationality === 'peruana')) e.nationality = 'Elige la nacionalidad';
            if (!s.occupation) e.occupation = 'Elige una ocupación';
            if (!s.distrito) e.l10n_pe_district = 'Elige un distrito';
            if (!s.street.trim()) e.street = 'Ingresa la dirección';
            return e;
        }
        function editar(campo) { s.sucio = true; if (C[campo]) C[campo].error(null); }
        function validarCampo(campo) { if (C[campo]) C[campo].error(validar()[campo] || null); }
        function mostrarErrores(errores) {
            Object.keys(C).forEach(function (k) { C[k].error(errores[k] || null); });
            var primero = Object.keys(errores).filter(function (k) { return C[k]; })[0];
            if (primero) C[primero].el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
        var btn = btnPrimario(!crear && !o.paraExpediente ? 'Guardar' : 'Continuar', guardar, { loadingText: 'Guardando' });

        function guardar() {
            if (guardando) return;
            var errores = validar();
            if (Object.keys(errores).length) { mostrarErrores(errores); return; }
            var yaRegistrado = crear && s.partnerId != null;
            if (yaRegistrado && !s.sucio) { abrirMoto(s.partnerId); return; }
            var datos = {
                mobile: s.mobile, occupation: s.occupation || null, marital_status: s.maritalStatus || null, children_count: s.childrenCount || null,
                phone: s.phone || null, email: s.email || null, street: s.street.trim() || null, street2: s.street2.trim() || null,
                ubigeo: s.distrito ? s.distrito.codigo : null
            };
            if (!s.docVerificado) {
                datos.document_number = s.documento; datos.nombre_completo = s.nombres.trim();
                datos.apellido_paterno = s.apellidoPaterno.trim(); datos.apellido_materno = s.apellidoMaterno.trim();
            }
            if (esCe() && s.nationality) datos.nationality = s.nationality;
            Object.keys(datos).forEach(function (k) { if (datos[k] == null) delete datos[k]; });
            guardando = true; btn.cargando(true);
            var actualiza = s.partnerId != null && (!crear || yaRegistrado);
            (actualiza ? api('/adt/v1/clientes/actualizar', { partner_id: s.partnerId, datos: datos }) : api('/adt/v1/clientes/crear', { datos: datos })).then(function (c) {
                guardando = false; btn.cargando(false);
                aplicarCliente(s, c); s.sucio = false;
                Datos.cargar().then(nada, nada);
                if (!vista.viva) return;
                if (crear) { toast(yaRegistrado ? 'Datos actualizados' : 'Cliente registrado'); abrirMoto(s.partnerId); }
                else if (o.paraExpediente) { toast('Datos actualizados'); abrirMoto(s.partnerId); }
                else { toast('Datos actualizados'); atras('/'); }
            }, function (err) {
                guardando = false; btn.cargando(false);
                if (!vista.viva) return;
                var campos = {};
                Object.keys(err.campos || {}).forEach(function (k) { if (err.campos[k]) campos[k] = err.campos[k]; });
                var oculto = Object.keys(campos).filter(function (k) { return !C[k]; })[0];
                if (Object.keys(campos).length) mostrarErrores(campos);
                if (oculto) toast(campos[oculto]);
                else if (!Object.keys(campos).length) fallo(err, guardar);
            });
        }

        function construir() {
            C = {};
            cuerpo.replaceChildren();
            var secs = h('div', { class: 'secciones' });
            if (s.docVerificado || crear) {
                cuerpo.appendChild(h('div', { class: 'identidad' },
                    h('div', { class: 'row between' }, h('span', { style: 'font-size:14px;font-weight:600;color:var(--primary-on-dark);letter-spacing:1px' }, (esCe() ? 'CE ' : 'DNI ') + s.documento),
                        pill(esCe() ? 'Migraciones' : 'RENIEC', 'rgba(255,255,255,.16)', '#fff', '', 'Check')),
                    h('h2', { style: 'font-size:21px;font-weight:800;line-height:1.25' }, [s.nombres, s.apellidoPaterno, s.apellidoMaterno].filter(Boolean).join(' '))));
            } else {
                C.nombre_completo = campoTexto({ label: 'Nombres', placeholder: 'Nombres', value: s.nombres, onInput: function (v) { s.nombres = v; editar('nombre_completo'); }, onBlur: function () { validarCampo('nombre_completo'); } });
                C.apellido_paterno = campoTexto({ label: 'Apellido paterno', value: s.apellidoPaterno, onInput: function (v) { s.apellidoPaterno = v; editar('apellido_paterno'); }, onBlur: function () { validarCampo('apellido_paterno'); } });
                C.apellido_materno = campoTexto({ label: 'Apellido materno', value: s.apellidoMaterno, onInput: function (v) { s.apellidoMaterno = v; editar('apellido_materno'); }, onBlur: function () { validarCampo('apellido_materno'); } });
                secs.appendChild(h('div', { class: 'col g14 campos' }, h('h2', { class: 'subtitulo' }, 'Identidad'), C.nombre_completo.el, C.apellido_paterno.el, C.apellido_materno.el));
            }

            C.mobile = campoTelefono({ label: 'Celular', value: s.mobile, onChange: function (v) { s.mobile = v; editar('mobile'); C.mobile.valido(v && !Tel.errorCelular(v)); }, onBlur: function () { if (s.mobile) validarCampo('mobile'); } });
            C.mobile.valido(s.mobile && !Tel.errorCelular(s.mobile));
            C.phone = campoTelefono({ label: 'Teléfono fijo', optional: true, fijo: true, value: s.phone, onChange: function (v) { s.phone = v; editar('phone'); }, onBlur: function () { validarCampo('phone'); } });
            C.email = campoTexto({ label: 'Correo', optional: true, placeholder: 'nombre@correo.com', type: 'email', inputmode: 'email', value: s.email, onInput: function (v) { s.email = v.trim(); editar('email'); }, onBlur: function () { validarCampo('email'); } });
            secs.appendChild(h('div', { class: 'col g14 campos' }, h('h2', { class: 'subtitulo' }, 'Contacto'), C.mobile.el, C.phone.el, C.email.el));

            function nombreDe(lista, cod) { var x = (lista || []).filter(function (i) { return i.codigo === cod; })[0]; return x ? x.nombre : ''; }
            var personales = h('div', { class: 'col g14 campos' }, h('h2', { class: 'subtitulo' }, 'Datos personales'));
            if (esCe()) {
                C.nationality = campoSelect({ label: 'Nacionalidad', value: nombreDe(opciones && opciones.nationality, s.nationality), onClick: function () {
                    elegir({ title: 'Nacionalidad', selectedId: s.nationality,
                        options: Catalogos.cargarOpciones().then(function (op) { return op.nationality.filter(function (i) { return i.codigo !== 'peruana'; }).map(function (i) { return { id: i.codigo, name: i.nombre }; }); }),
                        onPick: function (op) { s.nationality = op.id; editar('nationality'); C.nationality.set(op.name); } });
                } });
                personales.appendChild(C.nationality.el);
            }
            C.occupation = campoSelect({ label: 'Ocupación', value: nombreDe(opciones && opciones.occupation, s.occupation) || s.occupation, onClick: function () {
                elegir({ title: 'Ocupación', selectedId: s.occupation,
                    options: Catalogos.cargarOpciones().then(function (op) { return op.occupation.map(function (i) { return { id: i.codigo, name: i.nombre }; }); }),
                    onPick: function (op) { s.occupation = op.id; editar('occupation'); C.occupation.set(op.name); } });
            } });
            var civiles = opciones && opciones.marital_status && opciones.marital_status.length ? opciones.marital_status.map(function (i) { return [i.codigo, i.nombre]; }) : ESTADOS_CIVILES;
            var civil = grupoChips('Estado civil', civiles, s.maritalStatus, function (v, actual) { s.maritalStatus = actual === v ? '' : v; s.sucio = true; return s.maritalStatus; });
            var hijos = opciones && opciones.children_count && opciones.children_count.length ? opciones.children_count.map(function (i) { return i.codigo; }) : HIJOS;
            var vHijos = h('span', { class: 'v' }), menos = boton({ class: 't-l', 'aria-label': 'Quitar un hijo', onclick: function () { mover(-1); } }, '−'), mas = boton({ class: 'mas t-l', 'aria-label': 'Agregar un hijo', onclick: function () { mover(1); } }, '+');
            function idxHijos() { return Math.max(0, hijos.indexOf(s.childrenCount)); }
            function pintaHijos() { var i = idxHijos(); vHijos.textContent = hijos[i]; menos.disabled = i <= 0; mas.disabled = i >= hijos.length - 1; }
            function mover(d) { var i = idxHijos() + d; if (i < 0 || i >= hijos.length) return; s.childrenCount = hijos[i]; s.sucio = true; pintaHijos(); }
            pintaHijos();
            add(personales, [C.occupation.el, civil.el, h('div', { class: 'contador' }, h('span', { class: 'n' }, 'Hijos'), h('div', { class: 'row g4' }, menos, vHijos, mas))]);
            secs.appendChild(personales);

            C.l10n_pe_district = campoSelect({ label: 'Distrito', value: s.distrito && titulo(s.distrito.nombre), secondary: s.provincia && titulo(s.provincia), onClick: function () {
                elegir({ title: 'Distrito', selectedId: s.distrito && s.distrito.codigo, options: Catalogos.cargarDistritos(),
                    onPick: function (op) { s.distrito = { codigo: op.id, nombre: op.name }; s.provincia = (op.where || '').split(' · ')[0]; editar('l10n_pe_district'); C.l10n_pe_district.set(op.name, s.provincia); } });
            } });
            C.street = campoTexto({ label: 'Dirección', placeholder: 'Calle y número', value: s.street, onInput: function (v) { s.street = v; editar('street'); }, onBlur: function () { if (s.street) validarCampo('street'); } });
            secs.appendChild(h('div', { class: 'col g14 campos' }, h('h2', { class: 'subtitulo' }, 'Domicilio'), C.l10n_pe_district.el, C.street.el));
            add(cuerpo, [secs, h('div', { class: 'spacer' }), btn.el]);
        }
        function esqueleto() {
            cuerpo.replaceChildren(sk('height:104px;border-radius:22px'), sk('height:56px;border-radius:14px'), sk('height:56px;border-radius:14px'), sk('height:56px;border-radius:14px'));
        }
        function cargar() {
            esqueleto();
            api('/adt/v1/clientes/obtener', { partner_id: o.partnerId }).then(function (c) {
                if (!vista.viva) return;
                aplicarCliente(s, c); construir();
            }, function (err) { if (vista.viva) fallo(err, cargar); });
        }
        Catalogos.cargarOpciones().then(function (op) {
            opciones = op;
            if (!vista.viva || !C.occupation) return;
            // Los nombres de las listas llegan después de pintar: se completan sin tocar lo escrito.
            var x = op.occupation.filter(function (i) { return i.codigo === s.occupation; })[0];
            if (x) C.occupation.set(x.nombre);
            if (C.nationality) { x = op.nationality.filter(function (i) { return i.codigo === s.nationality; })[0]; if (x) C.nationality.set(x.nombre); }
        }, nada);
        Catalogos.cargarDistritos().then(nada, nada);
        if (crear) construir(); else cargar();
        add(page, [cabeceraPasos(paso, volver), h('h1', { class: 'titulo' }, 'Cliente'), cuerpo]);
        return page;
    }

    // ───────────────────────── 4 · Expediente ─────────────────────────

    function abrirPdf(expId, btns) {
        // La pestaña se abre con el clic (si no, el navegador la bloquea) y se llena al llegar el PDF.
        var w = window.open('', '_blank');
        if (w) w.document.write('<title>Expediente</title><p style="font:16px system-ui;padding:24px;color:#5B6077">Generando PDF…</p>');
        btns.forEach(function (b) { b.cargando(true); });
        api('/adt_expedientes/mobile/expediente/download_pdf', { expediente_id: expId }).then(function (d) {
            btns.forEach(function (b) { b.cargando(false); });
            var bin = atob(d.content_base64), bytes = new Uint8Array(bin.length);
            for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
            var mime = d.mimetype || 'application/pdf';
            var url = URL.createObjectURL(new Blob([bytes], { type: mime }));
            if (w && mime === 'application/pdf') w.location.href = url;
            else {
                if (w) w.close();
                var a = h('a', { href: url, download: d.filename || ('Expediente_' + expId + '.pdf') });
                document.body.appendChild(a); a.click(); a.remove();
            }
            setTimeout(function () { URL.revokeObjectURL(url); }, 120000);
        }, function (err) {
            if (w) w.close();
            btns.forEach(function (b) { b.cargando(false); });
            fallo(err, null);
        });
    }

    function pantallaExpediente(vista, id, reqId) {
        var cuerpo = h('div', { class: 'col', style: 'gap:20px' });
        var pdf = btnPrimario('Ver resumen PDF', function () { abrirPdf(id, [pdf]); }, { cls: 'h56', icono: 'Doc', iconoStroke: 2, loadingText: 'Generando PDF' });
        var completoAntes = null, avisado = false;

        function pinta() {
            var e = Datos.exp(id);
            cuerpo.replaceChildren();
            if (!e) { add(cuerpo, [sk('height:190px;border-radius:24px'), sk('height:380px;border-radius:22px')]); return; }
            var reqs = requisitosDe(e), obl = obligatorios(reqs), hechos = obl.filter(function (r) { return r.estado === 'completo'; }).length;
            cuerpo.appendChild(h('div', { class: 'exp-card' },
                h('div', { class: 'row between' }, h('span', { style: 'font-size:13px;font-weight:700;color:var(--primary-on-dark);letter-spacing:1.5px' }, codigo(e.id)),
                    pill(estadoEtq(estadoDe(e)), 'rgba(255,255,255,.16)', '#fff')),
                h('div', { class: 'col g4' }, h('h2', { style: 'font-size:21px;font-weight:800;line-height:1.25' }, e.cliente.name),
                    (e.moto || e.precio) && h('span', { style: 'font-size:14px;font-weight:500;color:var(--primary-on-dark)' }, [e.moto, e.precio].filter(Boolean).join(' · '))),
                h('div', { class: 'col g8' },
                    segmentos(obl.map(function (r) { return r.estado === 'completo' ? '#fff' : r.estado === 'parcial' ? 'var(--warning-on-dark)' : 'rgba(255,255,255,.22)'; }), 5),
                    h('span', { style: 'font-size:13px;font-weight:600;color:var(--primary-on-dark)' }, hechos + ' de ' + obl.length + ' completos'))));
            // El resumen va arriba, bajo la tarjeta: al final de la lista de requisitos quedaba fuera de la vista.
            cuerpo.appendChild(pdf.el);
            if (e.state === 'rechazado' && e.motivoRechazo) cuerpo.appendChild(h('div', { class: 'aviso rojo' }, h('b', null, 'Motivo del rechazo'), h('span', null, e.motivoRechazo)));
            var card = h('div', { class: 'lista r22' });
            reqs.forEach(function (r, i) {
                var n = r.estado === 'completo' ? h('span', { class: 'num ok' }, icon('Check', 18, '#fff', 3.4)) : h('span', { class: 'num' + (r.estado === 'parcial' ? ' parcial' : '') }, i + 1);
                var et = r.estado === 'completo' ? h('span', { class: 'nowrap', style: 'font-size:12px;font-weight:700;color:var(--success-text)' }, r.etiqueta)
                    : r.estado === 'parcial' ? h('span', { class: 'nowrap', style: 'font-size:12px;font-weight:700;color:var(--warning-text);background:var(--warning-soft);border-radius:12px;padding:5px 9px' }, r.etiqueta)
                        : h('span', { class: 'nowrap muted', style: 'font-size:12px;font-weight:700' }, r.etiqueta);
                card.appendChild(boton({ class: 'fila t-s' + (r.id === reqId ? ' activa' : ''), 'aria-current': r.id === reqId ? 'true' : null, style: 'height:76px;animation-delay:' + i * 40 + 'ms', onclick: function () {
                    if (r.id === reqId) return;
                    // En escritorio se cambia de requisito sin apilar historial: «atrás» vuelve al inicio.
                    if (r.id === 'datos') ir('/cliente/' + e.cliente.id); else ir('/exp/' + id + '/' + r.id, ANCHO.matches && !!reqId);
                } }, n, h('div', { class: 'grow col g2' }, h('b', { class: 'clip', style: 'font-size:15px;font-weight:700' }, r.titulo), h('span', { class: 'clip muted', style: 'font-size:13px' }, r.sub)),
                    et, icon('ChevronRight', 18, 'var(--chevron)', 2.2)));
            });
            add(cuerpo, [h('div', { class: 'col g10' }, h('h2', { class: 'seccion' }, 'Requisitos'), card)]);

            var completo = (porCompletar(e.state) || (e.state || 'por_revisar') === 'por_revisar') && todoCompleto(e);
            if (completo && completoAntes === false && !avisado) { avisado = true; expedienteCompleto(e); }
            completoAntes = todoCompleto(e);
        }
        function expedienteCompleto(e) {
            var n = obligatorios(requisitosDe(e)).length;
            var b = btnPrimario('Ver resumen PDF', function () { abrirPdf(id, [b]); }, { cls: 'h56', icono: 'Doc', iconoStroke: 2, loadingText: 'Generando PDF' });
            var c = sheet('centro', [
                h('div', { class: 'circulo', style: 'width:100px;height:100px;border-radius:50px;background:var(--success-soft)' },
                    h('div', { class: 'circulo', style: 'width:80px;height:80px;border-radius:40px;background:var(--success)' }, icon('Check', 40, '#fff', 3))),
                h('div', { class: 'col g6' }, h('h2', { style: 'font-size:24px' }, 'Expediente completo'), h('p', null, [e.cliente.name, e.moto].filter(Boolean).join(' · ') + '\n' + n + ' de ' + n + ' requisitos')),
                h('div', { class: 'col g6', style: 'width:100%;margin-top:6px' }, b.el, boton({ class: 'btn-txt t', onclick: function () { c.cerrar(); irInicio(); } }, 'Volver al inicio'))
            ]);
        }
        function cargar() {
            Datos.cargar().then(function () {
                if (!vista.viva) return;
                var e = Datos.exp(id);
                if (!e) { fallo(new ApiError('Expediente no encontrado'), null); return; }
                if (!reqId && ANCHO.matches) { ir('/exp/' + id + '/' + primerRequisito(e), true, true); return; }
                pinta();
            }, function (err) { if (vista.viva) fallo(err, cargar); });
        }
        function alCambiar() { if (vista.viva && Datos.exp(id)) pinta(); }
        Datos.oyentes.push(alCambiar);
        vista.alSalir(function () { Datos.oyentes.splice(Datos.oyentes.indexOf(alCambiar), 1); });
        function alSubir(clave) { if (clave.exp === id) cargar(); }
        Subidas.alTerminar.push(alSubir);
        vista.alSalir(function () { Subidas.alTerminar.splice(Subidas.alTerminar.indexOf(alSubir), 1); });
        var e0 = Datos.exp(id);
        if (e0) completoAntes = todoCompleto(e0);
        pinta(); cargar();
        return h('div', { class: 'page g20 panel-exp' },
            h('div', { class: 'topbar' }, atrasBtn(irInicio, 'Volver al inicio'), h('h1', { style: 'font-size:17px;font-weight:700' }, 'Expediente'), h('span', { class: 'hueco' })),
            cuerpo);
    }

    // ───────────────────────── 4a · Requisitos ─────────────────────────

    var VINCULOS = [['conyuge', 'Cónyuge / pareja'], ['padre_madre', 'Padre / madre'], ['hijo', 'Hijo(a)'], ['hermano', 'Hermano(a)'], ['tio', 'Tío(a)'],
        ['primo', 'Primo(a)'], ['suegro', 'Suegro(a)'], ['cunado', 'Cuñado(a)'], ['familiar', 'Otro familiar'], ['amigo', 'Amigo(a)'], ['vecino', 'Vecino(a)'],
        ['colega', 'Compañero(a) de trabajo'], ['jefe', 'Jefe / empleador'], ['arrendador', 'Arrendador'], ['otro', 'Otro']];

    function pantallaRequisito(vista, expId, reqId) {
        var cuerpo = h('div', { class: 'col req-cuerpo', style: 'gap:18px' }), cabecera = h('span', { class: 'muted', style: 'font-size:14px;font-weight:700' });
        var tituloEl = h('h1', { style: 'font-size:26px;font-weight:800' }), subEl = h('p', { class: 'muted', style: 'font-size:15px' });
        var pie = h('div', { class: 'col g10 pie' }), guardarCont = h('div', { class: 'guardar' });
        var pendientes = {}, guardando = false, fotos = {}, construido = false, alAplicar = [];
        var volver = function () { atras('/exp/' + expId); };

        var guardarBtn = btnPrimario('Guardar', guardar, { loadingText: 'Guardando' });
        guardarCont.appendChild(h('div', null, guardarBtn.el));
        function marcar(campo, valor) { pendientes[campo] = valor; guardarCont.classList.add('on'); }
        function hayPendientes() { return Object.keys(pendientes).length > 0; }
        vista.pendiente = hayPendientes;
        var validarAntes = null;
        function guardar() {
            if (guardando || !hayPendientes()) return;
            if (validarAntes && !validarAntes()) return;
            var vals = {};
            Object.keys(pendientes).forEach(function (k) { vals[k] = pendientes[k] === '' ? false : pendientes[k]; });
            guardando = true; guardarBtn.cargando(true);
            Datos.actualizar(expId, vals).then(function () {
                guardando = false; guardarBtn.cargando(false);
                pendientes = {}; guardarCont.classList.remove('on');
                toast('Cambios guardados');
                recargar();
            }, function (err) { guardando = false; guardarBtn.cargando(false); if (vista.viva) fallo(err, guardar); });
        }

        function eliminar(kind) {
            return function (field) {
                var k = expId + '|' + field, p;
                if (kind === 'adicional') p = api('/adt_expedientes/mobile/expediente/upload_document', { expediente_id: expId, field_name: field, file_base64: null });
                else { var vals = {}; vals[field] = false; p = Datos.actualizar(expId, vals); }
                p.then(function () {
                    Subidas.descartar(k);
                    var e = Datos.exp(expId);
                    if (e && e.f[field]) e.f[field].present = false;
                    if (fotos[field]) fotos[field].actualizar(doc(null));
                    toast('Foto eliminada'); recargar();
                }, function (err) { fallo(err, null); });
            };
        }
        function foto(e, tituloTxt, field, art, kind) {
            var t = tarjetaFoto({ title: tituloTxt, exp: expId, field: field, kind: kind, art: art, doc: e.f[field], onDelete: eliminar(kind) }, vista);
            fotos[field] = t;
            return t.el;
        }

        function construir(e) {
            construido = true;
            var reqs = requisitosDe(e), obl = obligatorios(reqs);
            var idx = obl.map(function (r) { return r.id; }).indexOf(reqId), i = reqs.map(function (r) { return r.id; }).indexOf(reqId);
            if (i < 0) { ir('/exp/' + expId, true); return; }
            cabecera.textContent = reqId === 'entrega' ? 'Entrega final' : idx >= 0 ? 'Requisito ' + (idx + 1) + ' de ' + obl.length : 'Opcional';
            var sig = reqs[i + 1];
            pie.replaceChildren(guardarCont, sig
                ? boton({ class: 'btn-out t', onclick: function () { irSiguiente(sig); } }, h('span', null, 'Siguiente: ' + sig.titulo), icon('ChevronRight', 18, null, 2.4))
                : boton({ class: 'btn-out t', onclick: volver }, h('span', null, 'Volver al expediente')));
            cuerpo.replaceChildren();
            SECCIONES[reqId](e);
        }
        function irSiguiente(sig) {
            ir(sig.id === 'datos' ? '/cliente/' + Datos.exp(expId).cliente.id : '/exp/' + expId + '/' + sig.id, true);
        }
        function cabeza(t, sub) { tituloEl.textContent = t; subEl.textContent = sub; }
        function nota(texto) { return h('div', { class: 'aviso' }, icon('AlertCircle', 22, 'var(--warning-text)', 2.2), h('div', null, h('span', null, texto))); }

        var SECCIONES = {
            identidad: function (e) {
                var nombre = primerNombre(e.cliente.name), d = e.tipoDoc === 'ce' ? 'Carné de extranjería' : 'DNI';
                cabeza('Documento de identidad', d + ' físico' + (nombre ? ' de ' + nombre : '') + ', por ambos lados');
                if (!e.tipoDoc) { cuerpo.appendChild(nota(e.identidadPendiente || 'Registra el número de documento o la nacionalidad del cliente.')); return; }
                add(cuerpo, [foto(e, 'Frente', 'foto_' + e.tipoDoc + '_frente', 'frente'), foto(e, 'Reverso', 'foto_' + e.tipoDoc + '_reverso', 'reverso')]);
            },
            licencia: function (e) {
                cabeza('Licencia de conducir', 'Vigente, por ambos lados');
                add(cuerpo, [foto(e, 'Frente', 'foto_licencia', 'frente'), foto(e, e.licenciaReversoObligatorio ? 'Reverso' : 'Reverso (opcional)', 'foto_licencia_reverso', 'reverso')]);
            },
            recibo: function (e) {
                cabeza('Recibo de luz o agua', 'De los últimos 2 meses, con la dirección visible');
                cuerpo.appendChild(foto(e, 'Recibo', 'foto_recibo'));
            },
            sentinel: function (e) {
                cabeza('Sentinel', 'Captura del score y de las deudas');
                add(cuerpo, [foto(e, 'Score', 'foto_sentinel_1'), foto(e, 'Deudas', 'foto_sentinel_2')]);
            },
            ingresos: function (e) {
                cabeza('Ingresos y ocupación', e.mototaxi ? 'Mototaxista: moto, SOAT y tarjeta de propiedad' : 'Boletas, estado de cuenta o fotos del trabajo');
                var datos = h('div', { class: 'col g14 campos' }, h('h2', { class: 'subtitulo' }, 'Datos'));
                function texto(campo, label, extra) {
                    return campoTexto(Object.assign({ label: label, value: e.v[campo], onInput: function (v) { marcar(campo, v); } }, extra)).el;
                }
                if (e.mototaxi) {
                    add(datos, [texto('ganancia_diaria_mensual', 'Ganancia diaria o mensual', { placeholder: 'S/ 0', inputmode: 'decimal' }),
                        campoTiempo('Tiempo trabajando', e.v.tiempo_trabajando, function (v) { marcar('tiempo_trabajando', v); }).el,
                        texto('moto_empresa', 'Empresa asociada', { optional: true, placeholder: 'Nombre de la empresa' }),
                        grupoChips('La moto es', [['propia', 'Propia'], ['alquilada', 'Alquilada']], e.v.moto_propiedad, function (v) { marcar('moto_propiedad', v); return v; }).el]);
                } else {
                    add(datos, [texto('ganancia_diaria_mensual_no', 'Ganancia diaria o mensual', { placeholder: 'S/ 0', inputmode: 'decimal' }),
                        campoTiempo('Tiempo trabajando', e.v.tiempo_trabajando_no, function (v) { marcar('tiempo_trabajando_no', v); }).el]);
                }
                add(cuerpo, [datos, h('h2', { class: 'subtitulo' }, 'Fotos')]);
                (e.mototaxi
                    ? [['foto_moto', 'Foto de la moto'], ['foto_soat', 'SOAT'], ['foto_tarjeta_propiedad_frente', 'Tarjeta de propiedad · frente', 'frente'], ['foto_tarjeta_propiedad_reverso', 'Tarjeta de propiedad · reverso', 'reverso']]
                    : [['foto_lugar_trabajo', 'Lugar de trabajo'], ['foto_lugar_negocio', 'Lugar de negocio'], ['foto_boletas', 'Boletas de pago'], ['foto_estado_cuenta', 'Estado de cuenta']]
                ).forEach(function (x) { cuerpo.appendChild(foto(e, x[1], x[0], x[2])); });
            },
            vivienda: function (e) {
                cabeza('Domicilio y vivienda', 'Dónde vive y fotos de la casa');
                var tipo = e.v.tipo_vivienda, contacto = e.v.propietario_contacto;
                var duenio = campoTelefono({ label: 'Celular del dueño', value: contacto, onChange: function (v) { contacto = v; marcar('propietario_contacto', v); duenio.error(v ? Tel.errorFijo(v) : null); } });
                var contrato = foto(e, 'Contrato de alquiler', 'foto_contrato_alquiler');
                function alquiler() { var a = tipo === 'alquilada'; duenio.el.classList.toggle('hidden', !a); contrato.classList.toggle('hidden', !a); }
                add(cuerpo, [h('div', { class: 'col g14 campos' }, h('h2', { class: 'subtitulo' }, 'Vivienda'),
                    grupoChips('Tipo de vivienda', [['propia', 'Propia'], ['alquilada', 'Alquilada'], ['familiar', 'Familiar']], tipo, function (v) { tipo = v; marcar('tipo_vivienda', v); alquiler(); return v; }).el,
                    campoTiempo('Tiempo viviendo ahí', e.v.tiempo_viviendo, function (v) { marcar('tiempo_viviendo', v); }).el, duenio.el),
                    h('h2', { class: 'subtitulo' }, 'Fotos'), foto(e, 'Ubicación actual', 'foto_ubicacion_actual'), foto(e, 'Fachada del domicilio', 'foto_fachada_domicilio'), contrato]);
                alquiler();
                validarAntes = function () {
                    var m = tipo === 'alquilada' && contacto ? Tel.errorFijo(contacto) : null;
                    duenio.error(m);
                    if (m) duenio.el.scrollIntoView({ behavior: 'smooth', block: 'center' });
                    return !m;
                };
            },
            referencias: function (e) {
                cabeza('Referencias', '4 personas que conozcan al cliente');
                var campos = [];
                e.refs.forEach(function (r0) {
                    var r = { name: r0.name, phone: r0.phone, vinculo: r0.vinculo };
                    var est = h('span', { style: 'font-size:13px;font-weight:700' });
                    function pintaEstado() { var ok = !!(r.name.trim() && r.phone); est.textContent = ok ? 'Lista' : 'Pendiente'; est.style.color = ok ? 'var(--success-text)' : 'var(--warning-text)'; }
                    var tel = campoTelefono({ label: 'Celular', value: r.phone, onChange: function (v) { r.phone = v; marcar('ref_' + r0.n + '_phone', v); tel.error(v ? Tel.errorFijo(v) : null); pintaEstado(); } });
                    campos.push({ tel: tel, r: r });
                    pintaEstado();
                    cuerpo.appendChild(h('div', { class: 'ref' },
                        h('div', { class: 'row between' }, h('h2', { style: 'font-size:16px;font-weight:700' }, 'Referencia ' + r0.n), est),
                        campoTexto({ label: 'Nombre', placeholder: 'Nombre y apellido', value: r.name, onInput: function (v) { r.name = v; marcar('ref_' + r0.n + '_name', v); pintaEstado(); } }).el,
                        tel.el,
                        grupoChips('Vínculo', VINCULOS, r.vinculo, function (v) { r.vinculo = v; marcar('ref_' + r0.n + '_vinculo', v); return v; }).el));
                });
                validarAntes = function () {
                    var mal = campos.filter(function (c) { var m = c.r.phone ? Tel.errorFijo(c.r.phone) : null; c.tel.error(m); return m; })[0];
                    if (mal) mal.tel.el.scrollIntoView({ behavior: 'smooth', block: 'center' });
                    return !mal;
                };
            },
            beneficiario: function (e) {
                cabeza('Beneficiario', 'Opcional · quien recibe la moto si el cliente no puede');
                var celular = e.v.beneficiario_celular, parentesco = e.v.beneficiario_parentesco;
                var tel = campoTelefono({ label: 'Celular', value: celular, onChange: function (v) { celular = v; marcar('beneficiario_celular', v); tel.error(null); } });
                var sel = campoSelect({ label: 'Parentesco', value: e.v.beneficiario_parentesco_label, onClick: function () {
                    elegir({ title: 'Parentesco', selectedId: parentesco,
                        options: Catalogos.cargarParentescos().then(function (l) { return l.map(function (x) { return { id: x.value, name: x.label }; }); }),
                        onPick: function (op) { parentesco = op.id; sel.set(op.name); marcar('beneficiario_parentesco', op.id); } });
                } });
                Catalogos.cargarParentescos().then(function (l) {
                    var x = l.filter(function (i) { return i.value === parentesco; })[0];
                    if (x && vista.viva) sel.set(x.label);
                }, nada);
                add(cuerpo, [foto(e, 'Documento del beneficiario', 'foto_beneficiario_documento', 'frente', 'imagen'), h('div', { class: 'col g14' }, tel.el, sel.el)]);
                validarAntes = function () {
                    var m = celular ? Tel.errorCelular(celular, false) : null;
                    tel.error(m);
                    return !m;
                };
            },
            adicionales: function (e) {
                cabeza('Documentos adicionales', 'Opcional · ayudan a aprobar más rápido');
                add(cuerpo, [foto(e, 'Filtro de licencia de conducir', 'archivo_filtro_licencia', null, 'adicional'), foto(e, 'Carta de no adeudo', 'archivo_no_adeudo', null, 'adicional')]);
            },
            entrega: function () {
                cabeza('Entrega de la moto', 'Foto del cliente con la moto, placa y chasis');
                var archivo = null, url = null, placa = '', chasis = '', intento = false, enviando = false;
                var est = h('span', { style: 'font-size:13px;font-weight:700' }), marco = h('div'), errFoto = h('div', { class: 'error hidden' });
                function elegirFoto(camara) { elegirArchivo(camara, function (f) { recortar(f, 'Foto de entrega').then(function (foto) { if (!foto) return; archivo = foto; url = foto; pintaFoto(); }); }); }
                function pintaFoto() {
                    est.textContent = archivo ? 'Lista' : 'Pendiente'; est.style.color = archivo ? 'var(--success-text)' : 'var(--warning-text)';
                    marco.replaceChildren(archivo
                        ? h('div', { class: 'marco', style: 'border-color:var(--border-soft)' }, h('img', { src: url, alt: 'Foto de entrega', style: 'width:100%;height:100%;object-fit:cover' }),
                            h('div', { class: 'abajo' }, boton({ class: 'accion prim t', onclick: function () { elegirFoto(TACTIL); } }, icon('Repeat', 18, null, 2.2), 'Repetir')))
                        : h('div', { class: 'marco vacia', style: 'justify-content:flex-end' }, h('div', { class: 'acciones' }, TACTIL
                            ? [boton({ class: 'cam t', onclick: function () { elegirFoto(true); } }, icon('Camera', 22, null, 2), 'Cámara'), boton({ class: 'gal t', onclick: function () { elegirFoto(false); } }, icon('Gallery', 22, null, 2), 'Galería')]
                            : boton({ class: 'cam t', onclick: function () { elegirFoto(false); } }, icon('Gallery', 22, null, 2), 'Subir foto'))));
                    errores();
                }
                var cPlaca = campoTexto({ label: 'Placa', placeholder: 'Ej. 1234-AB', mayus: true, transformar: function (v) { return v.toUpperCase(); }, onInput: function (v) { placa = v; errores(); } });
                var cChasis = campoTexto({ label: 'Chasis', placeholder: 'Número de chasis', mayus: true, transformar: function (v) { return v.toUpperCase(); }, onInput: function (v) { chasis = v; errores(); } });
                function errores() {
                    ponerError(errFoto, errFoto, intento && !archivo ? 'Sube la foto de entrega' : null);
                    cPlaca.error(intento && !placa.trim() ? 'Ingresa la placa' : null);
                    cChasis.error(intento && !chasis.trim() ? 'Ingresa el chasis' : null);
                }
                var completar = btnPrimario('Completar expediente', function () {
                    intento = true; errores();
                    if (enviando || !(archivo || placa.trim() || chasis.trim())) return;
                    enviando = true; completar.cargando(true);
                    (archivo ? leerImagen(archivo) : Promise.resolve(null)).then(function (dataUrl) {
                        var vals = {};
                        if (dataUrl) vals.foto_entrega = dataUrl.slice(dataUrl.indexOf(',') + 1);
                        if (placa.trim()) vals.placa = placa.trim();
                        if (chasis.trim()) vals.chasis = chasis.trim();
                        return Datos.actualizar(expId, vals);
                    }).then(function () {
                        toast('Entrega registrada');
                        Datos.cargar().then(nada, nada);
                        if (vista.viva) volver();
                    }, function (err) { enviando = false; completar.cargando(false); if (vista.viva) fallo(err instanceof ApiError ? err : new ApiError('No se pudo leer la foto'), null); });
                }, { loadingText: 'Guardando' });
                add(cuerpo, [h('div', { class: 'col g8' }, h('div', { class: 'row between' }, h('b', { style: 'font-size:16px;font-weight:700' }, 'Foto de entrega'), est), marco, errFoto), h('div', { class: 'col g14' }, cPlaca.el, cChasis.el)]);
                pie.replaceChildren(completar.el);
                vista.alSalir(function () { if (url) URL.revokeObjectURL(url); });
                pintaFoto();
            }
        };

        /** Tras subir o guardar: solo se refrescan las fotos (lo que se está escribiendo no se toca). */
        function aplicar(e) {
            Object.keys(fotos).forEach(function (field) { if (e.f[field]) fotos[field].actualizar(e.f[field]); });
            alAplicar.forEach(function (f) { f(e); });
        }
        function recargar() {
            return Datos.cargar().then(function () {
                if (!vista.viva) return;
                var e = Datos.exp(expId);
                if (!e) { fallo(new ApiError('Expediente no encontrado'), null); return; }
                if (!construido) construir(e); else aplicar(e);
            }, function (err) { if (vista.viva) fallo(err, recargar); });
        }
        function alSubir(clave) { if (clave.exp === expId) { toast('Foto guardada'); recargar(); } }
        Subidas.alTerminar.push(alSubir);
        vista.alSalir(function () { Subidas.alTerminar.splice(Subidas.alTerminar.indexOf(alSubir), 1); });

        if (!SECCIONES[reqId]) { ir('/exp/' + expId, true); return null; }
        var e0 = Datos.exp(expId);
        if (e0) construir(e0);
        else {
            add(cuerpo, [0, 1].map(function () { return h('div', { class: 'col g8' }, sk('width:30%;height:16px'), sk('height:200px;border-radius:20px')); }));
            recargar();
        }
        return h('div', { class: 'page g18 req' },
            h('div', { class: 'topbar' }, atrasBtn(function () { conGuardia(volver); }, 'Volver al expediente'), cabecera, h('span', { class: 'hueco' })),
            h('div', { class: 'col g4' }, tituloEl, subEl), cuerpo, h('div', { class: 'spacer' }), pie);
    }

    // ───────────────────────── Arranque ─────────────────────────

    document.body.insertBefore(h('header', { class: 'barra' },
        boton({ class: 'marca t', 'aria-label': 'Ir al inicio', onclick: irInicio }, h('img', { src: '/adt_expedientes/static/img/adt_logo.png', alt: 'ADT' }), h('b', null, 'Expedientes')),
        h('div', { class: 'row g16' }, h('span', { class: 'quien clip' }, USER.name),
            boton({ class: 'salir t', onclick: salir }, icon('Logout', 18, null, 2), 'Cerrar sesión'))), root);
    ANCHO.addEventListener('change', function () { if (/^\/exp\/\d+$/.test(ruta())) pintar(); });

    if (!history.state || typeof history.state.d !== 'number') history.replaceState({ d: 0 }, '', location.hash || '#/');
    pintar();
})();
