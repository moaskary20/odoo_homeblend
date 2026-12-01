import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { Many2XAutocomplete } from "@web/views/fields/relational_utils";

patch(Many2XAutocomplete.prototype, {
    setup() {
        super.setup(...arguments);
        const openMany2X = this.openMany2X;
        this.openMany2X = (params = {}) => {
            const context = params.context || this.props.context || {};
            const isCustomer =
                this.props.resModel === "res.partner" &&
                (context.res_partner_search_mode === "customer" || context.default_customer_rank);
            if (isCustomer && !params.title) {
                params = { ...params, title: _t("إنشاء عميل") };
            }
            return openMany2X(params);
        };
    },
});
