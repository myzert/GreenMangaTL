"""Post-processing helpers to make manga translations into Indonesian cleaner and more natural."""

import re
from typing import Dict, Optional

# Common Japanese SFX / interjection romaji that Google Translate often leaves untranslated
SFX_MAP = {
    r"\bchira\b": "melirik",
    r"\bchirari\b": "melirik",
    r"\bdoki\b": "deg",
    r"\bdoki\s*doki\b": "deg-degan",
    r"\bjii+\b": "menatap",
    r"\bniko\b": "tersenyum",
    r"\bnikori\b": "tersenyum",
    r"\bgiku\b": "kaget",
    r"\bbiku\b": "terkejut",
    r"\bfuwa\b": "lembut",
    r"\bgyu+\b": "peluk erat",
    r"\bchu+\b": "cup",
    r"\bpachi\b": "berkedip",
    r"\bkusu\b": "cekikikan",
    r"\bhuff+\b": "menghela napas",
    r"\bhaah+\b": "haah",
    r"\byoroshiku\b": "salam kenal",
    r"\bonegaishimasu\b": "mohon bantuannya",
    r"\bsumimasen\b": "permisi / maaf",
    r"\bgomen\b": "maaf",
    r"\bgomennasai\b": "maafkan aku",
    r"\barigato\b": "terima kasih",
    r"\barigatou\b": "terima kasih",
    r"\bmatte\b": "tunggu",
    r"\byada\b": "tidak mau",
    r"\byamete\b": "hentikan",
    r"\bdame\b": "jangan",
    r"\bsugoi\b": "hebat",
    r"\bkawaii\b": "imut",
    r"\bbaka\b": "bodoh",
    r"\behh?\b": "eh?",
    r"\bnani\b": "apa",
}


def postprocess_manga_text(
    text: str,
    target_lang: str = "IND",
    glossary: Optional[Dict[str, str]] = None,
) -> str:
    """Clean up literal MT artifacts, apply glossary, and normalize Indonesian manga phrasing."""
    if not text:
        return text

    out = text.strip()

    # Apply custom glossary first (exact case-insensitive phrase replacement)
    if glossary:
        for src, dst in glossary.items():
            src_clean = src.strip()
            if src_clean:
                out = re.sub(re.escape(src_clean), dst.strip(), out, flags=re.IGNORECASE)

    if target_lang.upper() == "IND":
        for pattern, replacement in SFX_MAP.items():
            out = re.sub(pattern, replacement, out, flags=re.IGNORECASE)

        # Common stiff Google Translate Indonesian fixes for manga dialogue
        phrase_fixes = [
            (r"\bApakah kamu tidak mengikuti\b", "Kamu tidak ikut"),
            (r"\bJangan membaca pikiran\b", "Jangan baca pikiranku"),
            (r"\bAda sekolah\b", "Aku ada sekolah"),
            (r"\bDia tampan, bukan\?", "Ganteng, kan?"),
            (r"\bApa ini\?", "Siapa ini?"),
        ]
        for pat, rep in phrase_fixes:
            out = re.sub(pat, rep, out, flags=re.IGNORECASE)

    # Strip markdown formatting characters like * or _
    out = re.sub(r"[*_`]+", "", out)

    # Normalize spacing around punctuation and ellipses
    out = re.sub(r"\.{4,}", "...", out)
    out = re.sub(r"\s+([?!.,♡♪])", r"\1", out)
    out = re.sub(r"([.]{3})\s+", r"\1", out)
    out = re.sub(r"\s{2,}", " ", out).strip()

    # Capitalize first letter if lowercase
    if out and out[0].islower():
        out = out[0].upper() + out[1:]

    return out
