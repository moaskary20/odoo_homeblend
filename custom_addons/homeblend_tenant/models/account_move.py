from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command


class AccountMove(models.Model):
    _inherit = ["account.move", "barcodes.barcode_events_mixin", "homeblend.discount.document.mixin"]

    hb_barcode_input = fields.Char(string="مسح باركود الصنف")

    tenant_id = fields.Many2one(
        "res.partner",
        string="المستأجر",
        domain="[('is_tenant', '=', True)]",
        index=True,
        tracking=True,
    )
    homeblend_contract_id = fields.Many2one("homeblend.tenant.contract", string="عقد العمولة")
    is_commission_invoice = fields.Boolean(string="فاتورة عمولة Home Blend", copy=False)
    source_sale_invoice_id = fields.Many2one("account.move", string="فاتورة البيع المصدر", copy=False)
    commission_amount = fields.Monetary(string="قيمة العمولة", copy=False)
    commission_invoice_id = fields.Many2one("account.move", string="فاتورة العمولة", copy=False)
    is_late_fee_invoice = fields.Boolean(string="فاتورة غرامة تأخير", copy=False)
    late_fee_invoice_id = fields.Many2one("account.move", string="فاتورة الغرامة", copy=False)
    homeblend_qr_payload = fields.Char(string="QR الفاتورة", compute="_compute_homeblend_qr_payload")
    paper_invoice = fields.Binary(string="الفاتورة الورقية", attachment=True, copy=False)
    paper_invoice_filename = fields.Char(string="اسم ملف الفاتورة الورقية", copy=False)
    has_paper_invoice = fields.Boolean(
        string="يوجد فاتورة ورقية",
        compute="_compute_has_paper_invoice",
        store=True,
    )
    hb_bearing_role = fields.Selection(
        [("company", "حصة الشركة"), ("homeblend", "تحمل Home Blend")],
        string="دور تحمل الفاتورة",
        copy=False,
    )
    hb_bearing_source_id = fields.Many2one("account.move", string="فاتورة التحمل المصدر", copy=False)
    hb_partner_mobile = fields.Char(
        string="الموبايل",
        compute="_compute_hb_partner_identity",
    )
    hb_partner_address = fields.Char(
        string="العنوان",
        compute="_compute_hb_partner_identity",
    )
    hb_partner_national_id = fields.Char(
        string="رقم البطاقة",
        compute="_compute_hb_partner_identity",
    )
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
    hb_amount_due = fields.Monetary(
        string="المبلغ المستحق",
        compute="_compute_hb_amount_due",
        currency_field="currency_id",
    )

    @api.depends(
        "partner_id",
        "partner_id.mobile",
        "partner_id.phone",
        "partner_id.national_id",
        "partner_id.street",
        "partner_id.street2",
        "partner_id.city",
        "partner_id.state_id",
        "partner_id.country_id",
    )
    def _compute_hb_partner_identity(self):
        for move in self:
            partner = move.partner_id
            if not partner:
                move.hb_partner_mobile = ""
                move.hb_partner_address = ""
                move.hb_partner_national_id = ""
                continue
            move.hb_partner_mobile = (partner.mobile or partner.phone or "").strip()
            move.hb_partner_national_id = partner.national_id or ""
            parts = [
                part for part in (
                    partner.street,
                    partner.street2,
                    partner.city,
                    partner.state_id.name if partner.state_id else "",
                    partner.country_id.name if partner.country_id else "",
                ) if part
            ]
            move.hb_partner_address = "، ".join(parts)

    @api.depends(
        "move_type",
        "invoice_line_ids.discount",
        "invoice_line_ids.price_unit",
        "invoice_line_ids.quantity",
        "invoice_line_ids.display_type",
        "amount_untaxed",
        "amount_total",
        "hb_discount_mode",
        "hb_discount_percent",
        "hb_discount_fixed",
    )
    def _compute_hb_print_discount_amount(self):
        for move in self:
            if move.move_type in ("out_invoice", "out_refund", "out_receipt"):
                gross, disc, net = move._hb_tax_inclusive_print_totals()
                move.hb_print_gross_amount = gross
                move.hb_print_discount_amount = disc
                move.hb_print_net_amount = net
            else:
                move.hb_print_discount_amount = 0.0
                move.hb_print_gross_amount = 0.0
                move.hb_print_net_amount = 0.0

    @api.depends("amount_residual", "amount_total", "state", "move_type")
    def _compute_hb_amount_due(self):
        for move in self:
            if move.state == "posted":
                move.hb_amount_due = move.amount_residual
            else:
                move.hb_amount_due = move.amount_total

    @api.depends("paper_invoice")
    def _compute_has_paper_invoice(self):
        for move in self:
            move.has_paper_invoice = bool(move.paper_invoice)

    def _hb_check_customer_required(self):
        if self.env.context.get("hb_skip_customer_required"):
            return
        for move in self:
            if move.move_type not in ("out_invoice", "out_refund", "out_receipt"):
                continue
            if (
                move.is_commission_invoice
                or move.is_late_fee_invoice
                or move.hb_bearing_role
                or move.partner_id.is_tenant
            ):
                continue
            if not move.partner_id or not (move.partner_id.name or "").strip():
                raise ValidationError(_("لا يمكن إنشاء فاتورة العميل بدون اسم العميل."))
            partner = move.partner_id
            if hasattr(partner, "_hb_sync_mobile_from_phone"):
                partner._hb_sync_mobile_from_phone()
            if not partner._hb_contact_mobile():
                raise ValidationError(_("لا يمكن إصدار فاتورة بدون رقم موبايل العميل."))

    def _hb_sync_contract_from_lines(self):
        for move in self:
            if (
                move.move_type not in ("out_invoice", "out_refund")
                or move.is_commission_invoice
                or move.is_late_fee_invoice
            ):
                continue
            contracts = move.invoice_line_ids.filtered(
                lambda line: line.display_type == "product" and line.product_id.hb_contract_id
            ).mapped("product_id.hb_contract_id")
            if not contracts:
                continue
            contract = contracts[:1]
            vals = {}
            if move.homeblend_contract_id != contract:
                vals["homeblend_contract_id"] = contract.id
            if move.tenant_id != contract.tenant_id:
                vals["tenant_id"] = contract.tenant_id.id
            if vals:
                move.with_context(hb_skip_contract_sync=True).write(vals)

    def _hb_discount_applies(self):
        self.ensure_one()
        if self.move_type not in ("out_invoice", "out_refund", "out_receipt"):
            return False
        if self.is_commission_invoice or self.is_late_fee_invoice or self.hb_bearing_role:
            return False
        return True

    def _hb_discount_is_per_line(self):
        self.ensure_one()
        return self._hb_discount_applies()

    def _hb_discount_line_values(self):
        self.ensure_one()
        return [
            (line.discount, line.price_unit, line.quantity)
            for line in self.invoice_line_ids
            if line.display_type in (False, "product")
        ]

    def _hb_product_line_records(self):
        self.ensure_one()
        return self.invoice_line_ids.filtered(lambda line: line.display_type in (False, "product"))

    def _hb_can_edit_global_discount(self):
        self.ensure_one()
        return self.state == "draft"

    def _post(self, soft=True):
        customer = self.filtered(lambda m: m.move_type in ("out_invoice", "out_refund", "out_receipt"))
        customer._hb_check_discount_pending()
        customer._hb_check_discount_limits()
        self._hb_check_customer_required()
        self.filtered(lambda m: m.state == "draft")._hb_sync_contract_from_lines()
        # تقسيم التحمل قبل الترحيل إن كانت الفاتورة ما زالت مسودة المصدر
        self.filtered(lambda m: m.state == "draft")._hb_split_bearing_invoice()
        posted = super()._post(soft=soft)
        posted._homeblend_generate_commission()
        return posted

    def _hb_split_bearing_invoice(self):
        """تقسيم مسؤولية الفاتورة 80/20 (أو حسب النسب) — ليست مشاركة أرباح."""
        for move in self:
            if (
                move.hb_bearing_role
                or move.state != "draft"
                or move.move_type != "out_invoice"
                or move.is_commission_invoice
                or move.is_late_fee_invoice
            ):
                continue
            commercial = move.partner_id.commercial_partner_id
            if not commercial.hb_bearing_split:
                continue
            company_pct = (commercial.hb_company_bearing_percent or 0.0) / 100.0
            hb_pct = (commercial.hb_homeblend_bearing_percent or 0.0) / 100.0
            if abs(company_pct + hb_pct - 1.0) > 0.0001 or hb_pct <= 0:
                continue
            product_lines = move.invoice_line_ids.filtered(lambda l: l.display_type == "product")
            if not product_lines:
                continue
            orig_prices = [(line, line.price_unit) for line in product_lines]
            bearing_partner = commercial.hb_get_bearing_contact()
            hb_move = move.with_context(hb_skip_bearing_split=True, hb_skip_customer_required=True).copy({
                "partner_id": bearing_partner.id,
                "hb_bearing_role": "homeblend",
                "hb_bearing_source_id": move.id,
                "ref": _("تحمل Home Blend %s%%") % commercial.hb_homeblend_bearing_percent,
            })
            hb_move.invoice_line_ids.filtered(lambda l: l.display_type == "product").write({
                "sale_line_ids": [Command.clear()],
            })
            hb_lines = hb_move.invoice_line_ids.filtered(lambda l: l.display_type == "product")
            for line, price in orig_prices:
                line.with_context(check_move_validity=False).write({"price_unit": price * company_pct})
            for hb_line, (_line, price) in zip(hb_lines, orig_prices):
                hb_line.with_context(check_move_validity=False).write({"price_unit": price * hb_pct})
            move.with_context(hb_skip_bearing_split=True).write({
                "hb_bearing_role": "company",
                "ref": _("حصة الشركة %s%%") % commercial.hb_company_bearing_percent,
            })
            move.message_post(body=_(
                "تم تقسيم تحمل الفاتورة: الشركة %.0f%% وHome Blend %.0f%% (فاتورة %s)."
            ) % (
                commercial.hb_company_bearing_percent,
                commercial.hb_homeblend_bearing_percent,
                hb_move.name or hb_move.id,
            ))

    def _compute_homeblend_qr_payload(self):
        for move in self:
            eta = getattr(move, "l10n_eg_qr_code", False)
            if eta:
                move.homeblend_qr_payload = eta
                continue
            if move.move_type not in ("out_invoice", "out_refund") or move.state != "posted":
                move.homeblend_qr_payload = False
                continue
            move.homeblend_qr_payload = "|".join([
                move.company_id.name or "",
                move.company_id.vat or move.company_id.partner_id.vat or "",
                move.name or "",
                str(move.invoice_date or ""),
                "%.2f" % (move.amount_total or 0.0),
                "%.2f" % (move.amount_tax or 0.0),
                move.partner_id.vat or "",
            ])

    def _homeblend_generate_commission(self):
        for move in self:
            if (
                move.move_type != "out_invoice"
                or move.is_commission_invoice
                or move.commission_invoice_id
                or move.hb_bearing_role == "homeblend"
                or not move.tenant_id
            ):
                continue
            contract = move.homeblend_contract_id or self.env["homeblend.tenant.contract"].get_active_for_tenant(
                move.tenant_id, move.company_id
            )
            if not contract:
                continue
            base = move.amount_untaxed if contract.commission_base == "before_tax" else move.amount_total
            commission = move.currency_id.round(base * (contract.commission_percent / 100.0))
            if commission <= 0:
                continue
            product_tmpl = self.env.ref("homeblend_tenant.product_commission_fee", raise_if_not_found=False)
            if not product_tmpl:
                raise UserError(_("منتج العمولة غير موجود. أعد تثبيت موديول المستأجرين."))
            product = product_tmpl.product_variant_id
            taxes = product.taxes_id.filtered(
                lambda t: t.company_id == move.company_id
                and (not t.country_id or t.country_id == move.company_id.account_fiscal_country_id)
            )
            invoice = self.env["account.move"].sudo().with_context(hb_skip_customer_required=True).create({
                "move_type": "out_invoice",
                "partner_id": move.tenant_id.id,
                "company_id": move.company_id.id,
                "invoice_origin": move.name,
                "invoice_date": fields.Date.context_today(move),
                "is_commission_invoice": True,
                "source_sale_invoice_id": move.id,
                "homeblend_contract_id": contract.id,
                "tenant_id": move.tenant_id.id,
                "commission_amount": commission,
                "invoice_line_ids": [Command.create({
                    "product_id": product.id,
                    "name": _("عمولة Home Blend %s%% على %s") % (contract.commission_percent, move.name),
                    "quantity": 1,
                    "price_unit": commission,
                    "tax_ids": [Command.set(taxes.ids)],
                })],
            })
            try:
                invoice.action_post()
            except (UserError, ValidationError):
                invoice.message_post(body=_("فاتورة العمولة جاهزة للمراجعة قبل الاعتماد."))
            move.commission_invoice_id = invoice.id
            move.message_post(body=_("تم إنشاء فاتورة عمولة %s بقيمة %s") % (invoice.name or invoice.id, commission))

    def _homeblend_late_fee_product(self):
        tmpl = self.env.ref("homeblend_tenant.product_late_fee", raise_if_not_found=False)
        if tmpl:
            return tmpl.product_variant_id
        return self.env["product.product"].search([("default_code", "=", "HB-LATE-FEE")], limit=1)

    @api.model
    def _cron_homeblend_late_fees(self):
        today = fields.Date.context_today(self)
        invoices = self.search([
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ["not_paid", "partial"]),
            ("invoice_date_due", "<", today),
            ("is_commission_invoice", "=", False),
            ("is_late_fee_invoice", "=", False),
            ("late_fee_invoice_id", "=", False),
            ("tenant_id", "!=", False),
        ])
        product = self._homeblend_late_fee_product()
        for move in invoices:
            contract = move.homeblend_contract_id or self.env["homeblend.tenant.contract"].get_active_for_tenant(
                move.tenant_id, move.company_id
            )
            if not contract or not contract.late_fee_percent:
                continue
            amount = move.currency_id.round(move.amount_residual * (contract.late_fee_percent / 100.0))
            if amount <= 0:
                continue
            if not product:
                move.message_post(body=_("تعذر إنشاء غرامة التأخير: منتج الغرامة غير موجود."))
                continue
            taxes = product.taxes_id.filtered(
                lambda t: t.company_id == move.company_id
                and (not t.country_id or t.country_id == move.company_id.account_fiscal_country_id)
            )
            fee = self.sudo().create({
                "move_type": "out_invoice",
                "partner_id": move.partner_id.id,
                "company_id": move.company_id.id,
                "invoice_origin": move.name,
                "invoice_date": today,
                "is_late_fee_invoice": True,
                "tenant_id": move.tenant_id.id,
                "homeblend_contract_id": contract.id,
                "invoice_line_ids": [Command.create({
                    "product_id": product.id,
                    "name": _("غرامة تأخير %s%% على %s") % (contract.late_fee_percent, move.name),
                    "quantity": 1,
                    "price_unit": amount,
                    "tax_ids": [Command.set(taxes.ids)],
                })],
            })
            move.late_fee_invoice_id = fee.id
            move.message_post(body=_("تم إنشاء فاتورة غرامة تأخير %s بقيمة %s") % (fee.name or fee.id, amount))
        return True

    def action_generate_late_fees(self):
        return self._cron_homeblend_late_fees()

    def action_open_paper_invoice(self):
        self.ensure_one()
        return True

    def _sync_paper_invoice_document(self):
        if self.env.context.get("skip_paper_doc_sync") or "homeblend.document" not in self.env:
            return True
        Document = self.env["homeblend.document"].sudo().with_context(skip_paper_invoice_push=True)
        for move in self:
            if move.move_type not in ("out_invoice", "out_refund"):
                continue
            domain = [
                ("res_model", "=", "account.move"),
                ("res_id", "=", move.id),
                ("document_type", "=", "invoice"),
            ]
            doc = Document.search(domain, limit=1)
            if "invoice_id" in Document._fields:
                doc = doc or Document.search([("invoice_id", "=", move.id)], limit=1)
            if not move.paper_invoice:
                continue
            vals = {
                "name": move.paper_invoice_filename or _("فاتورة ورقية %s") % (move.name or move.id),
                "datas": move.paper_invoice,
                "datas_fname": move.paper_invoice_filename,
                "document_type": "invoice",
                "partner_id": move.partner_id.id,
                "company_id": move.company_id.id,
                "res_model": "account.move",
                "res_id": move.id,
            }
            if "invoice_id" in Document._fields:
                vals["invoice_id"] = move.id
            if doc:
                doc.write(vals)
            else:
                Document.create(vals)
        return True

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        moves.filtered(lambda move: move.invoice_line_ids)._hb_check_customer_required()
        moves._hb_check_discount_limits()
        for move in moves:
            if move.move_type == "out_invoice" and not move.tenant_id and move.invoice_origin:
                so = self.env["sale.order"].search([("name", "=", move.invoice_origin)], limit=1)
                if so and so.tenant_id:
                    move.tenant_id = so.tenant_id
                    move.homeblend_contract_id = so.tenant_contract_id
        moves.filtered("paper_invoice")._sync_paper_invoice_document()
        return moves

    def write(self, vals):
        if self.env.context.get("hb_applying_global_discount"):
            return super().write(vals)
        res = super().write(vals)
        if "partner_id" in vals or "move_type" in vals:
            self._hb_check_customer_required()
        if any(key in vals for key in (
            "invoice_line_ids", "hb_discount_approval_state",
        )):
            self._hb_check_discount_limits()
        if "paper_invoice" in vals or "paper_invoice_filename" in vals:
            self._sync_paper_invoice_document()
        return res

    def _hb_report_lang(self):
        """طباعة ومعاينة فاتورة العميل بالعربية ومن اليمين لليسار."""
        self.ensure_one()
        Lang = self.env["res.lang"]
        if self.move_type in ("out_invoice", "out_refund", "out_receipt") and Lang._get_code("ar_001"):
            return "ar_001"
        partner_lang = self.partner_id.lang
        if partner_lang and Lang._get_data(code=partner_lang).direction == "rtl":
            return partner_lang
        return partner_lang or self.env.user.lang

    def _hb_pos_invoice_lang(self):
        return self._hb_report_lang()

    def on_barcode_scanned(self, barcode):
        if self.move_type in ("out_invoice", "out_refund", "out_receipt"):
            self._hb_add_product_by_code(barcode)
        return True

    @api.onchange("hb_barcode_input")
    def _onchange_hb_barcode_input(self):
        if not self.hb_barcode_input:
            return
        self._hb_add_product_by_code(self.hb_barcode_input)
        self.hb_barcode_input = False

    def action_hb_scan_product(self):
        self.ensure_one()
        if not self.hb_barcode_input:
            raise UserError(_("امسح أو اكتب باركود الصنف أولاً."))
        self._hb_add_product_by_code(self.hb_barcode_input)
        self.hb_barcode_input = False
        return True

    def _hb_add_product_by_code(self, code):
        self.ensure_one()
        if self.move_type not in ("out_invoice", "out_refund", "out_receipt"):
            return
        if self.state != "draft":
            raise UserError(_("يمكن مسح الأصناف في الفاتورة وهي مسودة فقط."))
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
            product = Product.search([("barcode", "ilike", value)], limit=1)
        if not product:
            raise UserError(_("لا يوجد صنف بهذا الباركود: %s") % value)
        if not product.hb_internal_product and not product.hb_contract_id:
            raise UserError(_("الصنف %s غير مربوط بتعاقد.") % product.display_name)
        line = self.invoice_line_ids.filtered(
            lambda l: l.product_id == product and l.display_type == "product"
        )[:1]
        if line:
            line.quantity += 1
            return
        self.invoice_line_ids += self.env["account.move.line"].new({
            "move_id": self.id,
            "product_id": product.id,
            "quantity": 1,
            "display_type": "product",
        })


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    hb_contract_id = fields.Many2one(
        related="product_id.hb_contract_id",
        store=True,
        string="التعاقد",
    )
    hb_contract_label = fields.Char(
        string="التعاقد / الشركة",
        compute="_compute_hb_contract_label",
        store=True,
    )

    @api.depends("product_id", "hb_contract_id", "hb_contract_id.name", "hb_contract_id.tenant_id", "hb_contract_id.tenant_id.name")
    def _compute_hb_contract_label(self):
        for line in self:
            contract = line.hb_contract_id
            if not contract:
                line.hb_contract_label = ""
            else:
                line.hb_contract_label = contract.tenant_id.display_name or contract.name or ""

    @api.onchange("discount")
    def _onchange_hb_line_discount(self):
        move = self.move_id
        if not move or not move._hb_discount_applies():
            return
        allowed = move._hb_allowed_line_percent(line=self)
        if (self.discount or 0.0) > allowed + 1e-6:
            self.discount = allowed
            return {
                "warning": {
                    "title": _("خصم غير مسموح"),
                    "message": _(
                        "حد الخصم المسموح لك على البند هو %.2f%%. لخصم أكبر أرسل الفاتورة للمدير."
                    ) % allowed,
                }
            }

    @api.constrains("discount")
    def _constrain_hb_line_discount(self):
        if self.env.context.get("hb_skip_discount_check"):
            return
        self.mapped("move_id").filtered(lambda move: move._hb_discount_applies())._hb_check_discount_limits()

    def write(self, vals):
        if "discount" in vals and not self.env.context.get("hb_applying_global_discount"):
            self.mapped("move_id")._hb_assert_can_edit_discount()
        res = super().write(vals)
        if self.env.context.get("hb_applying_global_discount"):
            return res
        if any(key in vals for key in ("discount", "price_unit", "quantity")):
            self.mapped("move_id")._hb_check_discount_limits()
        return res

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        if not self.env.context.get("hb_applying_global_discount"):
            moves = lines.mapped("move_id").filtered(lambda move: move._hb_discount_applies())
            moves._hb_check_discount_limits()
        return lines
