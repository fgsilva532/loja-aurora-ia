from odoo import fields, models
from odoo.tools import SQL


class StoreOrder(models.Model):
    """Everything the assistant sees in Odoo.

    It is a database query, not a table: there is nothing to write to. It brings no name, email
    or address, only the customer's number in the store.
    """

    _name = "store.order"
    _description = "Order query for the assistant"
    _auto = False
    _rec_name = "number"

    number = fields.Char(readonly=True)
    customer = fields.Char(readonly=True)
    date = fields.Date(readonly=True)
    category = fields.Char(readonly=True)
    amount = fields.Float(readonly=True)
    status = fields.Char(readonly=True)
    expected_delivery = fields.Date(readonly=True)

    @property
    def _table_sql(self) -> SQL:
        return SQL("""(
            SELECT o.id, o.name AS number, c.ref AS customer, o.date_order::date AS date,
                   (SELECT string_agg(DISTINCT l.name, ', ') FROM sale_order_line l
                     WHERE l.order_id = o.id AND l.display_type IS NULL) AS category,
                   o.amount_total AS amount, o.store_delivery_status AS status,
                   o.commitment_date::date AS expected_delivery
              FROM sale_order o
              JOIN res_partner c ON c.id = o.partner_id
             WHERE o.state = 'sale' AND c.ref IS NOT NULL
        )""")
