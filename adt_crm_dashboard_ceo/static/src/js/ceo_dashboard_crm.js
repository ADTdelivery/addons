odoo.define('adt_crm_dashboard_ceo.Dashboard', function (require) {
    'use strict';

    /**
     * Agrega al Dashboard Ejecutivo el embudo comercial de adt_crm: un indicador arriba y
     * una tarjeta con las oportunidades abiertas por etapa.
     */
    var CeoDashboard = require('adt_dashboard_ceo.Dashboard');

    var esc = _.escape;

    CeoDashboard.include({
        _render: function () {
            this._super.apply(this, arguments);
            var crm = this.data.crm;
            if (!crm) { return; }
            this.$('.adt_ceo__kpis').append(this._crmKpiHtml(crm));
            this.$('.adt_cob__grid2').after(
                this._card('Embudo comercial', 'Prospectos y oportunidades en camino a convertirse en ventas',
                    this._crmHtml(crm), 'crm', 'wide'));
        },

        _crmKpiHtml: function (crm) {
            var nivel = crm.sin_contactar || crm.estancadas ? 'warn' : null;
            return '<button type="button" data-area="crm" class="adt_ceo__kpi' + (nivel ? ' adt_ceo__kpi--' + nivel : '') + '">' +
                '<span class="adt_ceo__kpi-label">' + (nivel ? '<i class="adt_cob__icon adt_cob__icon--warn" aria-hidden="true">!</i>' : '') +
                'Oportunidades abiertas</span>' +
                '<span class="adt_ceo__kpi-value">' + crm.abiertas.toLocaleString('es-PE') + '</span>' +
                '<span class="adt_ceo__kpi-sub">' + esc(this._money(crm.monto_abierto, true)) + ' por financiar</span></button>';
        },

        _crmHtml: function (crm) {
            var max = _.max(crm.etapas.map(function (e) { return e.n; })) || 1;
            var barras = '<div class="adt_cob__hbars">' + crm.etapas.map(function (e) {
                return '<div class="adt_cob__hbar"><span class="adt_cob__hbar-label">' + esc(e.nombre) + '</span>' +
                    '<span class="adt_cob__track"><span class="adt_cli__fill--info" style="width:' + (e.n / max * 100) + '%"></span></span>' +
                    '<span class="adt_cob__hbar-val">' + e.n + '</span></div>';
            }).join('') + '</div>';
            var canales = crm.por_canal_30.length ? '<p class="adt_ceo__mini-title">Prospectos por canal (30 días)</p>' +
                '<div class="adt_cob__hbars">' + crm.por_canal_30.map(function (c) {
                    var maxc = crm.por_canal_30[0].n || 1;
                    return '<div class="adt_cob__hbar" data-tip="' + esc('<b>' + c.nombre + '</b><br/>' + c.n + ' prospectos<br/>' + c.ganadas + ' ya compraron') + '">' +
                        '<span class="adt_cob__hbar-label">' + esc(c.nombre) + '</span>' +
                        '<span class="adt_cob__track"><span class="adt_cli__fill--ok" style="width:' + (c.n / maxc * 100) + '%"></span></span>' +
                        '<span class="adt_cob__hbar-val">' + c.n + '</span></div>';
                }).join('') + '</div>' : '<p class="adt_fin__muted">Aún no hay prospectos en los últimos 30 días.</p>';
            var motivos = crm.motivos_perdida_90.length ? '<p class="adt_fin__note">Principales motivos de pérdida (90 días): ' +
                crm.motivos_perdida_90.map(function (m) { return esc(m.motivo) + ' <b>' + m.n + '</b>'; }).join(' · ') + '</p>' : '';
            return '<div class="adt_ceo__flota"><div>' +
                '<p class="adt_ceo__mini-title">Abiertas por etapa</p>' + barras +
                '<div class="adt_cob__facts adt_ceo__facts">' +
                '<div><span>Nuevas (30 días)</span><b>' + crm.nuevas_30 + '</b></div>' +
                '<div><span>Ganadas (30 días)</span><b>' + crm.ganadas_30 + '</b></div>' +
                '<div><span>Conversión (90 días)</span><b>' + Math.round(crm.conversion_90) + '%</b><em>ganadas sobre cerradas</em></div>' +
                '<div><span>Sin contactar</span><b' + (crm.sin_contactar ? ' class="adt_fin__loss-text"' : '') + '>' + crm.sin_contactar + '</b></div>' +
                '<div><span>Estancadas</span><b' + (crm.estancadas ? ' class="adt_fin__loss-text"' : '') + '>' + crm.estancadas + '</b></div>' +
                '</div></div><div>' + canales + motivos + '</div></div>';
        },
    });
});
