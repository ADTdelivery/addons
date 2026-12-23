odoo.define('adt_flota_360.Exito', function () {
    'use strict';

    /**
     * Animación de éxito de ADT: un check verde que se dibuja dentro de su círculo.
     *
     * Es la única confirmación animada del módulo: cualquier vista que termina bien una acción
     * (registrar un pago, crear un contacto…) la reutiliza en lugar de dibujar la suya.
     *
     *   Exito.check()                    solo el check (SVG), para ponerlo en un diseño propio
     *   Exito.html({titulo, detalle})    el check con su título y una línea de detalle
     *
     * Estilos en scss/adt_exito.scss; sin movimiento si el sistema pide reducirlo.
     */
    var esc = _.escape;

    function check() {
        return '<svg class="adt_exito__check" viewBox="0 0 52 52" aria-hidden="true"><circle cx="26" cy="26" r="24"/><path d="M15 27l7.5 7.5L37.5 19"/></svg>';
    }
    function html(o) {
        o = o || {};
        return '<div class="adt_exito" role="status">' + check() + (o.titulo ? '<h2>' + esc(o.titulo) + '</h2>' : '') +
            (o.detalle ? '<p>' + esc(o.detalle) + '</p>' : '') + '</div>';
    }

    return {check: check, html: html};
});
