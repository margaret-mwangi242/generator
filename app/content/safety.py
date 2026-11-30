"""Child-safety and copyright screening for user input and generated lyrics.

This is a conservative, rule-based screen. It is not a guarantee: a human
should still watch every video before publishing it.
"""
from __future__ import annotations

import re

# Words that are not appropriate for a toddler/pre-school nursery video.
UNSAFE_WORDS = {
    "kill", "killed", "killing", "die", "died", "dead", "death", "blood", "bloody", "gun", "guns",
    "knife", "knives", "weapon", "bomb", "war", "murder", "shoot", "shooting", "stab", "hate",
    "stupid", "idiot", "dumb", "ugly", "fat", "shut up", "damn", "hell", "crap", "sexy", "sex",
    "naked", "drunk", "beer", "wine", "vodka", "drugs", "drug", "cigarette", "smoke", "smoking",
    "monster", "zombie", "demon", "devil", "ghost", "scary", "nightmare", "horror", "kidnap",
    "poison", "suicide", "torture", "violence", "violent", "punch", "slap", "fight", "fighting",
    "gamble", "casino", "creepy", "corpse", "skeleton", "witch", "terror", "terrorist",
}

# Protected characters, brands and modern copyrighted songs that must not be copied or imitated.
PROTECTED_TERMS = {
    "mickey", "minnie", "donald duck", "goofy", "peppa", "george pig", "paw patrol", "chase",
    "bluey", "bingo", "cocomelon", "jj", "baby shark", "pinkfong", "elsa", "anna", "olaf",
    "frozen", "spongebob", "pikachu", "pokemon", "mario", "luigi", "sonic", "barbie", "hello kitty",
    "winnie the pooh", "pooh bear", "tigger", "paddington", "peter rabbit", "miffy", "thomas the tank",
    "dora", "barney", "teletubbies", "elmo", "big bird", "cookie monster", "sesame street",
    "super simple songs", "little baby bum", "blippi", "ms rachel", "doc mcstuffins", "pj masks",
    "moana", "simba", "lion king", "nemo", "dory", "toy story", "buzz lightyear", "woody",
    "minions", "shrek", "batman", "superman", "spiderman", "spider-man", "disney", "pixar",
    "dreamworks", "nickelodeon", "masha and the bear", "gecko's garage", "hey duggee", "bing bunny",
    "daniel tiger", "curious george", "clifford", "garfield", "snoopy", "peanuts gang",
}

# Opening lines of well-known songs. Public-domain rhymes are allowed by law but
# GENERATOR is meant to produce original songs, so close copies are flagged.
KNOWN_SONG_LINES = [
    "baby shark doo doo", "twinkle twinkle little star", "the wheels on the bus go round and round",
    "old macdonald had a farm", "mary had a little lamb", "humpty dumpty sat on a wall",
    "itsy bitsy spider", "row row row your boat", "if you're happy and you know it",
    "five little monkeys jumping on the bed", "head shoulders knees and toes", "baa baa black sheep",
    "jack and jill went up the hill", "hickory dickory dock", "london bridge is falling down",
    "the itsy bitsy spider climbed up", "johny johny yes papa", "bingo was his name",
    "let it go let it go", "you are my sunshine", "happy birthday to you",
]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9' ]+", " ", text.lower())


def check_text(text: str) -> dict:
    """Return {'ok': bool, 'issues': [...], 'warnings': [...]} for a piece of text."""
    norm = " " + re.sub(r"\s+", " ", _norm(text)) + " "
    issues: list[str] = []
    warnings: list[str] = []
    for w in sorted(UNSAFE_WORDS):
        if f" {w} " in norm:
            issues.append(f"Not child-friendly: '{w}'")
    for term in sorted(PROTECTED_TERMS):
        t = _norm(term)
        if f" {t} " in norm:
            if t in ("chase", "anna", "jj", "woody", "bingo", "george"):
                warnings.append(f"'{term}' is also the name of a protected character - make sure you are not referencing it")
            else:
                issues.append(f"Protected character/brand: '{term}' - GENERATOR only makes original content")
    flat = re.sub(r"\s+", " ", _norm(text))
    for line in KNOWN_SONG_LINES:
        if line in flat:
            warnings.append(f"Resembles a well-known song ('{line}...') - rewrite it to keep the song original")
    return {"ok": not issues, "issues": issues, "warnings": warnings}


def check_project_inputs(settings: dict, lyrics_text: str = "") -> dict:
    parts = [settings.get(k, "") or "" for k in ("title", "topic", "description")]
    parts.append(lyrics_text or "")
    return check_text("\n".join(parts))
