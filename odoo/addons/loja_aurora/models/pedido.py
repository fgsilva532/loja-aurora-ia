from odoo import fields, models

STATUS = [("aguardando envio", "Aguardando envio"), ("em transporte", "Em transporte"), ("entregue", "Entregue")]


class SaleOrder(models.Model):
    """O pedido de venda do Odoo, com o status que a loja informa ao cliente."""

    _inherit = "sale.order"

    loja_status = fields.Selection(STATUS, string="Status da entrega", default="aguardando envio",
                                   index=True, tracking=True, copy=False)
