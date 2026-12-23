// Consultas do Power Query. Crie antes o parâmetro de texto PastaDados, por exemplo:
// C:\loja-ia\powerbi\dados
// Para cada bloco: Página Inicial > Transformar dados > Nova Fonte > Consulta Nula > Editor Avançado.
// A cultura "en-US" garante a leitura correta dos decimais em qualquer computador.

// ===== d_calendario =====
let
    Fonte = Csv.Document(File.Contents(PastaDados & "\d_calendario.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Cabecalho = Table.PromoteHeaders(Fonte, [PromoteAllScalars = true]),
    Tipos = Table.TransformColumnTypes(Cabecalho, {{"data", type date}, {"ano", Int64.Type}, {"mes", Int64.Type}, {"ano_mes", type text}, {"dia_semana", Int64.Type}}, "en-US")
in
    Tipos

// ===== d_categoria =====
let
    Fonte = Csv.Document(File.Contents(PastaDados & "\d_categoria.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Cabecalho = Table.PromoteHeaders(Fonte, [PromoteAllScalars = true]),
    Tipos = Table.TransformColumnTypes(Cabecalho, {{"categoria", type text}}, "en-US")
in
    Tipos

// ===== d_cliente =====
let
    Fonte = Csv.Document(File.Contents(PastaDados & "\d_cliente.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Cabecalho = Table.PromoteHeaders(Fonte, [PromoteAllScalars = true]),
    Tipos = Table.TransformColumnTypes(Cabecalho, {{"cliente_id", Int64.Type}, {"pais", type text}, {"cadastro", type date}}, "en-US")
in
    Tipos

// ===== f_pedidos =====
let
    Fonte = Csv.Document(File.Contents(PastaDados & "\f_pedidos.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Cabecalho = Table.PromoteHeaders(Fonte, [PromoteAllScalars = true]),
    Tipos = Table.TransformColumnTypes(Cabecalho, {{"pedido_id", Int64.Type}, {"cliente_id", Int64.Type}, {"data", type date}, {"categoria", type text}, {"valor", type number}, {"atraso_dias", Int64.Type}, {"status", type text}}, "en-US")
in
    Tipos

// ===== f_previsao_categoria =====
let
    Fonte = Csv.Document(File.Contents(PastaDados & "\f_previsao_categoria.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Cabecalho = Table.PromoteHeaders(Fonte, [PromoteAllScalars = true]),
    Tipos = Table.TransformColumnTypes(Cabecalho, {{"data_prevista", type date}, {"previsto", type number}, {"limite_inferior", type number}, {"limite_superior", type number}, {"baseline", type number}, {"real", type number}, {"data_previsao", type date}, {"tipo", type text}, {"categoria", type text}, {"modelo_versao", type text}}, "en-US")
in
    Tipos

// ===== f_risco_cliente =====
let
    Fonte = Csv.Document(File.Contents(PastaDados & "\f_risco_cliente.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Cabecalho = Table.PromoteHeaders(Fonte, [PromoteAllScalars = true]),
    Tipos = Table.TransformColumnTypes(Cabecalho, {{"cliente_id", Int64.Type}, {"probabilidade", type number}, {"alto_risco", Int64.Type}, {"data_calculo", type date}, {"modelo_versao", type text}}, "en-US")
in
    Tipos

// ===== f_previsao_total =====
let
    Fonte = Csv.Document(File.Contents(PastaDados & "\f_previsao_total.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Cabecalho = Table.PromoteHeaders(Fonte, [PromoteAllScalars = true]),
    Tipos = Table.TransformColumnTypes(Cabecalho, {{"data_prevista", type date}, {"previsto", type number}, {"limite_inferior", type number}, {"limite_superior", type number}, {"baseline", type number}, {"real", type number}, {"data_previsao", type date}, {"tipo", type text}, {"modelo_versao", type text}}, "en-US")
in
    Tipos
