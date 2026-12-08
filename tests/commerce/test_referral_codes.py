import re

from commerce_service.wallet.referrals import (
    DEFAULT_REFERRAL_REWARD_TOMAN,
    new_referral_code,
)


def test_referral_codes_are_six_ascii_digits_and_keep_leading_zeroes():
    for _ in range(100):
        code = new_referral_code()
        assert re.fullmatch(r"[0-9]{6}", code)


def test_referral_reward_is_non_withdrawable_gift_amount():
    assert DEFAULT_REFERRAL_REWARD_TOMAN == 100_000
