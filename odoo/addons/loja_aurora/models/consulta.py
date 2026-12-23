from odoo import fields, models
from odoo.tools import SQL


class LojaPedido(models.Model):
    """Tudo o que o assistente enxerga do Odoo.

    É uma consulta ao banco, e não uma tabela: não há o que gravar nela. Ela não traz nome, e-mail
    nem endereço, só o número do cliente na loja.
    """

    _name = "loja.pedido"
    _description = "Consulta de pedidos do assistente"
    _auto = False
    _rec_name = "numero"

    numero = fields.Char(readonly=True)
    cliente = fields.Char(readonly=True)
    data = fields.Date(readonly=True)
    categoria = fields.Char(readonly=True)
    valor = fields.Float(readonly=True)
    status = fields.Char(readonly=True)
    entrega_prevista = fields.Date(readonly=True)

    @property
    def _table_sql(self) -> SQL:
        return SQL("""(
            SELECT p.id, p.name AS numero, c.ref AS cliente, p.date_order::date AS data,
                   (SELECT string_agg(DISTINCT i.name, ', ') FROM sale_order_line i
                     WHERE i.order_id = p.id AND i.display_type IS NULL) AS categoria,
                   p.amount_total AS valor, p.loja_status AS status,
                   p.commitment_date::date AS entrega_prevista
              FROM sale_order p
              JOIN res_partner c ON c.id = p.partner_id
             WHERE p.state = 'sale' AND c.ref IS NOT NULL
        )""")
