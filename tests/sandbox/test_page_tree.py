"""Refs vergeben (docs/SPEC-BROWSER-TOOLSET.md, Abschnitt 5): `RefRegistry` und `annotate`.

Reine Funktionen, daher Unit- und Property-Tests ohne Fakes. Eingabe ist der Text von Playwrights
`aria_snapshot()` (Zeilen `- role "name"` mit optionalem Rest).

Annahme (in der Spezifikation nicht ausdrücklich): Auch eingerückte Zeilen (Kinder einer Liste,
Optionen in einer Combobox) passen zum Muster; das ist das normale Format von `aria_snapshot()`.
"""

from __future__ import annotations

import re

import pytest
from hypothesis import given
from hypothesis import strategies as st

from click_agent.core.protocols import PageElement, PageSnapshot
from click_agent.sandbox.page_tree import RefRegistry, annotate

INTERACTIVE_ROLES = (
    "button",
    "link",
    "textbox",
    "searchbox",
    "spinbutton",
    "checkbox",
    "radio",
    "combobox",
    "listbox",
    "option",
    "slider",
    "switch",
    "tab",
    "menuitem",
)
LIMIT = 50_000
BS = chr(92)  # Backslash
MARKER = "[gekürzt: Baum länger als 50.000 Zeichen]"
REF_IN_TREE = re.compile(r"\[(ref_[1-9][0-9]*)\]")


def run(snapshot: str, registry: RefRegistry | None = None) -> PageSnapshot:
    return annotate(snapshot, registry if registry is not None else RefRegistry())


def refs_in(tree: str) -> list[str]:
    return REF_IN_TREE.findall(tree)


# --- Grundform -----------------------------------------------------------------------------


def test_button_line_gets_ref_after_name() -> None:
    page = run('- button "Bestellen"')
    assert page.tree == '- button "Bestellen" [ref_1]'
    assert page.elements == (PageElement(ref="ref_1", role="button", name="Bestellen", nth=0),)


def test_annotate_leaves_text_empty() -> None:
    assert run('- button "OK"').text == ""


def test_empty_snapshot_gives_empty_tree_and_no_elements() -> None:
    page = run("")
    assert page.tree == ""
    assert page.elements == ()


@pytest.mark.parametrize("role", INTERACTIVE_ROLES)
def test_every_interactive_role_gets_a_ref(role: str) -> None:
    page = run(f'- {role} "X"')
    assert page.tree == f'- {role} "X" [ref_1]'
    assert page.elements == (PageElement(ref="ref_1", role=role, name="X", nth=0),)


@pytest.mark.parametrize(
    "role", ["heading", "paragraph", "img", "list", "listitem", "text", "group", "navigation"]
)
def test_non_interactive_roles_get_no_ref(role: str) -> None:
    line = f'- {role} "Kaffee"'
    page = run(line)
    assert page.tree == line
    assert page.elements == ()


def test_numbering_starts_at_one_and_follows_document_order() -> None:
    page = run('- heading "Shop" [level=1]\n- link "Start"\n- textbox "Name"\n- button "Bestellen"')
    assert page.tree == (
        '- heading "Shop" [level=1]\n'
        '- link "Start" [ref_1]\n'
        '- textbox "Name" [ref_2]\n'
        '- button "Bestellen" [ref_3]'
    )
    assert [e.ref for e in page.elements] == ["ref_1", "ref_2", "ref_3"]


# --- Rest der Zeile -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ('- textbox "Name": Max', '- textbox "Name" [ref_1]: Max'),
        ('- checkbox "AGB" [checked]', '- checkbox "AGB" [ref_1] [checked]'),
        ('- combobox "Größe":', '- combobox "Größe" [ref_1]:'),
        ('- slider "Menge" [disabled]: "3"', '- slider "Menge" [ref_1] [disabled]: "3"'),
        ('- tab "Kasse" [selected]', '- tab "Kasse" [ref_1] [selected]'),
    ],
)
def test_ref_goes_directly_after_name_and_rest_is_kept(line: str, expected: str) -> None:
    assert run(line).tree == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("- textbox", "- textbox [ref_1]"),
        ("- textbox: Max", "- textbox [ref_1]: Max"),
        ("- checkbox [checked]", "- checkbox [ref_1] [checked]"),
        ("- combobox:", "- combobox [ref_1]:"),
    ],
)
def test_ref_goes_after_role_when_there_is_no_name(line: str, expected: str) -> None:
    page = run(line)
    assert page.tree == expected
    assert page.elements[0].name == ""


