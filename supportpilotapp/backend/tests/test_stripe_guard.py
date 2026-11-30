import pytest
from app.core.config import assert_stripe_test_key


@pytest.mark.parametrize("key", ["sk_test_abc123", "rk_test_abc123"])
def test_test_keys_are_allowed(key):
    assert_stripe_test_key(key)


@pytest.mark.parametrize("key", ["sk_live_SECRET99", "rk_live_SECRET99", "pk_test_abc", "garbage", ""])
def test_live_or_odd_keys_are_refused(key):
    with pytest.raises(RuntimeError) as err:
        assert_stripe_test_key(key)
    if key:
        assert key not in str(err.value)   # secret error/log me print nahi hona chahiye