"""Work orders: the shared list page (qt_app/listing.py) with the work order section."""

from __future__ import annotations

from qt_app.listing import ListPage
from qt_app.sections import WORK_ORDERS


class WorkOrdersPage(ListPage):
    def __init__(self, parent=None):
        super().__init__(WORK_ORDERS, parent)

    def open_detail(self, wo_id):
        self.open_row({"id": wo_id})
