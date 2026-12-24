# Report in Power BI Desktop

The names of the menus below are the ones in Power BI in English.

## Quick way

1. Run `python -m store_ai.setup`, which creates the files in `powerbi/dados`.
2. Double-click `powerbi/LojaAurora.pbip` and click **Refresh** on the Home tab.
3. If the project is not in `C:\loja-ia`, change the path in **Transform data > Edit parameters**.

The report already has the tables, the relationships, the measures and three pages: Sales, Forecast and Customers. To create a single file, use **Save as** and choose `.pbix`.

The rest of this guide shows how to build everything by hand, which is useful for learning and for explaining the report.

## Building it by hand

1. Run `python -m store_ai.setup`, which creates the files in `powerbi/dados`.
2. In Power BI Desktop, open **Transform data** and create the text parameter `DataFolder` with the full path of that folder.
3. For each block in `queries.m`, create a **Blank Query**, paste the block into the **Advanced Editor** and give the query the name shown. Then click **Close & Apply**.
4. In **Model view**, check these relationships, all one-to-many and with single-direction filters:

| "One" side | "Many" side |
|---|---|
| d_calendar[date] | f_orders[date] |
| d_calendar[date] | f_total_forecasts[target_date] |
| d_calendar[date] | f_category_forecasts[target_date] |
| d_categories[category] | f_orders[category] |
| d_categories[category] | f_category_forecasts[category] |
| d_customers[customer_id] | f_orders[customer_id] |

The relationship between d_customers and f_churn_risk is one-to-one, through `customer_id`. Mark `d_calendar` as a date table.

5. Create the measures in `measures.dax`. Format the rates and the errors as percentages.

### Suggested pages

- **Sales:** cards with Revenue, Orders and Average Order Value; a line of Revenue by `year_month`; bars by category; a filter by country.
- **Forecast:** a line with Revenue, Daily Forecast, Daily Lower Bound and Daily Upper Bound by date, from August to December 2026; cards with Model Error and Simple Method Error.
- **Customers:** cards with High-Risk Customers and High-Risk Rate; a table with `customer_id`, probability and country, from the highest to the lowest probability.

The total has its own model, so it is not equal to the sum of the forecasts by category.
