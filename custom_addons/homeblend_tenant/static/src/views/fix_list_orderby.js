import { patch } from "@web/core/utils/patch";
import { StaticList } from "@web/model/relational_model/static_list";

function fallbackOrderBy(list) {
    if (list.orderBy && list.orderBy.length) {
        return list.orderBy;
    }
    if (list.handleField) {
        return [{ name: list.handleField, asc: true }];
    }
    return [{ name: "id", asc: true }];
}

patch(StaticList.prototype, {
    async _sort(currentIds = this.currentIds, orderBy = this.orderBy) {
        if (!orderBy || !orderBy.length) {
            orderBy = fallbackOrderBy(this);
        }
        return await super._sort(currentIds, orderBy);
    },
    async _resequence(movedId, targetId) {
        if (!this.orderBy || !this.orderBy.length) {
            this.orderBy = fallbackOrderBy(this);
        }
        return await super._resequence(movedId, targetId);
    },
});
