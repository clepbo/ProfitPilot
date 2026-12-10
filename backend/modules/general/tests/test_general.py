from __future__ import annotations

from modules import base
from modules.general.module import module


def test_general_module_is_registered_without_platform_changes() -> None:
    assert base.get("general") is module
    assert module in base.all_modules()


def test_every_industry_points_at_a_registered_module() -> None:
    keys = [i.key for i in base.industries()]
    assert len(keys) == len(set(keys))
    for industry in base.industries():
        assert industry.module_key in {m.key for m in base.all_modules()}


def test_sales_table_is_sized_and_sliced_like_restaurant_orders() -> None:
    tables = {t.key: t for t in module.dataset_tables()}
    sales = tables["sales"]
    assert sales.required
    assert sales.measure == "amount"
    assert sales.slices == ("location_id", "sale_date")
    assert {f.key for f in sales.fields if f.required} == {"sale_date", "amount"}
    items = tables["items"]
    assert items.get_field("unit_cost") is not None
    assert items.get_field("category") is not None
    assert tables["locations"].locations


def test_references_point_at_real_fields() -> None:
    tables = {t.key: t for t in module.dataset_tables()}
    for table in tables.values():
        for spec in table.fields:
            if spec.references:
                target, _, field = spec.references.partition(".")
                assert tables[target].get_field(field) is not None, spec.references
