from odoo import api, fields, models

SALES_PAGES = {
    "customers",
    "products",
    "quotations",
    "orders",
    "customer_invoices",
    "credit_notes",
}
COLLECTION_PAGES = {"payments", "overdue", "payment_terms"}
PURCHASE_PAGES = {
    "purchase_rfq",
    "purchase_orders",
    "vendors",
    "vendor_bills",
    "vendor_payments",
}


class ResUsers(models.Model):
    _inherit = "res.users"

    hb_page_right_ids = fields.One2many(
        "homeblend.page.right",
        "user_id",
        string="صلاحيات صفحات Home Blend",
    )

    @api.model_create_multi
    def create(self, vals_list):
        users = super().create(vals_list)
        users._hb_ensure_page_rights()
        return users

    @api.model
    def _hb_ensure_page_rights_all(self):
        self.search([("share", "=", False)])._hb_ensure_page_rights()

    def _hb_ensure_page_rights(self):
        pages = self.env["homeblend.page"].sudo().search([])
        if not pages:
            return
        Right = self.env["homeblend.page.right"].sudo()
        for user in self:
            if user.share or user._is_public() or user._is_superuser():
                continue
            existing = {right.page_id.id for right in user.hb_page_right_ids}
            vals_list = []
            for page in pages:
                if page.id in existing:
                    continue
                can_view, can_control = user._hb_default_page_flags(page.code)
                vals_list.append({
                    "user_id": user.id,
                    "page_id": page.id,
                    "can_view": can_view,
                    "can_control": can_control,
                })
            if vals_list:
                Right.with_context(hb_skip_page_group_sync=True).create(vals_list)
                user.hb_page_right_ids._sync_user_page_groups()

    def _hb_default_page_flags(self, code):
        self.ensure_one()
        def has(xmlid):
            return self.has_group(xmlid)

        if has("homeblend_base.group_homeblend_manager"):
            return True, True
        if code in SALES_PAGES and has("homeblend_base.group_homeblend_sales"):
            return True, True
        if code in COLLECTION_PAGES and has("homeblend_base.group_homeblend_collection"):
            return True, True
        if code in PURCHASE_PAGES and has("homeblend_base.group_homeblend_purchase"):
            return True, True
        view_group = self.env["homeblend.page"].sudo().search([("code", "=", code)], limit=1)
        if view_group:
            gids = self.all_group_ids if "all_group_ids" in self._fields else self.groups_id
            if view_group.control_group_id in gids:
                return True, True
            if view_group.view_group_id in gids:
                return True, False
        return False, False
