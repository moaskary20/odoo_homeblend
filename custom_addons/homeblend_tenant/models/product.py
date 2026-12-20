import base64
import re

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command

from .ceramic_size import carton_m2_for_size, parse_tile_size, tile_area_m2


def _ean13_check_digit(twelve):
    total = sum(int(digit) * (3 if index % 2 else 1) for index, digit in enumerate(twelve))
    return str((10 - total % 10) % 10)


class ProductTemplate(models.Model):
    _inherit = "product.template"

    hb_barcode_image = fields.Binary(
        string="صورة الباركود",
        attachment=True,
        copy=False,
    )
    hb_barcode_image_filename = fields.Char(string="اسم ملف الباركود", copy=False)
    hb_contract_id = fields.Many2one(
        "homeblend.tenant.contract",
        string="التعاقد",
        index=True,
        ondelete="restrict",
        help="كل منتج بيع يجب أن يتبع تعاقد مستأجر.",
    )
    hb_internal_product = fields.Boolean(
        string="منتج داخلي",
        default=False,
        help="منتجات العمولة والغرامة لا ترتبط بتعاقد.",
    )
    hb_size = fields.Char(string="المقاس", compute="_compute_hb_size_prices", store=True)
    hb_tile_m2 = fields.Float(
        string="مساحة البلاطة م²",
        compute="_compute_hb_size_prices",
        store=True,
        digits=(12, 6),
    )
    hb_carton_m2 = fields.Float(
        string="مساحة الكرتونة م²",
        digits=(12, 4),
        help="عدد الأمتار داخل الكرتونة. سعر الكرتونة = سعر المتر × هذه المساحة.",
    )
    hb_price_meter = fields.Float(
        string="سعر المتر",
        compute="_compute_hb_size_prices",
        digits="Product Price",
    )
    hb_price_carton = fields.Float(
        string="سعر الكرتونة",
        compute="_compute_hb_size_prices",
        digits="Product Price",
    )

    def _hb_requires_contract(self):
        self.ensure_one()
        if self.env.context.get("hb_skip_product_contract") or self.env.context.get("install_mode"):
            return False
        if self.hb_internal_product:
            return False
        if (self.default_code or "") in ("HB-COMMISSION", "HB-LATE-FEE"):
            return False
        return bool(self.sale_ok)

    def _hb_check_contract(self):
        for tmpl in self:
            if not tmpl._hb_requires_contract():
                continue
            if not tmpl.hb_contract_id:
                raise ValidationError(_("لا يمكن إنشاء أو حفظ منتج بيع بدون ربطه بتعاقد."))

    @api.depends("name", "list_price", "hb_carton_m2")
    def _compute_hb_size_prices(self):
        for tmpl in self:
            width, height, label = parse_tile_size(tmpl.name)
            tmpl.hb_size = label
            tmpl.hb_tile_m2 = tile_area_m2(width, height) if width else 0.0
            tmpl.hb_price_meter = tmpl.list_price or 0.0
            tmpl.hb_price_carton = (tmpl.list_price or 0.0) * (tmpl.hb_carton_m2 or 0.0)

    def _hb_is_ceramic(self):
        self.ensure_one()
        if self.hb_internal_product:
            return False
        width, _height, _label = parse_tile_size(self.name)
        return bool(width)

    def _hb_default_carton_m2(self):
        self.ensure_one()
        width, height, _label = parse_tile_size(self.name)
        if not width:
            return 0.0
        return carton_m2_for_size(width, height, self.name)

    def _hb_get_meter_uom(self):
        return self.env.ref("homeblend_tenant.uom_hb_meter")

    def _hb_get_carton_uom(self, carton_m2):
        meter = self._hb_get_meter_uom()
        factor = round(carton_m2 or 0.0, 4)
        if factor <= 0:
            return self.env["uom.uom"]
        Uom = self.env["uom.uom"].sudo()
        existing = Uom.search([
            ("name", "=", "كرتونة"),
            ("relative_uom_id", "=", meter.id),
        ])
        for uom in existing:
            if abs((uom.relative_factor or 0.0) - factor) < 1e-6:
                return uom
        return Uom.create({
            "name": "كرتونة",
            "relative_uom_id": meter.id,
            "relative_factor": factor,
            "rounding": 0.0001,
        })

    def _hb_sync_ceramic_uoms(self):
        if self.env.context.get("hb_syncing_uom") or not self:
            return
        meter = self._hb_get_meter_uom()
        for tmpl in self:
            if not tmpl._hb_is_ceramic():
                continue
            carton_m2 = tmpl.hb_carton_m2 or tmpl._hb_default_carton_m2()
            vals = {}
            if not tmpl.hb_carton_m2 and carton_m2:
                vals["hb_carton_m2"] = carton_m2
            carton = tmpl._hb_get_carton_uom(carton_m2)
            current_uom = tmpl.uom_id
            if current_uom != meter:
                tmpl._hb_retarget_uom_documents(current_uom, meter)
                vals["uom_id"] = meter.id
            if carton:
                vals["uom_ids"] = [Command.set(carton.ids)]
            if vals:
                tmpl.with_context(hb_syncing_uom=True).write(vals)

    def _hb_retarget_uom_documents(self, old_uom, new_uom):
        if not old_uom or not new_uom or old_uom == new_uom:
            return
        mapping = [
            ("account.move.line", "product_uom_id"),
            ("sale.order.line", "product_uom_id"),
            ("purchase.order.line", "product_uom_id"),
            ("stock.move", "product_uom"),
        ]
        products = self.product_variant_ids
        if not products:
            return
        for model_name, field_name in mapping:
            if model_name not in self.env:
                continue
            Model = self.env[model_name].sudo()
            if field_name not in Model._fields:
                continue
            recs = Model.search([
                ("product_id", "in", products.ids),
                (field_name, "=", old_uom.id),
            ])
            if not recs:
                continue
            try:
                recs.with_context(check_move_validity=False).write({field_name: new_uom.id})
            except Exception:
                table = Model._table
                self.env.cr.execute(
                    "UPDATE %s SET %s = %%s WHERE id IN %%s" % (table, field_name),
                    [new_uom.id, tuple(recs.ids)],
                )

    @api.model
    def _hb_migrate_ceramic_uoms(self):
        templates = self.search([
            ("hb_internal_product", "=", False),
            ("sale_ok", "=", True),
        ])
        ceramics = templates.filtered(lambda tmpl: tmpl._hb_is_ceramic())
        for tmpl in ceramics:
            if not tmpl.hb_carton_m2:
                tmpl.with_context(hb_syncing_uom=True).write({
                    "hb_carton_m2": tmpl._hb_default_carton_m2(),
                })
        ceramics._hb_sync_ceramic_uoms()
        return True

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("hb_carton_m2"):
                width, height, _label = parse_tile_size(vals.get("name"))
                if width:
                    vals["hb_carton_m2"] = carton_m2_for_size(width, height, vals.get("name"))
        records = super().create(vals_list)
        records._hb_check_contract()
        records.filtered(lambda tmpl: tmpl._hb_is_ceramic())._hb_sync_ceramic_uoms()
        return records

    def write(self, vals):
        res = super().write(vals)
        if any(key in vals for key in ("hb_contract_id", "sale_ok", "hb_internal_product", "default_code")):
            self._hb_check_contract()
        if not self.env.context.get("hb_syncing_uom") and any(
            key in vals for key in ("name", "hb_carton_m2", "uom_id", "sale_ok")
        ):
            self.filtered(lambda tmpl: tmpl._hb_is_ceramic())._hb_sync_ceramic_uoms()
        return res

    def _hb_barcode_value(self):
        self.ensure_one()
        return (self.barcode or self.default_code or "").strip()

    def _hb_next_ean13(self, used):
        counter = max((int(code[6:12]) for code in used if len(code) == 13 and code.startswith("622100")), default=5)
        while True:
            counter += 1
            base = "622100%06d" % counter
            candidate = base + _ean13_check_digit(base)
            if candidate not in used:
                used.add(candidate)
                return candidate

    def _hb_ensure_barcode(self):
        """تعيين باركود EAN-13 للمنتجات التي بلا رقم."""
        Product = self.env["product.product"].sudo()
        used = set(Product.search([("barcode", "like", "622100%")]).mapped("barcode"))
        used.update(Product.search([("barcode", "!=", False)]).mapped("barcode"))
        for tmpl in self:
            if tmpl.barcode:
                continue
            # استخدم الكود الداخلي إن وُجد وكان فريداً وقابلاً للمسح
            code = (tmpl.default_code or "").strip()
            if code and code not in used and re.fullmatch(r"[A-Za-z0-9\-_./]+", code):
                tmpl.sudo().write({"barcode": code})
                used.add(code)
                continue
            tmpl.sudo().write({"barcode": self._hb_next_ean13(used)})

    def _hb_render_barcode_png(self, value):
        self.ensure_one()
        barcode_type = "EAN13" if len(value) == 13 and value.isdigit() else "Code128"
        try:
            png = self.env["ir.actions.report"].barcode(
                barcode_type,
                value,
                width=700,
                height=140,
                humanreadable=1,
                quiet=0,
            )
        except Exception:
            png = self.env["ir.actions.report"].barcode(
                "Code128",
                value,
                width=700,
                height=140,
                humanreadable=1,
                quiet=0,
            )
        return base64.b64encode(png)

    def action_hb_generate_barcode_image(self):
        """توليد رقم وصورة الباركود للمنتجات المحددة."""
        self._hb_ensure_barcode()
        # أعد القراءة بعد تعيين الباركود على المتغيرات
        self.invalidate_recordset(["barcode"])
        for tmpl in self:
            value = tmpl._hb_barcode_value()
            if not value:
                continue
            tmpl.write({
                "hb_barcode_image": tmpl._hb_render_barcode_png(value),
                "hb_barcode_image_filename": "barcode_%s.png" % value,
            })
        return True

    def action_hb_print_barcode(self):
        self.ensure_one()
        if not self.hb_barcode_image:
            self.action_hb_generate_barcode_image()
        if not self.hb_barcode_image:
            raise UserError(_("لا يوجد باركود لهذا المنتج."))
        return self.env.ref("homeblend_tenant.action_report_hb_product_barcode").report_action(self)

    @api.model
    def hb_generate_all_barcode_images(self, only_missing=True, limit=0):
        """توليد جماعي يُستدعى من المعالج أو سطر الأوامر."""
        domain = [("active", "=", True)]
        products = self.search(domain, order="id")
        if only_missing:
            products = products.filtered(lambda p: not p.hb_barcode_image or not p.barcode)
        if limit:
            products = products[:limit]
        # دفعات لتجنب ضغط الذاكرة
        batch_size = 100
        done = 0
        for index in range(0, len(products), batch_size):
            products[index:index + batch_size].action_hb_generate_barcode_image()
            done += len(products[index:index + batch_size])
            self.env.cr.commit()
        return done


