from __future__ import annotations

import re
from typing import Any


def words(text: str) -> list[str]:
    return re.findall(r"[\w']+", text.casefold(), flags=re.UNICODE)


def word_error_rate(reference: str, hypothesis: str) -> dict[str, Any]:
    expected, actual = words(reference), words(hypothesis)
    previous = list(range(len(actual) + 1))
    for row, source in enumerate(expected, 1):
        current = [row]
        for column, target in enumerate(actual, 1):
            current.append(min(
                current[-1] + 1,
                previous[column] + 1,
                previous[column - 1] + int(source != target),
            ))
        previous = current
    errors = previous[-1]
    return {
        "reference_words": len(expected),
        "hypothesis_words": len(actual),
        "errors": errors,
        "wer": errors / max(1, len(expected)),
    }


def evaluate_corpus(items: list[dict[str, Any]]) -> dict[str, Any]:
    results = []
    errors = reference_words = 0
    by_language: dict[str, dict[str, int]] = {}
    for index, item in enumerate(items[:500]):
        reference = str(item.get("reference") or "")
        hypothesis = str(item.get("hypothesis") or "")
        language = str(item.get("language") or "unknown")[:40]
        result = word_error_rate(reference, hypothesis)
        result.update({"index": index, "language": language})
        results.append(result)
        errors += int(result["errors"])
        reference_words += int(result["reference_words"])
        bucket = by_language.setdefault(language, {"errors": 0, "reference_words": 0})
        bucket["errors"] += int(result["errors"])
        bucket["reference_words"] += int(result["reference_words"])
    return {
        "samples": len(results),
        "wer": errors / max(1, reference_words),
        "by_language": {
            language: {**values, "wer": values["errors"] / max(1, values["reference_words"])}
            for language, values in by_language.items()
        },
        "results": results,
    }
