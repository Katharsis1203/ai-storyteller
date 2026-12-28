# Purchases and consumption

[Handbook](README.md) · [rules.py](../rules.py) · [interpreter.py](../interpreter.py) · [inn.json](../inn.json)

## Why it developed

A player could mention several purchases across yesterday, today and tomorrow in one prompt. The inn became the test case for separating intent, quantity and settlement.

## Current behaviour

A buy request carries product and quantity. The server owns the price. One beer costs 1 silver and a meal costs 2. A quantity must be an integer from 1 through 10. The handler checks available silver before deducting the total.

## Worked example

From 23 silver, two beers and one meal leave 19. The food and drinks are consumed immediately. A memory of yesterday's beer has no cost. A later failing command rolls the entire batch back.

## What to watch when extending it

This is a legacy inn mechanic. The cell has no merchant. If adding products, update the typed choices, catalog, interpreter guidance, receipts and overspending tests.

## Regression check

Run from the project root with the virtual environment active. The test lives in [test_app.py](../test_app.py).

```sh
python -m unittest -v -k test_catalog_prices_and_quantities_are_server_owned
```
