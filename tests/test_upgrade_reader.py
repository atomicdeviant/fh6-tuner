from unittest.mock import Mock

import pytest

from tuning_companion.garage import GarageController
from tuning_companion.ocr import WindowsOCR
from tuning_companion.screen_layout import ScreenUnreadable
from tuning_companion.upgrade_reader import read_upgrade, text_in
from tuning_companion.windows_control import ControlError


def ocr(*words):
    return {
        "width": 2560, "height": 1440,
        "lines": [{"text": text, "words": [{"text": text, "x": x, "y": y, "w": width, "h": 18}]}
                  for text, x, y, width in words],
    }


def native_frame(footer="Y Toggle"):
    return ocr(("2001 Example GT", 210, 60, 130), ("849", 127, 60, 36),
               ("Platform and Handling", 128, 170, 210),
               ("Stock Front Anti-roll Bars", 129, 880, 235), (footer, 252, 1340, 90))


SELECTION = (.046875, .15949, .13203, .30879)
BADGE = ("INSTALLED", 173, 256, 111)


def test_normalization_recovers_only_the_selected_installed_badge():
    native = native_frame()
    with pytest.raises(ControlError, match="layout is not supported"):
        read_upgrade(native, SELECTION, True)
    recovered = read_upgrade(native, SELECTION, True, lambda *_: ocr(BADGE))
    assert recovered["installed"] and recovered["caption"] == "Stock Front Anti-roll Bars"
    assert (recovered["width"], recovered["height"]) == (2560, 1440)


@pytest.mark.parametrize("badge_ocr", [
    ocr(("INSTALLED", 390, 256, 111)),
    ocr(("INSTALLED", 290, 256, 111)),
    ocr(("OWNED", 173, 256, 111)),
    ocr(BADGE, ("INSTALLED", 390, 256, 111)),
    ocr(BADGE, ("Enter Install", 252, 1340, 120)),
    {**ocr(BADGE), "width": 1920, "height": 1080},
])
def test_normalization_rejects_ambiguous_or_outside_badges(badge_ocr):
    with pytest.raises(ControlError, match="layout is not supported"):
        read_upgrade(native_frame(), SELECTION, True, lambda *_: badge_ocr)


@pytest.mark.parametrize("second", [BADGE, ("INSTALLED", 193, 256, 111), ("NOT INSTALLED", 173, 256, 111)])
def test_selected_tile_gray_and_contrast_must_agree(second):
    def reread(region, preprocess):
        if preprocess is None:
            assert region == [0, 0, 1, 1]
            return ocr()
        assert region[0:2] == list(SELECTION[0:2])
        assert region[3] == pytest.approx((SELECTION[3] - SELECTION[1]) * .28)
        return ocr(BADGE if preprocess == "gray" else second)

    if second == BADGE:
        assert read_upgrade(native_frame(), SELECTION, True, reread)["installed"]
    else:
        with pytest.raises(ControlError, match="layout is not supported"):
            read_upgrade(native_frame(), SELECTION, True, reread)


@pytest.mark.parametrize("footer,basket", [
    ("Enter Install Y Toggle", True), ("Y Toggle", False), ("Y Toggle", None),
])
def test_normalization_never_recovers_from_preview_or_unverified_basket(footer, basket):
    def forbidden(*_):
        pytest.fail("Unverified or purchase screen reached the badge recovery pass")

    with pytest.raises(ControlError):
        read_upgrade(native_frame(footer), SELECTION, basket, forbidden)


def test_normalization_does_not_override_a_native_not_installed_reading():
    native = native_frame()
    native["lines"] += ocr(("NOT INSTALLED", 163, 256, 135))["lines"]
    page = read_upgrade(native, SELECTION, True, lambda *_: pytest.fail("Contradictory native badge"))
    assert not page["installed"]