def test_indented_lines_keep_indentation_and_get_refs() -> None:
    snapshot = '- combobox "Größe":\n  - option "Klein"\n  - option "Groß" [selected]'
    page = run(snapshot)
    assert page.tree == (
        '- combobox "Größe" [ref_1]:\n'
        '  - option "Klein" [ref_2]\n'
        '  - option "Groß" [ref_3] [selected]'
    )
    assert [(e.role, e.name) for e in page.elements] == [
        ("combobox", "Größe"),
        ("option", "Klein"),
        ("option", "Groß"),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "Freitext ohne Bindestrich",
        "- text: Kaffee 3,50 €",
        '- heading "Kasse" [level=2]',
        "  - /url: https://example.test",
        '-button "OK"',
        '- Button "OK"',
        "",
        "   ",
    ],
)
def test_lines_that_do_not_match_stay_unchanged_without_ref(line: str) -> None:
    snapshot = f'{line}\n- button "OK"'
    page = run(snapshot)
    assert page.tree == f'{line}\n- button "OK" [ref_1]'
    assert [e.name for e in page.elements] == ["OK"]


def test_escaped_quotes_are_decoded_for_name_but_tree_stays_verbatim() -> None:
    line = r'- button "Sag \"Ja\""'
    page = run(line)
    assert page.tree == line + " [ref_1]"
    assert page.elements[0].name == 'Sag "Ja"'


# --- nth ------------------------------------------------------------------------------------


def test_nth_counts_equal_role_and_name_in_document_order() -> None:
    lines = ["button", "link", "button", "button", "button"]
    names = ["Mehr", "Mehr", "Mehr", "Weniger", "Mehr"]
    snapshot = "\n".join(f'- {role} "{name}"' for role, name in zip(lines, names, strict=True))
    page = run(snapshot)
    assert [(e.role, e.name, e.nth) for e in page.elements] == [
        ("button", "Mehr", 0),
        ("link", "Mehr", 0),
        ("button", "Mehr", 1),
        ("button", "Weniger", 0),
        ("button", "Mehr", 2),
    ]
    assert len({e.ref for e in page.elements}) == 5


# --- Registry: Stabilität und keine Wiederverwendung ----------------------------------------------


def test_same_key_gets_same_ref_in_later_snapshot() -> None:
    registry = RefRegistry()
    run('- textbox "Name"\n- button "Bestellen"', registry)
    page = run('- heading "Neu"\n- button "Bestellen"\n- textbox "Name"', registry)
    by_name = {e.name: e.ref for e in page.elements}
    assert by_name == {"Bestellen": "ref_2", "Name": "ref_1"}


def test_new_key_gets_next_number_and_numbers_are_never_reused() -> None:
    registry = RefRegistry()
    run('- button "A"\n- button "B"', registry)  # A=1, B=2
    run('- button "C"', registry)  # A und B verschwinden, C=3
    page = run('- button "D"\n- button "A"', registry)
    assert {e.name: e.ref for e in page.elements} == {"D": "ref_4", "A": "ref_1"}


def test_key_includes_nth() -> None:
    registry = RefRegistry()
    run('- button "Mehr"', registry)  # (button, Mehr, 0) = 1
    page = run('- button "Mehr"\n- button "Mehr"', registry)
    assert [(e.nth, e.ref) for e in page.elements] == [(0, "ref_1"), (1, "ref_2")]


def test_key_includes_role() -> None:
    registry = RefRegistry()
    run('- button "Kasse"', registry)
    page = run('- link "Kasse"', registry)
    assert page.elements[0].ref == "ref_2"


def test_separate_registries_are_independent() -> None:
    run('- button "A"\n- button "B"', RefRegistry())
    assert run('- button "B"', RefRegistry()).elements[0].ref == "ref_1"


# --- Kürzung ----------------------------------------------------------------------------------


def _long_snapshot(lines: int) -> str:
    return "\n".join(f'- button "Knopf {i:05d}"' for i in range(lines))


def test_short_tree_is_not_truncated() -> None:
    page = run(_long_snapshot(10))
    assert MARKER not in page.tree
    assert len(page.elements) == 10


def test_long_tree_is_truncated_to_limit_and_ends_with_marker_line() -> None:
    page = run(_long_snapshot(5000))  # rund 125.000 Zeichen nach Annotation
    assert len(page.tree) <= LIMIT
    assert page.tree.splitlines()[-1] == MARKER
    assert 0 < len(page.elements) < 5000


def test_truncated_tree_keeps_only_refs_of_listed_elements() -> None:
    page = run(_long_snapshot(5000))
    assert set(refs_in(page.tree)) == {e.ref for e in page.elements}
    assert [e.name for e in page.elements] == [f"Knopf {i:05d}" for i in range(len(page.elements))]


def test_truncated_tree_consists_of_whole_leading_lines_of_annotated_tree() -> None:
    # Abschnitt 12.5: gekürzt wird nur an ganzen Zeilen, der Marker zählt mit.
    page = run(_long_snapshot(5000))
    body = page.tree.splitlines()[:-1]
    expected = [f'- button "Knopf {i:05d}" [ref_{i + 1}]' for i in range(len(body))]
    assert body == expected
    assert len(page.elements) == len(body)


