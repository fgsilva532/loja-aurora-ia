from odoo import fields, models

STATUS = [("awaiting_shipment", "Awaiting shipment"), ("in_transit", "In transit"), ("delivered", "Delivered")]


class SaleOrder(models.Model):
    """Odoo's sales order, with the status the store tells the customer."""

    _inherit = "sale.order"

    # Not "delivery_status": Odoo's sales module already uses that name for something else.
    store_delivery_status = fields.Selection(STATUS, string="Delivery status", default="awaiting_shipment",
                                             index=True, tracking=True, copy=False)
