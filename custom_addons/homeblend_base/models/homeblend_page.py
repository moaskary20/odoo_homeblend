from odoo import api, fields, models


class HomeblendPage(models.Model):
    _name = "homeblend.page"
    _description = "صفحة Home Blend"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    code = fields.Char(required=True, index=True)
    sequence = fields.Integer(default=10)
    section = fields.Char(string="القسم")
    view_group_id = fields.Many2one("res.groups", required=True, ondelete="restrict")
    control_group_id = fields.Many2one("res.groups", required=True, ondelete="restrict")

    _sql_constraints = [
        ("code_uniq", "unique(code)", "كود الصفحة يجب أن يكون فريداً."),
    ]


class HomeblendPageRight(models.Model):
    _name = "homeblend.page.right"
    _description = "صلاحية صفحة للمستخدم"
    _order = "page_sequence, id"

    user_id = fields.Many2one("res.users", required=True, ondelete="cascade", index=True)
    page_id = fields.Many2one("homeblend.page", required=True, ondelete="cascade")
    page_name = fields.Char(related="page_id.name", string="الصفحة")
    page_section = fields.Char(related="page_id.section", string="القسم")
    page_sequence = fields.Integer(related="page_id.sequence")
    can_view = fields.Boolean(string="مشاهدة")
    can_control = fields.Boolean(string="تحكم")

    _sql_constraints = [
        ("user_page_uniq", "unique(user_id, page_id)", "الصفحة مسجّلة لهذا المستخدم."),
    ]

    @api.onchange("can_control")
    def _onchange_can_control(self):
        for rec in self:
            if rec.can_control:
                rec.can_view = True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("can_control"):
                vals["can_view"] = True
        rights = super().create(vals_list)
        rights._sync_user_page_groups()
        return rights

    def write(self, vals):
        if vals.get("can_control"):
            vals["can_view"] = True
        res = super().write(vals)
        if any(key in vals for key in ("can_view", "can_control", "page_id", "user_id")):
            self._sync_user_page_groups()
        return res

    def _sync_user_page_groups(self):
        if self.env.context.get("hb_skip_page_group_sync"):
            return
        group_field = "group_ids" if "group_ids" in self.env["res.users"]._fields else "groups_id"
        hb_user = self.env.ref("homeblend_base.group_homeblend_user", raise_if_not_found=False)
        for rec in self:
            if not rec.user_id or rec.user_id._is_public():
                continue
            commands = []
            view_group = rec.page_id.view_group_id
            ctrl_group = rec.page_id.control_group_id
            if rec.can_control:
                commands.extend([(4, view_group.id), (4, ctrl_group.id)])
            elif rec.can_view:
                commands.extend([(4, view_group.id), (3, ctrl_group.id)])
            else:
                commands.extend([(3, view_group.id), (3, ctrl_group.id)])
            if rec.can_view and hb_user:
                commands.append((4, hb_user.id))
            rec.user_id.sudo().write({group_field: commands})
