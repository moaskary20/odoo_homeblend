from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class HomeblendSaleDiscountRight(models.Model):
    _name = "homeblend.sale.discount.right"
    _description = "صلاحية خصم موظف المبيعات"
    _rec_name = "user_id"
    _order = "user_id"

    user_id = fields.Many2one(
        "res.users",
        string="موظف المبيعات",
        required=True,
        ondelete="cascade",
        index=True,
    )
    company_id = fields.Many2one(
        "res.company",
        string="الشركة",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    contract_id = fields.Many2one(
        "homeblend.tenant.contract",
        string="التعاقد / الشركة",
        ondelete="cascade",
        index=True,
        domain="[('company_id', '=', company_id), ('state', 'in', ('draft', 'active'))]",
    )
    tenant_id = fields.Many2one(
        related="contract_id.tenant_id",
        string="المستأجر",
        store=True,
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    max_percent = fields.Float(string="أقصى نسبة خصم %")
    max_amount = fields.Monetary(string="أقصى مبلغ خصم")
    manager_id = fields.Many2one(
        "res.users",
        string="المدير المعتمد",
        required=True,
        ondelete="restrict",
    )
    active = fields.Boolean(default=True)

    _user_company_uniq = models.Constraint(
        "unique(user_id, company_id, contract_id)",
        "يوجد بالفعل صلاحية خصم لهذا الموظف على نفس التعاقد.",
    )

    @api.constrains("max_percent", "max_amount")
    def _check_limits(self):
        for rec in self:
            if rec.max_percent < 0 or rec.max_percent > 100:
                raise ValidationError(_("نسبة الخصم يجب أن تكون بين 0 و 100."))
            if rec.max_amount < 0:
                raise ValidationError(_("مبلغ الخصم لا يمكن أن يكون سالباً."))

    @api.constrains("user_id", "company_id", "contract_id")
    def _check_fallback_unique(self):
        for rec in self:
            if rec.contract_id:
                continue
            others = self.search_count([
                ("id", "!=", rec.id),
                ("user_id", "=", rec.user_id.id),
                ("company_id", "=", rec.company_id.id),
                ("contract_id", "=", False),
            ])
            if others:
                raise ValidationError(_("يوجد بالفعل صلاحية خصم عامة لهذا الموظف بدون تعاقد."))

    @api.model
    def _user_is_unlimited(self, user=None):
        user = user or self.env.user
        return user.has_group("sales_team.group_sale_manager") or user.has_group(
            "homeblend_base.group_homeblend_manager"
        ) or user.has_group("base.group_system")

    @api.model
    def get_right_for(self, user=None, company=None, contract=None):
        user = user or self.env.user
        company = company or self.env.company
        domain = [
            ("user_id", "=", user.id),
            ("company_id", "=", company.id),
            ("active", "=", True),
        ]
        if contract:
            specific = self.sudo().search(domain + [("contract_id", "=", contract.id)], limit=1)
            if specific:
                return specific
        return self.sudo().search(domain + [("contract_id", "=", False)], limit=1)

    @api.model
    def _fallback_manager(self):
        group = self.env.ref("sales_team.group_sale_manager", raise_if_not_found=False)
        if group:
            manager = self.env["res.users"].search([("all_group_ids", "in", group.id)], limit=1)
            if manager:
                return manager
        return self.env.ref("base.user_admin")


class HomeblendDiscountDocumentMixin(models.AbstractModel):
    _name = "homeblend.discount.document.mixin"
    _description = "موافقة خصم المستندات"

    hb_discount_approval_state = fields.Selection(
        [
            ("none", "بدون طلب"),
            ("pending", "بانتظار موافقة الخصم"),
            ("approved", "تمت الموافقة"),
            ("rejected", "مرفوض"),
        ],
        string="حالة موافقة الخصم",
        default="none",
        copy=False,
        tracking=True,
    )
    hb_discount_request_note = fields.Text(string="ملاحظة طلب الخصم", copy=False)
    hb_discount_requested_percent = fields.Float(string="النسبة المطلوبة", copy=False)
    hb_discount_requested_amount = fields.Float(string="المبلغ المطلوب", copy=False)
    hb_discount_approver_id = fields.Many2one("res.users", string="مدير الخصم", copy=False)
    hb_discount_activity_id = fields.Many2one("mail.activity", string="نشاط موافقة الخصم", copy=False)
    hb_discount_request_details = fields.Text(string="بنود طلب الخصم", copy=False)
    hb_is_discount_approver = fields.Boolean(compute="_compute_hb_is_discount_approver")
    hb_discount_mode = fields.Selection(
        [
            ("percent", "نسبة على الإجمالي"),
            ("amount", "مبلغ على الإجمالي"),
        ],
        string="نوع الخصم",
        default="percent",
    )
    hb_discount_percent = fields.Float(string="خصم % على الإجمالي")
    hb_discount_fixed = fields.Float(string="خصم مبلغ على الإجمالي")

    @api.depends("hb_discount_approver_id")
    def _compute_hb_is_discount_approver(self):
        Rights = self.env["homeblend.sale.discount.right"]
        unlimited = Rights._user_is_unlimited()
        uid = self.env.user.id
        for rec in self:
            rec.hb_is_discount_approver = unlimited or rec.hb_discount_approver_id.id == uid

    def _hb_discount_applies(self):
        return True

    def _hb_discount_line_values(self):
        self.ensure_one()
        return []

    def _hb_product_line_records(self):
        self.ensure_one()
        return self.env["sale.order.line"]

    def _hb_can_edit_global_discount(self):
        return True

    def _hb_discount_is_per_line(self):
        return False

    def _hb_gross_amount(self):
        self.ensure_one()
        return sum((price or 0.0) * (qty or 0.0) for _disc, price, qty in self._hb_discount_line_values())

    def _hb_discount_total_amount(self):
        self.ensure_one()
        if self._hb_discount_is_per_line():
            return sum(
                (price or 0.0) * (qty or 0.0) * ((disc or 0.0) / 100.0)
                for disc, price, qty in self._hb_discount_line_values()
            )
        if self.hb_discount_mode == "amount":
            return self.hb_discount_fixed or 0.0
        gross = self._hb_gross_amount()
        return gross * ((self.hb_discount_percent or 0.0) / 100.0)

    def _hb_tax_inclusive_print_totals(self):
        """إجمالي شامل الضريبة: قبل الخصم، قيمة الخصم، بعد الخصم."""
        self.ensure_one()
        net = self.amount_total or 0.0
        if self._hb_discount_is_per_line():
            gross_untaxed = self._hb_gross_amount()
            after_untaxed = self.amount_untaxed or 0.0
            if after_untaxed and gross_untaxed > after_untaxed + 1e-6:
                gross = net * (gross_untaxed / after_untaxed)
                return gross, gross - net, net
            return net, 0.0, net
        percent = self.hb_discount_percent or 0.0
        if percent and 0.0 < percent < 100.0:
            gross = net / (1.0 - (percent / 100.0))
            disc = gross - net
        else:
            disc = 0.0
            gross = net
        return gross, disc, net

    def _hb_max_line_percent(self):
        self.ensure_one()
        if self._hb_discount_is_per_line():
            percents = [disc or 0.0 for disc, _price, _qty in self._hb_discount_line_values()]
            return max(percents) if percents else 0.0
        return self.hb_discount_percent or 0.0

    def _hb_has_any_discount(self):
        self.ensure_one()
        if self._hb_discount_is_per_line():
            return self._hb_max_line_percent() > 0.0
        return (self.hb_discount_percent or 0.0) > 0.0 or (self.hb_discount_fixed or 0.0) > 0.0

    def _hb_apply_global_discount(self):
        if self.env.context.get("hb_applying_global_discount"):
            return
        for rec in self:
            if rec._hb_discount_is_per_line():
                continue
            if not rec._hb_discount_applies() or not rec._hb_can_edit_global_discount():
                continue
            lines = rec._hb_product_line_records()
            if not lines:
                continue
            rec._hb_assert_can_edit_discount()
            gross = rec._hb_gross_amount()
            if rec.hb_discount_mode == "amount":
                amount = rec.hb_discount_fixed or 0.0
                if amount < 0:
                    raise UserError(_("مبلغ الخصم لا يمكن أن يكون سالباً."))
                if gross and amount > gross + 1e-6:
                    raise UserError(_("مبلغ الخصم أكبر من إجمالي الفاتورة."))
                percent = (amount / gross * 100.0) if gross else 0.0
            else:
                percent = rec.hb_discount_percent or 0.0
                if percent < 0 or percent > 100:
                    raise UserError(_("نسبة الخصم يجب أن تكون بين 0 و 100."))
                amount = gross * percent / 100.0
            rec.with_context(hb_applying_global_discount=True).write({
                "hb_discount_percent": percent,
                "hb_discount_fixed": amount,
            })
            lines.with_context(
                hb_applying_global_discount=True,
                hb_skip_discount_check=True,
                check_move_validity=False,
            ).write({"discount": percent})

    @api.onchange("hb_discount_mode", "hb_discount_percent", "hb_discount_fixed")
    def _onchange_hb_global_discount(self):
        self._hb_apply_global_discount()

    def _hb_check_discount_pending(self):
        for rec in self:
            if not rec._hb_discount_applies():
                continue
            if rec.hb_discount_approval_state == "pending":
                raise UserError(_(
                    "المستند بانتظار موافقة المدير على الخصم. لا يمكن التأكيد أو الترحيل الآن."
                ))

    def _hb_assert_can_edit_discount(self):
        Rights = self.env["homeblend.sale.discount.right"]
        if Rights._user_is_unlimited() or self.env.context.get("hb_skip_discount_check"):
            return
        for rec in self:
            if not rec._hb_discount_applies():
                continue
            if rec.hb_discount_approval_state == "pending" and rec.hb_discount_approver_id != self.env.user:
                raise UserError(_("لا يمكن تعديل الخصم أثناء انتظار موافقة المدير."))

    def _hb_discount_actor(self):
        self.ensure_one()
        salesperson = self.env.user
        if self._name == "account.move" and self.invoice_user_id:
            salesperson = self.invoice_user_id
        elif self._name == "sale.order" and self.user_id:
            salesperson = self.user_id
        if self.env.su:
            return salesperson
        return self.env.user

    def _hb_line_contract(self, line):
        product = line.product_id
        if product and "hb_contract_id" in product._fields:
            return product.hb_contract_id
        return self.env["homeblend.tenant.contract"]

    def _hb_allowed_line_percent(self, user=None, line=None):
        self.ensure_one()
        Rights = self.env["homeblend.sale.discount.right"]
        user = user or self._hb_discount_actor()
        if Rights._user_is_unlimited(user):
            return 100.0
        if self.hb_discount_approval_state == "approved":
            return self.hb_discount_requested_percent or 0.0
        contract = self._hb_line_contract(line) if line else False
        right = Rights.get_right_for(user, self.company_id, contract)
        return (right.max_percent or 0.0) if right else 0.0

    def _hb_allowed_discount_amount(self, user=None):
        self.ensure_one()
        Rights = self.env["homeblend.sale.discount.right"]
        user = user or self._hb_discount_actor()
        if Rights._user_is_unlimited(user):
            return False
        if self.hb_discount_approval_state == "approved":
            return self.hb_discount_requested_amount or 0.0
        right = Rights.get_right_for(user, self.company_id)
        return (right.max_amount or 0.0) if right else 0.0

    def _hb_check_discount_limits(self):
        if self.env.context.get("hb_skip_discount_check"):
            return
        Rights = self.env["homeblend.sale.discount.right"]
        for rec in self:
            if not rec._hb_discount_applies():
                continue
            actor = rec._hb_discount_actor()
            if not rec.env.su and Rights._user_is_unlimited(rec.env.user):
                continue
            if Rights._user_is_unlimited(actor):
                continue
            if not rec._hb_has_any_discount():
                continue
            right = Rights.get_right_for(actor, rec.company_id)
            allowed_amount = rec._hb_allowed_discount_amount(actor)
            total_amount = rec._hb_discount_total_amount()
            if rec.hb_discount_approval_state != "approved" and not right:
                raise UserError(_(
                    "ليس لديك صلاحية إعطاء خصم. اطلب من المدير صلاحية، أو أرسل المستند للمدير لخصم أكبر."
                ))
            for line in rec._hb_product_line_records():
                allowed_percent = rec._hb_allowed_line_percent(actor, line)
                if (line.discount or 0.0) > allowed_percent + 1e-6:
                    contract = rec._hb_line_contract(line)
                    company_name = (
                        contract.tenant_id.display_name or contract.name
                        if contract else ""
                    )
                    raise UserError(_(
                        "خصم البند %s%s أكبر من حدك (%.2f%%). أرسل المستند للمدير لخصم أكبر."
                    ) % (
                        line.product_id.display_name or line.display_name or "",
                        (" — %s" % company_name) if company_name else "",
                        allowed_percent,
                    ))
            if allowed_amount and total_amount > allowed_amount + 1e-6:
                raise UserError(_(
                    "مبلغ الخصم %.2f أكبر من حدك (%.2f). أرسل المستند للمدير لخصم أكبر."
                ) % (total_amount, allowed_amount))
            if rec.hb_discount_approval_state != "approved" and right and not right.max_percent and not right.max_amount:
                raise UserError(_(
                    "صلاحية الخصم المسجلة لك بلا حد نسبة أو مبلغ. أرسل المستند للمدير لخصم أكبر."
                ))

    def action_hb_request_discount_approval(self):
        self.ensure_one()
        if not self._hb_discount_applies():
            raise UserError(_("طلب موافقة الخصم متاح لفواتير العملاء وأوامر البيع فقط."))
        return {
            "type": "ir.actions.act_window",
            "name": _("إرسال للمدير لخصم أكبر"),
            "res_model": "homeblend.discount.approval.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_res_model": self._name,
                "default_res_id": self.id,
            },
        }

    def action_hb_approve_discount(self):
        Rights = self.env["homeblend.sale.discount.right"]
        for rec in self:
            if rec.hb_discount_approval_state != "pending":
                raise UserError(_("لا يوجد طلب خصم بانتظار الموافقة."))
            if not rec.hb_is_discount_approver and not Rights._user_is_unlimited():
                raise UserError(_("فقط المدير المعتمد يمكنه الموافقة على الخصم."))
            rec._hb_done_discount_activities()
            rec.hb_discount_approval_state = "approved"
            rec.message_post(body=_("تمت الموافقة على الخصم الأكبر بواسطة %s.") % self.env.user.name)
        return True

    def action_hb_reject_discount(self):
        Rights = self.env["homeblend.sale.discount.right"]
        for rec in self:
            if rec.hb_discount_approval_state != "pending":
                raise UserError(_("لا يوجد طلب خصم بانتظار الرفض."))
            if not rec.hb_is_discount_approver and not Rights._user_is_unlimited():
                raise UserError(_("فقط المدير المعتمد يمكنه رفض طلب الخصم."))
            rec._hb_done_discount_activities()
            rec.hb_discount_approval_state = "rejected"
            rec.message_post(body=_("رُفض طلب الخصم الأكبر بواسطة %s.") % self.env.user.name)
        return True

    def _hb_done_discount_activities(self):
        self.ensure_one()
        activity = self.hb_discount_activity_id
        if activity:
            activity.action_feedback(feedback=_("تمت المعالجة"))
            self.hb_discount_activity_id = False
