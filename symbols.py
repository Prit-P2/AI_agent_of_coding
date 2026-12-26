"""Supported NSE symbols and their user-facing company name aliases."""

import re


SUPPORTED_SYMBOLS = (
    "IDEA",
    "PCJEWELLER",
    "OLAELEC",
    "TATSILV",
    "TATAGOLD",
    "VMM",
    "SAGILITY",
    "JPPOWER",
    "BHARATCOAL",
    "EASEMYTRIP",
    "MONEYVIEW",
    "IDFCFIRSTB",
    "GROWW",
    "GTLINFRA",
    "IFCI",
    "MOTISONS",
    "VOGL",
    "SILVERBEES",
    "RPOWER",
    "FILATFASH",
)
SYMBOL_SET = frozenset(SUPPORTED_SYMBOLS)

# Names are taken from the supplied workbook. Some rows contain only a ticker.
COMPANY_ALIASES = {
    "vodafone idea": ("IDEA",),
    "pc jeweller": ("PCJEWELLER",),
    "ola electric mobility": ("OLAELEC",),
    "silver etf": ("TATSILV", "SILVERBEES"),
    "gold etf": ("TATAGOLD",),
    "vishal mega mart": ("VMM",),
    "sagility": ("SAGILITY",),
    "jaiprakash power ventures": ("JPPOWER",),
    "easy trip planners": ("EASEMYTRIP",),
    "idfc first bank": ("IDFCFIRSTB",),
    "gtl infrastructure": ("GTLINFRA",),
    "motisons jewellers": ("MOTISONS",),
    "reliance power": ("RPOWER",),
    "filatex fashions": ("FILATFASH",),
}


def normalize_text(text: str) -> str:
    """Normalize words for ticker and company-name matching."""
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def resolve_symbol(text: str) -> str | None:
    """Resolve one stock request, raising a useful error for ambiguity."""
    normalized = normalize_text(text)
    if normalized.upper() in SYMBOL_SET:
        return normalized.upper()

    explicit = set(normalized.upper().split()) & SYMBOL_SET
    if len(explicit) == 1:
        return next(iter(explicit))

    alias_matches = {
        symbol
        for alias, symbols in COMPANY_ALIASES.items()
        if f" {alias} " in f" {normalized} "
        for symbol in symbols
    }
    candidates = alias_matches or explicit
    if len(candidates) > 1:
        choices = " or ".join(sorted(candidates))
        raise ValueError(f"That name matches multiple symbols. Please specify {choices}.")
    return next(iter(candidates), None)
