// Power Query queries. First create the text parameter DataFolder, for example:
// C:\loja-ia\powerbi\dados
// For each block: Home > Transform data > New Source > Blank Query > Advanced Editor.
// The "en-US" culture makes decimals read correctly on any computer.

// ===== d_calendar =====
let
    Source = Csv.Document(File.Contents(DataFolder & "\d_calendar.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Types = Table.TransformColumnTypes(Headers, {{"date", type date}, {"year", Int64.Type}, {"month", Int64.Type}, {"year_month", type text}, {"weekday", Int64.Type}}, "en-US")
in
    Types

// ===== d_categories =====
let
    Source = Csv.Document(File.Contents(DataFolder & "\d_categories.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Types = Table.TransformColumnTypes(Headers, {{"category", type text}}, "en-US")
in
    Types

// ===== d_customers =====
let
    Source = Csv.Document(File.Contents(DataFolder & "\d_customers.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Types = Table.TransformColumnTypes(Headers, {{"customer_id", Int64.Type}, {"country", type text}, {"registered_on", type date}}, "en-US")
in
    Types

// ===== f_orders =====
let
    Source = Csv.Document(File.Contents(DataFolder & "\f_orders.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Types = Table.TransformColumnTypes(Headers, {{"order_id", Int64.Type}, {"customer_id", Int64.Type}, {"date", type date}, {"category", type text}, {"amount", type number}, {"delay_days", Int64.Type}, {"status", type text}}, "en-US")
in
    Types

// ===== f_category_forecasts =====
let
    Source = Csv.Document(File.Contents(DataFolder & "\f_category_forecasts.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Types = Table.TransformColumnTypes(Headers, {{"target_date", type date}, {"forecast", type number}, {"lower_bound", type number}, {"upper_bound", type number}, {"baseline", type number}, {"actual", type number}, {"forecast_date", type date}, {"kind", type text}, {"category", type text}, {"model_version", type text}}, "en-US")
in
    Types

// ===== f_churn_risk =====
let
    Source = Csv.Document(File.Contents(DataFolder & "\f_churn_risk.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Types = Table.TransformColumnTypes(Headers, {{"customer_id", Int64.Type}, {"probability", type number}, {"high_risk", Int64.Type}, {"calculated_on", type date}, {"model_version", type text}}, "en-US")
in
    Types

// ===== f_total_forecasts =====
let
    Source = Csv.Document(File.Contents(DataFolder & "\f_total_forecasts.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Types = Table.TransformColumnTypes(Headers, {{"target_date", type date}, {"forecast", type number}, {"lower_bound", type number}, {"upper_bound", type number}, {"baseline", type number}, {"actual", type number}, {"forecast_date", type date}, {"kind", type text}, {"model_version", type text}}, "en-US")
in
    Types
