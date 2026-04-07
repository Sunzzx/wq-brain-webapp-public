DATA = [
    {
        "neutralization": "SUBINDUSTRY",
        "decay": 6,
        "truncation": 0.08,
        "delay": 1,
        "universe": "TOP3000",
        "region": "USA",
        "code": "(scale(((ts_sum(close, 7) / 7) - close)) + (20 * scale(ts_corr(vwap, ts_delay(close, 5),230))))",
    }
]
