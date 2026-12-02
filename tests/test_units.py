from phonedoctor.core.units import (charge_to_mah, current_to_ma, human_bytes, is_micro_scale,
                                    temp_to_c, voltage_to_v)


def test_voltage_units():
    assert voltage_to_v("4155000") == 4.155   # uV
    assert voltage_to_v("4012") == 4.012      # mV
    assert voltage_to_v("3.9") == 3.9         # V
    assert voltage_to_v("0") is None
    assert voltage_to_v("abc") is None
    assert voltage_to_v("8800") == 8.8        # dual-cell pack in mV


def test_current_sign_preserved_and_scaled():
    # OPPO-style: mA and charging reported as NEGATIVE (sign-inverted driver)
    micro = is_micro_scale("4012")
    assert micro is False
    assert current_to_ma("-1830", micro) == -1830.0
    # Pixel-style: uA, charging positive
    assert current_to_ma("812000", is_micro_scale("4155000")) == 812.0
    # Xiaomi-style: uA, discharging negative
    assert current_to_ma("-450000", True) == -450.0
    # Without a hint, magnitude decides
    assert current_to_ma("-450000") == -450.0
    assert current_to_ma("1450") == 1450.0


def test_charge_units():
    assert charge_to_mah("3950000") == 3950.0
    assert charge_to_mah("3420") == 3420.0
    assert charge_to_mah("12") is None            # implausible
    assert charge_to_mah(None) is None


def test_temperature():
    assert temp_to_c("286", deci=True) == 28.6
    assert temp_to_c("335") == 33.5               # deci auto-detected
    assert temp_to_c("31") == 31.0                # already degC
    assert temp_to_c("-50", deci=True) == -5.0
    assert temp_to_c("9999") is None


def test_human_bytes():
    assert human_bytes(0) == "0 B"
    assert human_bytes(1536) == "1.5 KB"
    assert human_bytes(None) == "?"