def test_single_huge_non_interactive_line_is_truncated() -> None:
    page = run("- text: " + "x" * (LIMIT * 2))
    # Abschnitt 12.5: nur an ganzen Zeilen, also bleibt allein der Marker.
    assert page.tree == MARKER
    assert page.elements == ()


# --- Properties -----------------------------------------------------------------------------

_SAFE_TEXT = st.text(
    alphabet=st.characters(
        blacklist_characters='[]"\\', blacklist_categories=("Cs", "Cc", "Zl", "Zp")
    ),
    max_size=20,
)
_LINE = st.one_of(
    st.builds(
        lambda indent, role, name: f'{"  " * indent}- {role} "{name}"',
        st.integers(min_value=0, max_value=3),
        st.sampled_from((*INTERACTIVE_ROLES, "heading", "img", "paragraph")),
        _SAFE_TEXT,
    ),
    st.builds(lambda t: f"- text: {t}", _SAFE_TEXT),
)
_SNAPSHOT = st.lists(_LINE, max_size=30).map("\n".join)


@given(st.text())
def test_annotate_never_raises_on_arbitrary_text(snapshot: str) -> None:
    page = run(snapshot)
    assert len(page.tree) <= LIMIT


@given(_SNAPSHOT)
def test_same_input_gives_same_refs_with_fresh_registries(snapshot: str) -> None:
    assert run(snapshot) == run(snapshot)


@given(_SNAPSHOT)
def test_refs_in_tree_equal_refs_of_elements(snapshot: str) -> None:
    page = run(snapshot)
    assert refs_in(page.tree) == [e.ref for e in page.elements]


@given(_SNAPSHOT)
def test_refs_are_unique_within_snapshot(snapshot: str) -> None:
    refs = [e.ref for e in run(snapshot).elements]
    assert len(refs) == len(set(refs))


@given(_SNAPSHOT)
def test_only_interactive_roles_become_elements(snapshot: str) -> None:
    assert all(e.role in INTERACTIVE_ROLES for e in run(snapshot).elements)


@given(_SNAPSHOT)
def test_removing_refs_from_tree_gives_original_snapshot(snapshot: str) -> None:
    page = run(snapshot)
    assert re.sub(r" \[ref_[1-9][0-9]*\]", "", page.tree) == snapshot


@given(_SNAPSHOT, _SNAPSHOT)
def test_reannotating_with_same_registry_keeps_refs_of_known_keys(first: str, second: str) -> None:
    registry = RefRegistry()
    before = {(e.role, e.name, e.nth): e.ref for e in run(first, registry).elements}
    after = run(second, registry).elements
    for e in after:
        key = (e.role, e.name, e.nth)
        if key in before:
            assert e.ref == before[key]
        else:
            assert e.ref not in before.values()


# --- Version 1.1 (Abschnitte 12.5 und 12.6) ------------------------------------------------------


def test_truncated_tree_is_as_long_as_whole_lines_allow() -> None:
    # Die nächste ganze Zeile hätte nicht mehr unter die Grenze gepasst (Marker zählt mit).
    page = run(_long_snapshot(5000))
    body = page.tree.splitlines()[:-1]
    n = len(body)
    next_line = f'- button "Knopf {n:05d}" [ref_{n + 1}]'
    assert len(page.tree) + len(next_line) + 1 > LIMIT


def test_cut_off_elements_use_no_ref_numbers() -> None:
    registry = RefRegistry()
    first = run(_long_snapshot(5000), registry)
    n = len(first.elements)
    assert run('- button "Neu"', registry).elements[0].ref == f"ref_{n + 1}"


def test_escaped_backslash_is_decoded_in_name() -> None:
    line = '- button "C:' + BS + BS + 'Daten"'
    page = run(line)
    assert page.tree == line + " [ref_1]"
    assert page.elements[0].name == "C:" + BS + "Daten"


def test_other_backslash_sequences_stay_unchanged_in_name() -> None:
    line = '- button "a' + BS + "nb" + BS + 't"'
    assert run(line).elements[0].name == "a" + BS + "nb" + BS + "t"


def test_escaped_quote_and_backslash_together() -> None:
    # Im Baum: "\\\"x\"" -> Name: \"x"
    line = '- button "' + BS + BS + BS + '"x' + BS + '""'
    assert run(line).elements[0].name == BS + '"x"'


def test_ref_overflow_leaves_line_without_ref_and_element() -> None:
    # Abschnitt 12.10: Ist das Limit erreicht, bekommen neue Elemente keine Ref mehr.
    page = run('- button "A"\n- button "B"\n- button "C"', RefRegistry(limit=2))
    assert page.tree == '- button "A" [ref_1]\n- button "B" [ref_2]\n- button "C"'
    assert [(e.ref, e.name) for e in page.elements] == [("ref_1", "A"), ("ref_2", "B")]
