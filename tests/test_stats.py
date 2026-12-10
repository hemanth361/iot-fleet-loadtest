import math

import pytest

from fleetsim.stats import percentile


def test_nearest_rank():
    values = list(range(1, 101))
    assert percentile(values, 50) == 50
    assert percentile(values, 95) == 95
    assert percentile(values, 100) == 100


def test_unsorted_input_and_single_value():
    assert percentile([5, 1, 3], 50) == 3
    assert percentile([7], 99) == 7


def test_empty_is_nan():
    assert math.isnan(percentile([], 95))


@pytest.mark.parametrize("pct", [0, -1, 101])
def test_bad_pct(pct):
    with pytest.raises(ValueError):
        percentile([1], pct)
