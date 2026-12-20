from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.fields import Command


class HomeblendDiscountApprovalWizard(models.TransientModel):
    _name = "homeblend.discount.approval.wizard"
    _description = "طلب خصم أكبر من المدير"

    res_model = fields.Char(required=True)
    res_id = fields.Integer(required=True)
    requested_percent = fields.Float(string="أعلى نسبة مطلوبة %")
    requested_amount = fields.Monetary(string="المبلغ المطلوب")
    currency_id = fields.Many2one("res.currency")
    note = fields.Text(string="ملاحظة للمدير")
    manager_id = fields.Many2one("res.users", string="المدير المعتمد", readonly=True)
    line_ids = fields.One2many(
        "homeblend.discount.approval.wizard.line",
        "wizard_id",
        string="البنود",
    )

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        res_model = vals.get("res_model") or self.env.context.get("default_res_model")
        res_id = vals.get("res_id") or self.env.context.get("default_res_id")
        if res_model and res_id:
            record = self.env[res_model].browse(int(res_id))
            lines = []
            first_contract = False
            for line in record._hb_product_line_records():
                contract = record._hb_line_contract(line)
                if contract and not first_contract:
                    first_contract = contract
                label = ""
                if contract:
                    label = contract.tenant_id.display_name or contract.name or ""
                elif "hb_contract_label" in line._fields:
                    label = line.hb_contract_label or ""
                qty = line.quantity if "quantity" in line._fields else line.product_uom_qty
                lines.append(Command.create({
                    "product_id": line.product_id.id,
                    "name": line.name or line.product_id.display_name,
                    "contract_id": contract.id if contract else False,
                    "contract_label": label,
                    "quantity": qty,
                    "price_unit": line.price_unit,
                    "current_discount": line.discount or 0.0,
                    "requested_percent": line.discount or 0.0,
                }))
            right = self.env["homeblend.sale.discount.right"].get_right_for(
                self.env.user, record.company_id, first_contract
            )
            manager = right.manager_id if right else self.env["homeblend.sale.discount.right"]._fallback_manager()
            vals.update({
                "res_model": res_model,
                "res_id": int(res_id),
                "manager_id": manager.id,
                "currency_id": record.currency_id.id,
                "requested_percent": record._hb_max_line_percent(),
                "requested_amount": record._hb_discount_total_amount(),
                "line_ids": lines,
            })
        return vals

    def action_send(self):
        self.ensure_one()
        if not self.manager_id:
            raise UserError(_("حدد مديراً معتمداً في صلاحيات الخصم أولاً."))
        max_percent = max([self.requested_percent or 0.0] + self.line_ids.mapped("requested_percent"))
        if not max_percent and not self.requested_amount:
            raise UserError(_("أدخل النسبة المطلوبة على البنود أو المبلغ المطلوب للخصم الأكبر."))
        record = self.env[self.res_model].browse(self.res_id)
        if not record.exists():
            raise UserError(_("المستند غير موجود."))
        details = []
        for line in self.line_ids:
            details.append(_("%s | %s | خصم حالي %.2f%% | المطلوب %.2f%%") % (
                line.product_id.display_name or line.name or "",
                line.contract_label or _("بدون تعاقد"),
                line.current_discount or 0.0,
                line.requested_percent or 0.0,
            ))
        details_text = "\n".join(details)
        record._hb_done_discount_activities()
        activity = record.activity_schedule(
            "mail.mail_activity_data_todo",
            user_id=self.manager_id.id,
            summary=_("موافقة خصم أكبر"),
            note=(self.note or "") + ("\n\n" if self.note else "") + (details_text or _(
                "مطلوب خصم أكبر: نسبة %s / مبلغ %s"
            ) % (max_percent, self.requested_amount)),
        )
        record.write({
            "hb_discount_approval_state": "pending",
            "hb_discount_request_note": self.note,
            "hb_discount_request_details": details_text,
            "hb_discount_requested_percent": max_percent,
            "hb_discount_requested_amount": self.requested_amount,
            "hb_discount_approver_id": self.manager_id.id,
            "hb_discount_activity_id": activity.id if activity else False,
        })
        record.message_post(body=_(
            "طلب %s موافقة خصم أكبر (نسبة %.2f%% / مبلغ %.2f) للمدير %s.<br/>%s"
        ) % (
            self.env.user.name,
            max_percent,
            self.requested_amount,
            self.manager_id.name,
            details_text.replace("\n", "<br/>"),
        ))
        return {"type": "ir.actions.act_window_close"}


class HomeblendDiscountApprovalWizardLine(models.TransientModel):
    _name = "homeblend.discount.approval.wizard.line"
    _description = "بند طلب خصم أكبر"

    wizard_id = fields.Many2one(
        "homeblend.discount.approval.wizard",
        required=True,
        ondelete="cascade",
    )
    product_id = fields.Many2one("product.product", string="البند", readonly=True)
    name = fields.Char(string="الوصف", readonly=True)
    contract_id = fields.Many2one("homeblend.tenant.contract", string="التعاقد", readonly=True)
    contract_label = fields.Char(string="الشركة / التعاقد", readonly=True)
    quantity = fields.Float(string="الكمية", readonly=True)
    price_unit = fields.Float(string="السعر", readonly=True)
    current_discount = fields.Float(string="الخصم الحالي %", readonly=True)
    requested_percent = fields.Float(string="النسبة المطلوبة %")
