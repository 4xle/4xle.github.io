"""Obviously fake credentials, assembled at test time.

No string in this repository looks like a live key on its own: every
prefix is split into fragments and every body is a repeating, readable
filler (``FakeTestValue0...``). That keeps secret scanners and push
protection quiet while still exercising the real format rules.
"""

import base64
import json


def filler(length: int, alphabet: str = "FakeTestValue0123456789") -> str:
    return (alphabet * (length // len(alphabet) + 1))[:length]


def aws_access_key_id() -> str:
    return "AK" + "IA" + filler(16, "FAKE0123456789TEST")


def github_token() -> str:
    return "gh" + "p_" + filler(36)


def stripe_test_key() -> str:
    return "sk" + "_te" + "st_" + filler(24)


def anthropic_key() -> str:
    return "sk" + "-ant-" + filler(40)


def openai_style_key() -> str:
    return "sk" + "-proj-" + filler(40)


def slack_webhook() -> str:
    return "https://hooks." + "slack.com/services/" + "TFAKE00/BFAKE00/" + filler(24)


def pem_header() -> str:
    return "-----" + "BEGIN " + "PRIVATE" + " KEY" + "-----"


def jwt() -> str:
    def part(obj: dict[str, str]) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")

    return ".".join([part({"alg": "none"}), part({"sub": "fake-user-001"}), filler(16)])


def opaque_password() -> str:
    """Shapeless, like a database password: only exact-value matching can find it."""
    return "correct-" + "horse-" + "battery-" + "staple-fake"
