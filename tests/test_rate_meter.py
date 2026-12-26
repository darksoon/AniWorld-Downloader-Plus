from aniworld_plus.models.common.common import RateMeter

MB = 1024 * 1024


def test_bursts_give_a_steady_rate():
    meter = RateMeter()
    shown = []
    for second in range(40):  # 8 MB every fourth second
        meter.add((second // 4) * 8 * MB, now=second)
        shown.append(meter.label())
    assert shown[0] == ""
    assert all(1.2 <= float(text.split()[0]) <= 2.5 for text in shown[14:])


def test_a_stalled_download_drops_to_zero():
    meter = RateMeter()
    for second in range(30):
        meter.add(min(second, 10) * MB, now=second)
    assert meter.label() == "0.0 MB/s"


def test_nothing_is_shown_too_early():
    meter = RateMeter()
    meter.add(0, now=0)
    meter.add(5 * MB, now=0.3)
    assert meter.label() == ""
