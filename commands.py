from database import PRICES


def seed_expressions():
    return [
        "(scale(((ts_sum(close, 7) / 7) - close)) + (20 * scale(ts_corr(vwap, ts_delay(close, 5),230))))",
        "rank(group_mean(ts_delta(close,5),1,subindustry)-ts_delta(close,5))",
        "((-1 * rank(Ts_Rank(close, 10))) * rank((close / open)))",
        "-rank(ts_mean(returns, 2))",
        "rank(-ts_mean(returns, 2))",
        "((-1 * ((low - close) * (open^5))) / ((low - high) * (close^5)))",
        "((Ts_Rank(volume, 32) * (1 - Ts_Rank(((close + high) - low), 16))) * (1 -Ts_Rank(returns, 32)))",
    ]


def focused_family():
    expressions = []
    for mean_win in [5, 7, 10, 14]:
        delay_win = min(mean_win, 5)
        for corr_win in [120, 180, 230]:
            for multiplier in [10, 15, 20, 25]:
                expressions.append(
                    f"(scale(((ts_sum(close, {mean_win}) / {mean_win}) - close)) + "
                    f"({multiplier} * scale(ts_corr(vwap, ts_delay(close, {delay_win}),{corr_win}))))"
                )
                expressions.append(
                    f"(scale(((ts_sum(vwap, {mean_win}) / {mean_win}) - close)) + "
                    f"({multiplier} * scale(ts_corr(vwap, ts_delay(close, {delay_win}),{corr_win}))))"
                )
                expressions.append(
                    f"rank(scale(((ts_sum(close, {mean_win}) / {mean_win}) - close)) + "
                    f"({multiplier} * scale(ts_corr(vwap, ts_delay(close, {delay_win}),{corr_win}))))"
                )
    return expressions


def basic_variants():
    expressions = []
    for price in ("close", "vwap"):
        for win in [3, 5, 7, 10, 14, 20]:
            expressions.append(f"rank(ts_mean({price}, {win}) - {price})")
            expressions.append(f"-rank(ts_delta({price}, {win}))")
    return expressions


def all_expressions():
    seen = set()
    result = []
    for expr in focused_family() + seed_expressions() + basic_variants():
        key = " ".join(expr.split())
        if key not in seen:
            seen.add(key)
            result.append(expr)
    return result


if __name__ == "__main__":
    print(len(all_expressions()))
