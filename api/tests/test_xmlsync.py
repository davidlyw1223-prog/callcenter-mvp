"""Dialplan rendering does not need FreeSWITCH or FastAPI."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.util import mask_number, xml_attr
from app.xmlsync import render_bundle, render_user


def test_user_escapes_password() -> None:
    xml = render_user({"extension": "1001", "display_name": "A&B", "password": 'p<q"'})
    assert "A&amp;B" in xml
    assert "p&lt;q&quot;" in xml
    assert 'id="1001"' in xml


def test_ivr_hunts_queue_members_and_blocks_pstn() -> None:
    xml = render_bundle(
        ivr={"extension": "9100", "name": "demo"},
        extensions_by_option={"1": ["1001", "1003"], "2": []},
        welcome_file="/var/lib/cc/ivr/welcome.wav",
        invalid_file="/var/lib/cc/ivr/invalid.wav",
        unavailable_file="/var/lib/cc/ivr/unavailable.wav",
    )
    assert 'expression="^9100$"' in xml
    assert "user/1001|user/1003" in xml
    assert "NO_ROUTE_DESTINATION" in xml
    assert "ivr-opt-1" in xml
    assert "cc-extra-agents" in xml


def test_mask_long_numbers_only() -> None:
    assert mask_number("1001") == "1001"
    assert mask_number("13812348000") == "138****00"
    assert xml_attr("a&b") == "a&amp;b"


if __name__ == "__main__":
    test_user_escapes_password()
    test_ivr_hunts_queue_members_and_blocks_pstn()
    test_mask_long_numbers_only()
    print("ok")
