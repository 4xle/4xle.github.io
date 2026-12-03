import json
import stat

import fakes

from secret_guard.known_values import KnownSecrets
from secret_guard.scanner import Scanner
from secret_guard.transcript import scrub_transcript


def _write_jsonl(path, records: list[object]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


def test_redacts_inside_nested_json_and_keeps_every_line_valid(tmp_path) -> None:
    token = fakes.github_token()
    transcript = tmp_path / "session.jsonl"
    _write_jsonl(
        transcript,
        [
            {"type": "user", "message": {"content": "run the deploy"}},
            {"type": "tool_result", "content": [{"text": f"token={token}\nok"}]},
        ],
    )
    report = scrub_transcript(transcript, Scanner(KnownSecrets.build([])))

    lines = transcript.read_text(encoding="utf-8").splitlines()
    parsed = [json.loads(line) for line in lines]  # still valid JSON
    assert token not in transcript.read_text(encoding="utf-8")
    assert parsed[1]["content"][0]["text"].startswith("token=[REDACTED:")
    assert (report.lines_total, report.lines_changed) == (2, 1)


def test_known_value_with_json_escapable_characters_is_found(tmp_path) -> None:
    # Stored on disk as \" and \\ escapes, so a raw-text search would miss it.
    secret = 'fake"quote\\slash-value'
    transcript = tmp_path / "t.jsonl"
    _write_jsonl(transcript, [{"text": f"pw is {secret}"}])
    assert secret not in transcript.read_text(encoding="utf-8")  # escaped at rest

    scrub_transcript(transcript, Scanner(KnownSecrets.build([secret])))
    assert json.loads(transcript.read_text(encoding="utf-8"))["text"] == (
        "pw is [REDACTED:known-value]"
    )


def test_unchanged_lines_keep_their_exact_bytes(tmp_path) -> None:
    transcript = tmp_path / "t.jsonl"
    original = '{"a": 1,   "b": "spaced"}\n{"c": "' + fakes.aws_access_key_id() + '"}\n'
    transcript.write_text(original, encoding="utf-8")
    scrub_transcript(transcript, Scanner(KnownSecrets.build([])))
    assert (
        transcript.read_text(encoding="utf-8").splitlines()[0]
        == '{"a": 1,   "b": "spaced"}'
    )


def test_non_json_lines_fall_back_to_raw_redaction(tmp_path) -> None:
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(
        "partial line " + fakes.stripe_test_key() + "\n", encoding="utf-8"
    )
    report = scrub_transcript(transcript, Scanner(KnownSecrets.build([])))
    assert (
        transcript.read_text(encoding="utf-8") == "partial line [REDACTED:stripe-key]\n"
    )
    assert report.by_rule["stripe-key"] == 1


def test_clean_file_is_not_rewritten_and_mode_is_preserved(tmp_path) -> None:
    transcript = tmp_path / "t.jsonl"
    _write_jsonl(transcript, [{"text": "nothing here"}])
    transcript.chmod(0o600)
    before = transcript.stat().st_mtime_ns
    assert (
        scrub_transcript(transcript, Scanner(KnownSecrets.build([]))).lines_changed == 0
    )
    assert transcript.stat().st_mtime_ns == before

    _write_jsonl(transcript, [{"text": fakes.github_token()}])
    transcript.chmod(0o600)
    scrub_transcript(transcript, Scanner(KnownSecrets.build([])))
    assert stat.S_IMODE(transcript.stat().st_mode) == 0o600
    assert not list(tmp_path.glob("*.tmp"))  # temp file was renamed, not left behind


def test_missing_transcript_is_a_no_op(tmp_path) -> None:
    report = scrub_transcript(
        tmp_path / "absent.jsonl", Scanner(KnownSecrets.build([]))
    )
    assert report.lines_total == 0
