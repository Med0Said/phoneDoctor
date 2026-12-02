"""Stage 4: liquid exposure evidence and risk assessment."""
from conftest import FakeDevice, by_id, sample
from phonedoctor.core.checks import ScanOptions, checks_for
from phonedoctor.core.checks.base import ScanContext
from phonedoctor.core.checks.liquid import LiquidCheck, parse_port_status, rapid_reconnects, reassess
from phonedoctor.core.liquid import (LIKELY, MODERATE, NONE_FOUND, POSSIBLE, STRONG, WEAK, Evidence, assess,
                                     lci_guide, user_evidence)
from phonedoctor.core.models import CheckResult, Kind, ScanResult, Status
from phonedoctor.core.runner import run_scan
from phonedoctor.report.html_report import render_html


def ev(strength, n=1):
    return [Evidence(f"e{i}", "x", strength) for i in range(n)]


# ---------------------------------------------------------------- scoring rules

def test_nothing_is_none_found():
    assert assess([])[0] == NONE_FOUND


def test_weak_signals_alone_never_likely():
    level, total = assess(ev(WEAK, 20))
    assert level == POSSIBLE and total == 3.0        # capped


def test_single_weak_is_none_found():
    assert assess(ev(WEAK))[0] == NONE_FOUND


def test_moderate_alone_is_possible_not_likely():
    assert assess(ev(MODERATE, 5))[0] == POSSIBLE


def test_strong_alone_possible_strong_plus_support_likely():
    assert assess(ev(STRONG))[0] == POSSIBLE
    assert assess(ev(STRONG) + ev(WEAK))[0] == LIKELY
    assert assess(ev(STRONG, 2))[0] == LIKELY


def test_user_checklist_evidence():
    e = user_evidence({"lci": "red", "corrosion": False, "fog": None, "muffled": True, "history": True})
    assert {x.id for x in e} == {"user.lci", "user.muffled", "user.history"}
    assert all(x.source == "user-reported" for x in e)
    assert assess(e)[0] == LIKELY                     # red LCI (strong) + history + muffled
    assert assess(user_evidence({"lci": "white"}))[0] == NONE_FOUND


def test_lci_guides():
    assert "SIM" in lci_guide("Samsung") and "SIM" in lci_guide("OPPO")
    assert "headphone jack" in lci_guide("unknown-brand")


# ---------------------------------------------------------------- parsers

def test_port_status_and_reconnects():
    p = parse_port_status(sample("pixel", "usb_contaminant.txt"))
    assert p["contaminant"] == "detected"
    assert p["compliance"] == ["other", "missing_rp"]
    assert rapid_reconnects(p["events"]) == 3


def test_real_oppo_port_not_supported():
    p = parse_port_status(sample("oppo_a3x_real", "usb.txt"))
    assert p["contaminant"] == "not-supported" and p["compliance"] == []


# ---------------------------------------------------------------- check

def ctx_for(vendor, **extra):
    return ScanContext(device=FakeDevice(vendor, extra=extra), options=ScanOptions())


def test_moisture_detected_log_and_port_is_likely():
    ctx = ctx_for("pixel", **{"dumpsys usb": sample("pixel", "usb_contaminant.txt"),
                              "logcat ": sample("pixel", "logcat_moisture.txt")})
    r = by_id(LiquidCheck().run(ctx))
    assert r["liquid.port"].status == Status.CRITICAL
    risk = r["liquid.risk"]
    assert risk.value == LIKELY and risk.status == Status.CRITICAL
    ids = {e["id"] for e in risk.raw_data["evidence_auto"]}
    assert {"usb.contaminant", "log.moisture", "log.charge_moisture", "usb.compliance",
            "usb.reconnects", "log.touch"} <= ids


def test_negated_and_unrelated_lines_ignored():
    log = ("--------- beginning of main\n"
           "12-01 18:05:00.000  1200  1300 I UsbPortManager: contaminant_presence_status=not-detected\n"
           "12-01 18:05:01.000  1200  1300 I UsbPortManager: Moisture not detected\n"
           "12-01 18:07:00.000  3229  3235 E Diag_Lib: ims_rtp_qmi_handler waiting on select thread\n")
    r = by_id(LiquidCheck().run(ctx_for("oppo_a3x_real", **{"logcat ": log})))
    assert r["liquid.risk"].value == NONE_FOUND


def test_real_oppo_none_found_and_wording():
    r = by_id(LiquidCheck().run(ctx_for("oppo_a3x_real")))
    assert r["liquid.port"].status == Status.SKIPPED
    risk = r["liquid.risk"]
    assert risk.value == NONE_FOUND and risk.status == Status.OK
    assert "cannot confirm or rule out" in risk.details
    assert "checklist" in risk.details
    for text in (risk.value, risk.details, risk.recommendation):
        assert "no water damage" not in text.lower()


def test_weak_prior_results_only_possible_at_most():
    ctx = ctx_for("oppo_a3x_real")
    for rid, st in (("sensors.s_proximity", Status.WARNING), ("display.errors", Status.WARNING),
                    ("camera_audio.audio_errors", Status.WARNING), ("software.reboots", Status.CRITICAL),
                    ("battery.temperature", Status.WARNING), ("battery.voltage", Status.WARNING)):
        ctx.results.append(CheckResult(id=rid, category="x", title=rid, status=st, value="v"))
    risk = by_id(LiquidCheck().run(ctx))["liquid.risk"]
    assert risk.value == POSSIBLE                    # never LIKELY from weak signals alone


def test_no_data_at_all_is_unknown():
    risk = by_id(LiquidCheck().run(ctx_for("nonexistent-vendor")))["liquid.risk"]
    assert risk.status == Status.UNKNOWN


# ---------------------------------------------------------------- scan integration

def test_reassess_after_checklist_survives_json(tmp_path):
    scan = run_scan(FakeDevice("oppo_a3x_real"), ScanOptions())
    p = tmp_path / "s.json"
    scan.save(p)
    scan = ScanResult.load(p)
    before = scan.overall_score
    reassess(scan, {"lci": "red", "corrosion": True})
    risk = next(r for r in scan.results if r.id == "liquid.risk")
    assert risk.value == LIKELY and risk.status == Status.CRITICAL
    assert scan.overall_score < before
    assert scan.options["liquid_answers"]["lci"] == "red"
    html = render_html(scan)
    assert "user-reported" in html and "Liquid contact indicator is red" in html
    assert "cannot confirm or rule out" in html


def test_liquid_option_off():
    assert "liquid" not in [c.id for c in checks_for(ScanOptions(liquid=False))]
    assert "liquid" in [c.id for c in checks_for(ScanOptions())]


def test_liquid_runs_after_checks_it_reuses():
    ids = [c.id for c in checks_for(ScanOptions())]
    for dep in ("battery", "sensors", "display", "camera_audio", "software"):
        assert ids.index(dep) < ids.index("liquid")
