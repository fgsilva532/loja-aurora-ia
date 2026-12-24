"""Moves an installation with the old Portuguese names to the current ones, keeping every order."""

STATUS = {"aguardando envio": "awaiting_shipment", "em transporte": "in_transit", "entregue": "delivered"}
CATEGORIES = {"Calçados": "Footwear", "Roupas": "Clothing", "Acessórios": "Accessories"}
IDS = {"grupo_assistente": "assistant_group", "acesso_assistente_pedidos": "assistant_orders_access",
       "pedido_formulario": "order_form", "pedido_lista": "order_list", "pedido_busca": "order_search",
       "field_sale_order__loja_status": "field_sale_order__store_delivery_status"}


def migrate(cr, version):
    cr.execute("ALTER TABLE sale_order RENAME COLUMN loja_status TO store_delivery_status")
    for old, new in STATUS.items():
        cr.execute("UPDATE sale_order SET store_delivery_status = %s WHERE store_delivery_status = %s", (new, old))
    # The field is renamed instead of created again, so what already points to it stays valid.
    cr.execute("""DELETE FROM ir_model_data WHERE model = 'ir.model.fields.selection' AND res_id IN (
                      SELECT s.id FROM ir_model_fields_selection s JOIN ir_model_fields f ON f.id = s.field_id
                       WHERE f.model = 'sale.order' AND f.name = 'loja_status')""")
    cr.execute("""DELETE FROM ir_model_fields_selection WHERE field_id IN (
                      SELECT id FROM ir_model_fields WHERE model = 'sale.order' AND name = 'loja_status')""")
    cr.execute("UPDATE ir_model_fields SET name = 'store_delivery_status' WHERE model = 'sale.order' AND name = 'loja_status'")
    for old, new in IDS.items():
        cr.execute("UPDATE ir_model_data SET name = %s WHERE module = 'loja_aurora' AND name = %s", (new, old))
    for old, new in CATEGORIES.items():
        cr.execute("UPDATE sale_order_line SET name = %s WHERE name = %s", (new, old))
        cr.execute("UPDATE product_template SET name = jsonb_build_object('en_US', %s::text)"
                   " WHERE %s IN (name->>'pt_BR', name->>'en_US')", (new, old))
    cr.execute("UPDATE res_users SET login = 'assistant' WHERE login = 'assistente'")
