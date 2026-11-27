"""Warnings and issues carry structured `params` so the UI can localize them (code + params)."""
from app.domain.pricing import LineInput
from app.domain.validation import stock_warnings


def _line(requested: int, available: int) -> LineInput:
    return LineInput(1, "COF-ETH-001", "Ethiopia Coffee", "box", 3000, "USD", available, requested)


def test_shortage_warning_params():
    (w,) = stock_warnings([_line(requested=5, available=3)])
    assert w.code == "SHORTAGE"
    assert w.params == {"name": "Ethiopia Coffee", "requested": 5, "available": 3, "short": 2}
    assert "only 3 available" in w.message  # the English sentence stays as the fallback


def test_out_of_stock_warning_params():
    (w,) = stock_warnings([_line(requested=5, available=0)])
    assert w.code == "OUT_OF_STOCK"
    assert w.params == {"name": "Ethiopia Coffee", "requested": 5}
