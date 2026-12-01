from odoo import api, fields, models, _
from odoo.exceptions import ValidationError, UserError


class ResPartner(models.Model):
    _inherit = "res.partner"

    is_tenant = fields.Boolean(string="مستأجر Home Blend")
    commercial_register = fields.Char(string="السجل التجاري")
    tax_id_number = fields.Char(string="الرقم الضريبي")
    national_id = fields.Char(string="الرقم القومي", index=True, copy=False)
    mobile = fields.Char(string="الموبايل")
    responsible_ids = fields.Many2many(
        "res.partner",
        "homeblend_partner_responsible_rel",
        "partner_id",
        "responsible_id",
        string="المسؤولون",
        domain="[('is_company', '=', False)]",
    )
    branch_ids = fields.One2many("res.partner", "parent_id", string="الفروع")
    vendor_product_ids = fields.One2many("product.supplierinfo", "partner_id", string="منتجات المورد")
    guarantee_ids = fields.One2many("homeblend.partner.guarantee", "partner_id", string="الضمانات")
    tenant_score = fields.Float(string="تقييم الأداء", digits=(16, 2))
    credit_limit_amount = fields.Monetary(string="الحد الائتماني", currency_field="currency_id")
    supplier_lead_days = fields.Integer(string="مدة التوريد (أيام)")
    supplier_quality_score = fields.Float(string="تقييم جودة المورد", digits=(16, 2))

    def _hb_is_customer_record(self):
        self.ensure_one()
        if self.env.context.get("hb_skip_customer_identity") or self.env.context.get("install_mode"):
            return False
        if self.parent_id:
            return False
        if getattr(self, "hb_is_bearing_contact", False):
            return False
        if self.customer_rank > 0:
            return True
        return self.env.context.get("res_partner_search_mode") == "customer" or bool(
            self.env.context.get("default_customer_rank")
        )

    def _hb_contact_mobile(self):
        self.ensure_one()
        return ((self.mobile or self.phone or "") or "").strip()

    def _hb_sync_mobile_from_phone(self):
        for partner in self:
            if (partner.mobile or "").strip():
                continue
            phone = (partner.phone or "").strip()
            if phone:
                super(ResPartner, partner).write({"mobile": phone})

    def _hb_check_customer_identity(self):
        self._hb_sync_mobile_from_phone()
        for partner in self:
            if not partner._hb_is_customer_record():
                continue
            if not partner._hb_contact_mobile():
                raise ValidationError(_("رقم الموبايل مطلوب عند إنشاء العميل."))
            if partner.is_company:
                continue
            nid = (partner.national_id or "").strip()
            if not nid:
                raise ValidationError(_("الرقم القومي مطلوب عند إنشاء العميل."))
            if not nid.isdigit() or len(nid) != 14:
                raise ValidationError(_("الرقم القومي يجب أن يكون 14 رقماً."))
            duplicate = self.search_count([
                ("national_id", "=", nid),
                ("id", "!=", partner.id),
            ])
            if duplicate:
                raise ValidationError(_("الرقم القومي %s مستخدم لعميل آخر.") % nid)

    @api.model_create_multi
    def create(self, vals_list):
        partners = super().create(vals_list)
        partners._hb_check_customer_identity()
        return partners

    def write(self, vals):
        res = super().write(vals)
        if "credit_limit_amount" in vals:
            for partner in self:
                if partner.credit_limit_amount:
                    super(ResPartner, partner.sudo()).write({"credit_limit": partner.credit_limit_amount})
        if any(key in vals for key in ("phone", "mobile", "national_id", "is_company", "customer_rank")):
            self._hb_check_customer_identity()
        return res

    @api.depends_context("hb_show_customer_identity")
    def _compute_display_name(self):
        super()._compute_display_name()
        if not self.env.context.get("hb_show_customer_identity"):
            return
        for partner in self:
            extras = [part for part in (partner.mobile or partner.phone, partner.national_id) if part]
            if extras:
                partner.display_name = "%s — %s" % (partner.display_name, " | ".join(extras))

    @api.model
    def name_create(self, name):
        if self.env.context.get("res_partner_search_mode") == "customer" or self.env.context.get("default_customer_rank"):
            raise UserError(_("أنشئ العميل من النموذج مع الرقم القومي ورقم الموبايل."))
        return super().name_create(name)


class HomeblendPartnerGuarantee(models.Model):
    _name = "homeblend.partner.guarantee"
    _description = "ضمان شريك"

    partner_id = fields.Many2one("res.partner", required=True, ondelete="cascade")
    name = fields.Char(string="الضمان", required=True)
    amount = fields.Monetary(string="القيمة")
    currency_id = fields.Many2one(related="partner_id.currency_id")
    date_start = fields.Date(string="من")
    date_end = fields.Date(string="إلى")
    notes = fields.Text(string="ملاحظات")
