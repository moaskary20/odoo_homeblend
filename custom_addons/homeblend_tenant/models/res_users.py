from odoo import api, models


class ResUsers(models.Model):
    _inherit = "res.users"

    @api.model
    def action_homeblend_users(self):
        self.search([("share", "=", False)])._hb_ensure_page_rights()
        return {
            "type": "ir.actions.act_window",
            "name": "المستخدمون",
            "res_model": "res.users",
            "view_mode": "list,form",
            "domain": [("share", "=", False), ("id", ">", 1)],
            "context": {
                "create": True,
            },
            "views": [
                (self.env.ref("homeblend_tenant.view_homeblend_users_list").id, "list"),
                (self.env.ref("homeblend_tenant.view_homeblend_users_form").id, "form"),
            ],
        }
