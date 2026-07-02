from common.filename_parser import parse_filename


def test_parses_well_formed_filename():
    parsed = parse_filename("+15551234567_20260702T143000Z_8f14e45f-ceea-467e-b2e8-9a86b6b5c8e5.wav")
    assert parsed is not None
    assert parsed.phone_number == "+15551234567"
    assert parsed.call_id == "8f14e45f-ceea-467e-b2e8-9a86b6b5c8e5"
    assert parsed.call_datetime == "2026-07-02T14:30:00+00:00"
    assert parsed.extension == "wav"


def test_rejects_unexpected_filename_instead_of_raising():
    assert parse_filename("recording (1).wav") is None
    assert parse_filename("not_even_close.mp3") is None


def test_rejects_unsupported_extension():
    assert parse_filename("+15551234567_20260702T143000Z_8f14e45f-ceea-467e-b2e8-9a86b6b5c8e5.aiff") is None
