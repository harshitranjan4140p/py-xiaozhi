from src.utils.common_utils import extract_verification_code


def test_extracts_spaced_code_from_english_activation_message():
    message = "Open the control panel, add this device, and enter: 1 2 3 4 5 6."

    assert extract_verification_code(message) == "123456"
