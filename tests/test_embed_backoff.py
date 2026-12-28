"""向量化批处理的重试退避单测 (纯函数, 不触网)。"""

from logbook.vector import _backoff_delay as backoff


def test_backoff_grows_exponentially():
    d0 = backoff(0, base=1.0)
    d1 = backoff(1, base=1.0)
    d2 = backoff(2, base=1.0)
    assert 1.0 <= d0 <= 1.3
    assert 2.0 <= d1 <= 2.6
    assert 4.0 <= d2 <= 5.2


def test_backoff_is_capped():
    assert backoff(10, base=1.0, cap=30.0) <= 39.0


def test_backoff_has_jitter():
    samples = {round(backoff(3, base=1.0), 6) for _ in range(8)}
    assert len(samples) > 1
