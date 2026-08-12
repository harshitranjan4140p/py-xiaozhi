from pathlib import Path

import pytest

from src.audio_processing.keyword_converters import convert_wake_word
from src.audio_processing.wake_word_detect import WakeWordDetector


def test_english_multi_word_label_is_one_field():
    keyword_line, language, _ = convert_wake_word("Hey Ren")

    assert language == "en"
    assert keyword_line.endswith("@HEY_REN")
    assert keyword_line.split()[-1] == "@HEY_REN"


def test_keyword_validation_rejects_label_with_spaces(tmp_path: Path):
    tokens = tmp_path / "tokens.txt"
    keywords = tmp_path / "keywords.txt"
    tokens.write_text("\u2581HE 0\nY 1\n\u2581RE 2\nN 3\n", encoding="utf-8")
    keywords.write_text("\u2581HE Y \u2581RE N @HEY REN\n", encoding="utf-8")

    with pytest.raises(ValueError, match="@label"):
        WakeWordDetector._validate_keywords_file(tokens, keywords)


def test_keyword_validation_accepts_ren_model_files():
    model_dir = Path(__file__).parents[1] / "models" / "en"

    WakeWordDetector._validate_keywords_file(
        model_dir / "tokens.txt", model_dir / "keywords.txt"
    )


def test_keyword_validation_accepts_per_keyword_tuning(tmp_path: Path):
    tokens = tmp_path / "tokens.txt"
    keywords = tmp_path / "keywords.txt"
    tokens.write_text("▁RE 1\nN 2\n", encoding="utf-8")
    keywords.write_text("▁RE N :1.4 #0.40 @REN\n", encoding="utf-8")

    WakeWordDetector._validate_keywords_file(tokens, keywords)
