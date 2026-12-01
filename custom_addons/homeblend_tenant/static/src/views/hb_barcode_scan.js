import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { scanBarcode } from "@web/core/barcode/barcode_dialog";
import { isBarcodeScannerSupported } from "@web/core/barcode/barcode_video_scanner";
import { CharField, charField } from "@web/views/fields/char/char_field";
import { Many2One } from "@web/views/fields/many2one/many2one";
import { productLabelSectionAndNoteField } from "@account/components/product_label_section_and_note_field/product_label_section_and_note_field";

export class HbBarcodeScanField extends CharField {
    static template = "homeblend_tenant.HbBarcodeScanField";

    setup() {
        super.setup();
        this.notification = useService("notification");
    }

    get showCameraButton() {
        return !this.props.readonly && isBarcodeScannerSupported();
    }

    get cameraTitle() {
        return _t("مسح الباركود بالكاميرا");
    }

    async onCameraScan() {
        const barcode = await scanBarcode(this.env);
        if (!barcode) {
            this.notification.add(_t("لم يُقرأ باركود. أعد المحاولة."), { type: "warning" });
            return;
        }
        await this.props.record.update({ [this.props.name]: barcode });
        if ("vibrate" in navigator) {
            navigator.vibrate(100);
        }
    }
}

export const hbBarcodeScanField = {
    ...charField,
    component: HbBarcodeScanField,
};

registry.category("fields").add("hb_barcode_scan", hbBarcodeScanField);

const originalExtractProps = productLabelSectionAndNoteField.extractProps;
productLabelSectionAndNoteField.extractProps = function extractProps() {
    const props = originalExtractProps(...arguments);
    props.canScanBarcode = true;
    return props;
};

patch(Many2One.prototype, {
    get hasBarcodeButton() {
        if (!this.props.canScanBarcode || this.hasLinkButton) {
            return false;
        }
        return isBarcodeScannerSupported();
    },
});
