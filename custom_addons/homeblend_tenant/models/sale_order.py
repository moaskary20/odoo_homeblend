from odoo import api, fields, models, _
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = ["sale.order", "barcodes.barcode_events_mixin", "homeblend.discount.document.mixin"]

    hb_barcode_input = fields.Char(string="مسح QR / باركود الصنف")

    def _hb_report_lang(self):
        """طباعة عروض الأسعار/أوامر البيع بالعربية حتى يكون PDF من اليمين لليسار."""
        self.ensure_one()
        Lang = self.env["res.lang"]
        if Lang._get_code("ar_001"):
            return "ar_001"
        partner_lang = self.partner_id.lang
        if partner_lang and Lang._get_data(code=partner_lang).direction == "rtl":
            return partner_lang
        return partner_lang or self.env.user.lang

    tenant_id = fields.Many2one(
        "res.partner",
        string="المستأجر",
        domain="[('is_tenant', '=', True)]",
        index=True,
        tracking=True,
        check_company=True,
    )
    tenant_contract_id = fields.Many2one(
        "homeblend.tenant.contract",
        string="عقد المستأجر",
        compute="_compute_tenant_contract_id",
        store=True,
        readonly=False,
    )
    commission_percent = fields.Float(related="tenant_contract_id.commission_percent")
    commission_base = fields.Selection(related="tenant_contract_id.commission_base")

    @api.depends("tenant_id", "company_id", "date_order")
    def _compute_tenant_contract_id(self):
        Contract = self.env["homeblend.tenant.contract"]
        for order in self:
            if order.tenant_id:
                order.tenant_contract_id = Contract.get_active_for_tenant(order.tenant_id, order.company_id)
            else:
                order.tenant_contract_id = False

    @api.onchange("partner_id")
    def _onchange_partner_set_tenant(self):
        if self.partner_id and self.partner_id.is_tenant and not self.tenant_id:
            self.tenant_id = self.partner_id

    @api.model_create_multi
    def create(self, vals_list):
        orders = super().create(vals_list)
        for order in orders:
            term = order.tenant_contract_id.payment_term_id
            if term and not order.payment_term_id:
                order.payment_term_id = term
        orders._hb_apply_global_discount()
        orders._hb_check_discount_limits()
        return orders

    hb_print_discount_amount = fields.Monetary(
        string="الخصم",
        compute="_compute_hb_print_discount_amount",
        currency_field="currency_id",
    )
    hb_print_gross_amount = fields.Monetary(
        string="الإجمالي قبل الخصم",
        compute="_compute_hb_print_discount_amount",
        currency_field="currency_id",
    )
    hb_print_net_amount = fields.Monetary(
        string="الإجمالي بعد الخصم",
        compute="_compute_hb_print_discount_amount",
        currency_field="currency_id",
    )

    def _hb_discount_line_values(self):
        self.ensure_one()
        return [
            (line.discount, line.price_unit, line.product_uom_qty)
            for line in self.order_line
            if not line.display_type
        ]

    def _hb_product_line_records(self):
        self.ensure_one()
        return self.order_line.filtered(lambda line: not line.display_type)

    def _hb_can_edit_global_discount(self):
        self.ensure_one()
        return self.state in ("draft", "sent")

    @api.depends(
        "order_line.discount",
        "order_line.price_unit",
        "order_line.product_uom_qty",
        "amount_untaxed",
        "amount_total",
        "hb_discount_mode",
        "hb_discount_percent",
        "hb_discount_fixed",
    )
    def _compute_hb_print_discount_amount(self):
        for order in self:
            gross, disc, net = order._hb_tax_inclusive_print_totals()
            order.hb_print_gross_amount = gross
            order.hb_print_discount_amount = disc
            order.hb_print_net_amount = net

    def action_confirm(self):
        self._hb_check_discount_pending()
        self._hb_check_discount_limits()
        return super().action_confirm()

    def write(self, vals):
        if self.env.context.get("hb_applying_global_discount"):
            return super().write(vals)
        res = super().write(vals)
        if any(key in vals for key in (
            "order_line", "hb_discount_mode", "hb_discount_percent", "hb_discount_fixed",
        )):
            self._hb_apply_global_discount()
        if any(key in vals for key in (
            "order_line", "hb_discount_approval_state", "hb_discount_mode",
            "hb_discount_percent", "hb_discount_fixed",
        )):
            self._hb_check_discount_limits()
        return res

    def _prepare_invoice(self):
        vals = super()._prepare_invoice()
        vals["tenant_id"] = self.tenant_id.id
        vals["homeblend_contract_id"] = self.tenant_contract_id.id
        vals["hb_discount_mode"] = self.hb_discount_mode
        vals["hb_discount_percent"] = self.hb_discount_percent
        vals["hb_discount_fixed"] = self.hb_discount_fixed
        return vals

    def _create_invoices(self, grouped=False, final=False, date=None):
        moves = super()._create_invoices(grouped=grouped, final=final, date=date)
        moves._hb_split_bearing_invoice()
        return moves

    def on_barcode_scanned(self, barcode):
        self._hb_add_product_by_code(barcode)
        return True

    def action_hb_scan_product(self):
        self.ensure_one()
        if not self.hb_barcode_input:
            raise UserError(_("أدخل أو امسح كود الصنف أولاً."))
        self._hb_add_product_by_code(self.hb_barcode_input)
        self.hb_barcode_input = False
        return True

    def _hb_add_product_by_code(self, code):
        self.ensure_one()
        if self.state not in ("draft", "sent"):
            raise UserError(_("يمكن مسح الأصناف في أمر البيع قبل التأكيد فقط."))
        value = (code or "").strip()
        if not value:
            return
        Product = self.env["product.product"]
        product = Product.search([
            "|",
            ("barcode", "=", value),
            ("default_code", "=", value),
        ], limit=1)
        if not product:
            raise UserError(_("لا يوجد صنف بهذا الكود/الباركود: %s") % value)
        line = self.order_line.filtered(lambda l: l.product_id == product and not l.display_type)[:1]
        if line:
            line.product_uom_qty += 1
        else:
            self.env["sale.order.line"].create({
                "order_id": self.id,
                "product_id": product.id,
                "product_uom_qty": 1,
            })


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    @api.onchange("discount")
    def _onchange_hb_line_discount(self):
        order = self.order_id
        if not order:
            return
        allowed = order._hb_allowed_line_percent(line=self)
        if (self.discount or 0.0) > allowed + 1e-6:
            self.discount = allowed
            return {
                "warning": {
                    "title": _("خصم غير مسموح"),
                    "message": _(
                        "حد الخصم المسموح لك على البند هو %.2f%%. لخصم أكبر أرسل المستند للمدير."
                    ) % allowed,
                }
            }

    def write(self, vals):
        if "discount" in vals and not self.env.context.get("hb_applying_global_discount"):
            self.mapped("order_id")._hb_assert_can_edit_discount()
        res = super().write(vals)
        if self.env.context.get("hb_applying_global_discount"):
            return res
        if any(key in vals for key in ("discount", "price_unit", "product_uom_qty")):
            self.mapped("order_id")._hb_apply_global_discount()
            self.mapped("order_id")._hb_check_discount_limits()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        if not self.env.context.get("hb_applying_global_discount"):
            orders = lines.mapped("order_id").filtered(
                lambda order: order.hb_discount_percent or order.hb_discount_fixed
            )
            orders._hb_apply_global_discount()
            orders._hb_check_discount_limits()
        return lines
