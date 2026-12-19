import { patch } from "@web/core/utils/patch";
import { StaticList } from "@web/model/relational_model/static_list";

function fallbackOrderBy(list) {
    const orderBy = list.orderBy;
    if (orderBy && orderBy.length) {
        return orderBy;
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
        if (!this.orderBy || typeof this.orderBy.find !== "function") {
            return;
        }
        return await super._resequence(movedId, targetId);
    },
    async _addNewRecordAtIndex(index, options = {}) {
        if (!this.canResequence()) {
            const newRecord = await this._createNewRecordDatapoint({
                context: options.context,
                manuallyAdded: true,
                mode: options.mode || "edit",
            });
            if (this.records.length === this.limit) {
                this._tmpIncreaseLimit++;
                const nextLimit = this.limit + 1;
                this.model._updateConfig(this.config, { limit: nextLimit }, { reload: false });
            }
            await this._addRecord(newRecord);
            newRecord.dirty = false;
            return newRecord;
        }
        return await super._addNewRecordAtIndex(index, options);
    },
});
