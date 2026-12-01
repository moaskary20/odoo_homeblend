from odoo import api, fields, models, _
from odoo.exceptions import UserError


class HomeblendDiscountApprovalWizard(models.TransientModel):
    _name = "homeblend.discount.approval.wizard"
    _description = "طلب خصم أكبر من المدير"

    res_model = fields.Char(required=True)
    res_id = fields.Integer(required=True)
    requested_percent = fields.Float(string="النسبة المطلوبة %")
    requested_amount = fields.Monetary(string="المبلغ المطلوب")
    currency_id = fields.Many2one("res.currency")
    note = fields.Text(string="ملاحظة للمدير")
    manager_id = fields.Many2one("res.users", string="المدير المعتمد", readonly=True)

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        res_model = vals.get("res_model") or self.env.context.get("default_res_model")
        res_id = vals.get("res_id") or self.env.context.get("default_res_id")
        if res_model and res_id:
            record = self.env[res_model].browse(int(res_id))
            right = self.env["homeblend.sale.discount.right"].get_right_for(
                self.env.user, record.company_id
            )
            manager = right.manager_id if right else self.env["homeblend.sale.discount.right"]._fallback_manager()
            vals.update({
                "res_model": res_model,
                "res_id": int(res_id),
                "manager_id": manager.id,
                "currency_id": record.currency_id.id,
                "requested_percent": record._hb_max_line_percent(),
                "requested_amount": record._hb_discount_total_amount(),
            })
        return vals

    def action_send(self):
        self.ensure_one()
        if not self.manager_id:
            raise UserError(_("حدد مديراً معتمداً في صلاحيات الخصم أولاً."))
        if not self.requested_percent and not self.requested_amount:
            raise UserError(_("أدخل النسبة أو المبلغ المطلوب للخصم الأكبر."))
        record = self.env[self.res_model].browse(self.res_id)
        if not record.exists():
            raise UserError(_("المستند غير موجود."))
        record._hb_done_discount_activities()
        activity = record.activity_schedule(
            "mail.mail_activity_data_todo",
            user_id=self.manager_id.id,
            summary=_("موافقة خصم أكبر"),
            note=self.note or _("مطلوب خصم أكبر: نسبة %s / مبلغ %s") % (
                self.requested_percent, self.requested_amount,
            ),
        )
        record.write({
            "hb_discount_approval_state": "pending",
            "hb_discount_request_note": self.note,
            "hb_discount_requested_percent": self.requested_percent,
            "hb_discount_requested_amount": self.requested_amount,
            "hb_discount_approver_id": self.manager_id.id,
            "hb_discount_activity_id": activity.id if activity else False,
        })
        record.message_post(body=_(
            "طلب %s موافقة خصم أكبر (نسبة %.2f%% / مبلغ %.2f) للمدير %s."
        ) % (
            self.env.user.name,
            self.requested_percent,
            self.requested_amount,
            self.manager_id.name,
        ))
        return {"type": "ir.actions.act_window_close"}
