"""editbrain-avid: converting an Avid Media Composer project into editbrain (docs/avid-conversion.md).

The converter's text goes through editbrain's catalog (docs/text.md): `tr`, `trn` and
`tr_later` here are its markers, typed for the converter's strict check; a module takes
them as `import editbrain_avid as TX`. The program is told the language by whoever
starts it (`set_language`, from EDITBRAIN_LANGUAGE).
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "editbrain_api"))
from editbrain import text as _text  # type: ignore[import-not-found,import-untyped,unused-ignore]  # noqa: E402  (as editbrain.client in convert)


def tr(text: str, /, **values: object) -> str:
    return str(_text.tr(text, **values))


def trn(one: str, many: str, n: int, /, **values: object) -> str:
    return str(_text.trn(one, many, n, **values))


def tr_later(text: str) -> str:
    return text


def set_language() -> None:
    """The language of whoever started the converter; English if it can't be read."""
    _text.set_language(os.environ.get("EDITBRAIN_LANGUAGE"))