@pytest.mark.parametrize("label", ["OWNED", "NOT INSTALLED"])
def test_contradictory_badge_on_selected_tile_is_never_installed(label):
    conflict = (label, 170, 277, 130)
    native = native_frame()
    native["lines"] += ocr(BADGE, conflict)["lines"]
    assert not read_upgrade(native, SELECTION, True)["installed"]

    def reread(region, preprocess):
        assert region == [0, 0, 1, 1]
        assert preprocess is None
        return ocr(BADGE, conflict)

    with pytest.raises(ControlError, match="layout is not supported"):
        read_upgrade(native_frame(), SELECTION, True, reread)


def header(name, pi=849):
    return {**ocr((name, 210, 60, 240), (str(pi), 127, 60, 36)), "transform": {}}


@pytest.mark.parametrize(("second_name", "second_pi"), [
    ("2001 Example GT", 849),
    ("2002 Example GT", 849),
    ("2001 Example GT", 848),
])
def test_recorded_identity_recovery_requires_two_exact_reads(tmp_path, monkeypatch, second_name, second_pi):
    native = native_frame()
    native["lines"][0] = header("2002 Example GT")["lines"][0]
    garage = GarageController(tmp_path, telemetry=None)
    garage.session = "synthetic"
    garage.installed_build = {"id": garage.session, "car_name": "2001 Example GT", "pi": 849}
    garage.game = Mock()
    garage.game.size = (2560, 1440)
    garage.game.capture.return_value = {"width": 2560, "height": 1440}
    garage.ocr = Mock()
    garage.ocr.read.side_effect = [
        native, header("2002 Example GT"), header("2001 Example GT"), header(second_name, second_pi),
        ocr(BADGE),
    ]
    monkeypatch.setattr("tuning_companion.garage.selected_box", lambda *_: SELECTION)
    monkeypatch.setattr("tuning_companion.garage.upgrade_layout", lambda *_, **__: {"regions": {}, "text_height": 24})
    counter = {"state": "empty", "zero_similarity": 1}
    basket = {"state": "empty", "counters": [counter, counter]}
    monkeypatch.setattr("tuning_companion.garage.basket_status", lambda *_: basket)
    monkeypatch.setattr("tuning_companion.garage.controller_confirm_prompt", lambda *_: False)
    if (second_name, second_pi) != ("2001 Example GT", 849):
        with pytest.raises(ScreenUnreadable, match="differs from the verified car"):
            garage._read_upgrade_once()
        assert garage.game.guard.call_count == 1
    else:
        page = garage._read_upgrade_once()
        assert (page["car_name"], page["pi"], page["installed"]) == ("2001 Example GT", 849, True)
        assert garage.game.guard.call_count == 2
    assert [entry["purpose"] for entry in garage.last_upgrade_raw["ocr_crops"]] == [
        "verified upgrade header", "verified upgrade header",
    ]


def test_header_gap_diagnostics_are_available_on_first_capture(tmp_path, monkeypatch):
    frame = ocr(("849", 127, 60, 36))
    name = ocr(("2001", 210, 60, 53), ("Example", 278, 60, 82), ("GT", 423, 60, 35))
    frame["lines"].append({"text": "2001 Example GT", "words": [line["words"][0] for line in name["lines"]]})
    size = (2560, 1440)
    pixels = bytearray(size[0] * size[1] * 4)
    for y in range(61, 76):
        begin = (y * size[0] + 381) * 4
        pixels[begin:begin + 20 * 4] = b"\xff" * (20 * 4)
    reader = WindowsOCR()
    reader.set_frame(pixels, size)
    recovered = {**ocr(("Apex", 381, 60, 30)), "transform": {}}
    monkeypatch.setattr(reader, "read", Mock(return_value=recovered))
    reader.recover_header_gaps(tmp_path / "synthetic.png", frame, 24)
    assert [crop["purpose"] for crop in frame["ocr_crops"]] == ["car header gap", "car header gap"]
    assert text_in({**frame, "lines": frame["identity_lines"]}, (.075, .68, .025, .085)) == ["2001 Example Apex GT"]
