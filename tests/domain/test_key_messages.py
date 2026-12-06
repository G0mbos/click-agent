"""Fehlermeldungen der Tasten-Validierung (Spezifikation: docs/SPEC-LAUFKERN.md, 3 und 11.7).

Geprüft wird nur ein Schlüsselwort, das den Fehler benennt (Entscheidung des Nutzers 2026-12-06),
groß/klein-genau; der Wortlaut ist frei. Gelesen wird die Meldung des Validators (`msg`), nicht der
ganze `ValidationError`-Text, weil dieser auch die Eingabe wiederholt.
"""

from __future__ import annotations

import pytest
from pydantic import BaseModel, ValidationError

from click_agent.domain.actions import Key
from click_agent.domain.task import ConfirmKey

MODELS: list[type[BaseModel]] = [Key, ConfirmKey]


def validator_message(model: type[BaseModel], keys: tuple[str, ...]) -> str:
    with pytest.raises(ValidationError) as info:
        model.model_validate({"keys": keys})
    errors = info.value.errors()
    assert len(errors) == 1, errors
    return str(errors[0]["msg"])


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize(
    ("keys", "keywords"),
    [
        ((), ("mindestens", "Taste")),
        (("ctrl", ""), ("Tastenname", "leer")),
        (("ctrl", "   "), ("Tastenname", "leer")),
        (("ctrl+s",), ("ctrl+s",)),
        (("page up",), ("page up",)),
        (("ctrl", "control"), ("Taste", "doppelt")),
    ],
    ids=["empty_chord", "empty_name", "blank_name", "plus", "inner_space", "duplicate"],
)
def test_invalid_chord_message_names_the_problem(
    model: type[BaseModel], keys: tuple[str, ...], keywords: tuple[str, ...]
) -> None:
    message = validator_message(model, keys)
    for keyword in keywords:
        assert keyword in message, (keyword, message)
