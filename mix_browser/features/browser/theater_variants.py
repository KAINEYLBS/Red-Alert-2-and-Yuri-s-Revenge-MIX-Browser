from __future__ import annotations

from pathlib import Path


NEW_THEATER_PLACEHOLDER_LETTERS = frozenset({"g", "t"})
THEATER_LETTER_TO_CODE = {
    "a": "sno",
    "d": "des",
    "l": "lun",
    "n": "ubn",
    "t": "tem",
    "u": "urb",
}


def _new_theater_comparison_stems(stem: str) -> tuple[str, ...]:
    normalized = stem.replace("_", "").casefold()
    stems = [normalized]
    for suffix in ("mk", "dm"):
        if normalized.endswith(suffix) and len(normalized) - len(suffix) >= 3:
            stems.append(normalized[: -len(suffix)])
    return tuple(dict.fromkeys(stems))


# @arch mix-browser.new-theater-variant-match utility | en: Matches theater-specific asset names to a shared NewTheater resource family | zh: 将剧场变体资源名匹配到共享的 NewTheater 资源族
def new_theater_variant_matches(value: str, entry_stem: str) -> bool:
    allowed_letters = (
        frozenset(THEATER_LETTER_TO_CODE) | NEW_THEATER_PLACEHOLDER_LETTERS
    )
    for value_part in value.split(","):
        candidate_value = value_part.split(";", 1)[0].strip().strip("\"'")
        candidate_stem = Path(candidate_value).stem.casefold()
        candidate_stems = _new_theater_comparison_stems(candidate_stem)
        entry_stems = _new_theater_comparison_stems(entry_stem)

        for candidate_variant_stem in candidate_stems:
            for entry_variant_stem in entry_stems:
                if (
                    len(candidate_variant_stem) != len(entry_variant_stem)
                    or len(candidate_variant_stem) < 3
                ):
                    continue
                candidate_variant = candidate_variant_stem[1]
                entry_variant = entry_variant_stem[1]
                if (
                    candidate_variant_stem[0] == entry_variant_stem[0]
                    and candidate_variant != entry_variant
                    and candidate_variant in allowed_letters
                    and entry_variant in allowed_letters
                    and candidate_variant_stem[2:] == entry_variant_stem[2:]
                ):
                    return True
    return False


# @arch mix-browser.new-theater-variant-stems utility | en: Lists supported theater-letter aliases for a NewTheater resource stem | zh: 列出 NewTheater 资源名支持的剧场字母变体
def new_theater_variant_stems(stem: str) -> tuple[str, ...]:
    display_stem = stem.casefold()
    normalized = display_stem.replace("_", "")
    if len(normalized) < 3:
        return ()
    variant_letters = sorted(
        frozenset(THEATER_LETTER_TO_CODE) | NEW_THEATER_PLACEHOLDER_LETTERS
    )
    aliases = []
    for letter in variant_letters:
        if letter == normalized[1]:
            continue
        normalized_candidate = normalized[:1] + letter + normalized[2:]
        if not new_theater_variant_matches(normalized, normalized_candidate):
            continue
        candidate_characters = iter(normalized_candidate)
        aliases.append(
            "".join(
                "_" if character == "_" else next(candidate_characters)
                for character in display_stem
            )
        )
    return tuple(aliases)


# @arch mix-browser.new-theater-variant-signatures utility | en: Builds lookup signatures for matching theater-specific resource names | zh: 为匹配剧场变体资源名生成查找签名
def new_theater_variant_signatures(stem: str) -> tuple[tuple[str, str], ...]:
    stems = _new_theater_comparison_stems(stem)
    return tuple(
        dict.fromkeys(
            (candidate[0], candidate[2:])
            for candidate in stems
            if len(candidate) >= 3
        )
    )