class ProductCategory(models.Model):
    _inherit = "product.category"

    def action_hb_open_products(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.name,
            "res_model": "product.template",
            "view_mode": "list,kanban,form",
            "domain": [("categ_id", "child_of", self.id), ("hb_internal_product", "=", False)],
            "context": {
                "default_categ_id": self.id,
                "default_sale_ok": True,
            },
        }


class ProductProduct(models.Model):
    _inherit = "product.product"

    hb_contract_id = fields.Many2one(
        related="product_tmpl_id.hb_contract_id",
        store=True,
        index=True,
    )
    hb_internal_product = fields.Boolean(related="product_tmpl_id.hb_internal_product", store=True)
    hb_size = fields.Char(related="product_tmpl_id.hb_size")
    hb_carton_m2 = fields.Float(related="product_tmpl_id.hb_carton_m2")
    hb_price_meter = fields.Float(related="product_tmpl_id.hb_price_meter")
    hb_price_carton = fields.Float(related="product_tmpl_id.hb_price_carton")


class HomeblendProductBarcodeWizard(models.TransientModel):
    _name = "homeblend.product.barcode.wizard"
    _description = "توليد باركودات المنتجات"

    only_missing = fields.Boolean(
        string="المنتجات الناقصة فقط",
        default=True,
        help="إنشاء الباركود والصورة للمنتجات بلا رقم أو بلا صورة.",
    )
    result_message = fields.Char(string="النتيجة", readonly=True)

    def action_generate(self):
        self.ensure_one()
        done = self.env["product.template"].hb_generate_all_barcode_images(
            only_missing=self.only_missing,
        )
        self.result_message = _("تم تجهيز باركود وصورة لـ %s منتج.") % done
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }
