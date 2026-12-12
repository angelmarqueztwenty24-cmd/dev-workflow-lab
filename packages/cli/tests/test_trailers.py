"""Unit tests for the commit-message trailer parser. No database, no network."""

from labcli.provenance import parse_trailers


def test_reads_trailers_from_the_last_paragraph() -> None:
    message = "feat: add thing\n\nLonger body.\n\nTrace-ID: trc_20261211_a1b2\nTask-ID: ENG-482\n"
    assert parse_trailers(message) == {"trace-id": "trc_20261211_a1b2", "task-id": "ENG-482"}


def test_a_message_without_trailers_gives_an_empty_dict() -> None:
    assert parse_trailers("feat: add thing\n\nJust a body.\n") == {}


def test_a_colon_in_the_body_is_not_a_trailer() -> None:
    assert parse_trailers("fix: handle note: carefully\n") == {}


def test_a_mixed_last_paragraph_is_not_a_trailer_block() -> None:
    message = "subject\n\nTrace-ID: trc_aaaa\nthis line is prose\n"
    assert parse_trailers(message) == {}


def test_keys_are_case_insensitive_and_the_last_value_wins() -> None:
    message = "subject\n\ntrace-id: trc_aaaa\nTrace-ID: trc_bbbb\n"
    assert parse_trailers(message) == {"trace-id": "trc_bbbb"}


def test_the_subject_line_alone_is_never_a_trailer_block() -> None:
    assert parse_trailers("Trace-ID: trc_aaaa\n") == {}
