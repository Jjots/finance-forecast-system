"""Features of month t use observations before t only (no leakage)."""
import numpy as np

MIN_HISTORY = 14


def row(growth: np.ndarray, month: int, level: float, industry: int) -> list[float]:
    """growth = log-differences known before the predicted month."""
    return [*growth[-1:-5:-1], growth[-12], growth[-3:].mean(), growth[-12:].mean(), month, np.log(level), industry]


def training_rows(dates: list, values: np.ndarray, industry: int) -> tuple[list, list]:
    g = np.diff(np.log(values))  # g[i] leads to values[i+1]
    x, y = [], []
    for t in range(MIN_HISTORY, len(values)):
        x.append(row(g[: t - 1], dates[t].month, values[t - 1], industry))
        y.append(g[t - 1])
    return x, y
