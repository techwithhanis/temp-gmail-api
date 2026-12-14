"""Tests for email, disposable, phone and BIN verification."""

from __future__ import annotations

from services import verify


# -- email -----------------------------------------------------------------

def test_rejects_malformed_address():
    result = verify.verify_email("not-an-email", check_dns=False)
    assert result["valid_syntax"] is False


def test_accepts_well_formed_address():
    result = verify.verify_email("john.doe@example.com", check_dns=False)
    assert result["valid_syntax"] is True
    assert result["domain"] == "example.com"
    assert result["local"] == "john.doe"


def test_flags_role_accounts():
    assert verify.verify_email("support@acme.com", check_dns=False)["role_account"] is True
    assert verify.verify_email("hanish@acme.com", check_dns=False)["role_account"] is False


def test_flags_free_providers():
    assert verify.verify_email("x@gmail.com", check_dns=False)["free_provider"] is True
    assert verify.verify_email("x@acme.com", check_dns=False)["free_provider"] is False


def test_gravatar_url_is_built():
    result = verify.verify_email("john@example.com", check_dns=False)
    assert result["gravatar"].startswith("https://www.gravatar.com/avatar/")


# -- disposable ------------------------------------------------------------

def test_known_disposable_domain_scores_full():
    result = verify.is_disposable("mailinator.com")
    assert result["disposable"] is True and result["score"] == 100


def test_disposable_heuristic_catches_unlisted_domains():
    assert verify.is_disposable("my-temp-inbox.xyz")["disposable"] is True


def test_mainstream_provider_is_not_disposable():
    result = verify.is_disposable("gmail.com")
    assert result["disposable"] is False and result["score"] == 0


def test_corporate_domain_is_not_disposable():
    assert verify.is_disposable("microsoft.com")["disposable"] is False


# -- phone -----------------------------------------------------------------

def test_valid_indian_mobile():
    result = verify.verify_phone("+919876543210")
    assert result["valid"] is True
    assert result["e164"] == "+919876543210"
    assert result["region"] == "IN"


def test_national_number_with_region_hint():
    result = verify.verify_phone("9876543210", region="IN")
    assert result["valid"] is True and result["country_code"] == "91"


def test_garbage_number_is_invalid():
    assert verify.verify_phone("abc")["valid"] is False
    assert verify.verify_phone("12")["valid"] is False


# -- card BIN --------------------------------------------------------------

def test_visa_bin():
    result = verify.lookup_bin("424242")
    assert result["network"] == "Visa" and result["valid_bin"] is True


def test_mastercard_ranges():
    assert verify.lookup_bin("545454")["network"] == "Mastercard"
    assert verify.lookup_bin("222100")["network"] == "Mastercard"


def test_amex_and_discover():
    assert verify.lookup_bin("371449")["network"] == "American Express"
    assert verify.lookup_bin("601100")["network"] == "Discover"


def test_luhn_validation_on_full_number():
    assert verify.lookup_bin("4242424242424242")["luhn_valid"] is True
    assert verify.lookup_bin("4242424242424243")["luhn_valid"] is False


def test_short_input_is_rejected():
    result = verify.lookup_bin("42")
    assert result["valid_bin"] is False and result["network"] is None


def test_bank_is_never_guessed():
    assert verify.lookup_bin("424242")["bank"] is None
