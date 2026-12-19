from __future__ import annotations

from pathlib import Path

import pandas as pd

from backend import tools


def test_cleaning_verification(tmp_path, monkeypatch):
    for name, value in list(vars(tools).items()):
        if isinstance(value, Path) and value.is_relative_to(tools.PROJECT_ROOT / "outputs"):
            target = tmp_path / value.relative_to(tools.PROJECT_ROOT / "outputs")
            target.parent.mkdir(parents=True, exist_ok=True)
            monkeypatch.setattr(tools, name, target)

    test_data = {
        "OrderID": ["ORD-001", "ORD-002", "ORD-003", "ORD-001", "ORD-005"],
        "CustomerName": ["  John Doe ", "Jane Smith", "N/A", "  John Doe ", "Ali Baku"],
        "City": ["BAKU", "baku", " Baku ", "BAKU", "GANJA"],
        "OrderDate": ["2026-11-01", "2026/11/02", "03-11-2026", "2026-11-01", "none"],
        "TotalRevenue": ["$450.00", "1,200 AZN", "-", "$450.00", "300"],
    }
    frame = pd.DataFrame(test_data)
    input_path = tmp_path / "test_messy_input.csv"
    frame.to_csv(input_path, index=False)

    tools.profile_and_clean_data(str(input_path), mode="clean")
    cleaned_df, _ = tools._read_dataframe(str(tools.DEFAULT_CLEANED))

    assert len(cleaned_df) == len(frame)
    assert "Baku" in cleaned_df["City"].values
    assert "Ganja" in cleaned_df["City"].values


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
