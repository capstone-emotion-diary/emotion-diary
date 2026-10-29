"""build_detector와 CLI의 탐지기 선택이 기존 동작을 유지하는지 확인한다."""

import json

import pytest

from privmask import cli
from privmask.detection import LocalModelDetector
from privmask.detectors import build_detector
from privmask.protocol import PrivacyError


class FakeDetector:
    source = "fake"
    model = "fake-model"
    metadata = {"windows": 1}

    def detect(self, text):
        return []


class FakeBackend:
    model_id = "fake/privacy-filter@test"
    weights_sha256 = "0" * 64
    max_tokens = 100


def test_unknown_method_rejected():
    with pytest.raises(PrivacyError) as caught:
        build_detector("regex")
    assert caught.value.code == "invalid_detector_method"


def test_llm_does_not_support_keep_all_labels():
    with pytest.raises(PrivacyError) as caught:
        build_detector("llm", keep_all_labels=True)
    assert caught.value.code == "keep_all_labels_unsupported"


def test_llm_receives_options():
    detector = build_detector(
        "llm",
        base_url="http://127.0.0.1:9999/v1",
        model="m",
        api_key="k",
        strategy="joint",
    )
    assert isinstance(detector, LocalModelDetector)
    assert (detector.base_url, detector.model, detector.api_key) == (
        "http://127.0.0.1:9999/v1",
        "m",
        "k",
    )
    assert detector.strategy == "joint"


def test_ner_receives_options(monkeypatch):
    calls = []

    def fake(directory, quantized, keep_all_labels):
        calls.append((directory, quantized, keep_all_labels))
        return FakeDetector()

    monkeypatch.setattr("privmask.ner.NERDetector", fake)
    build_detector("ner", directory="dir", quantized=True, keep_all_labels=True)
    assert calls == [("dir", True, True)]


def test_privacy_filter_receives_options(monkeypatch):
    monkeypatch.setattr(
        "privmask.privacy_filter.TransformersBackend", lambda directory: FakeBackend()
    )
    detector = build_detector(
        "privacy_filter",
        directory="dir",
        threshold=0.5,
        contacts=True,
        keep_all_labels=True,
    )
    assert (detector.threshold, detector.contacts, detector.keep_all_labels) == (
        0.5,
        True,
        True,
    )


@pytest.fixture
def run(tmp_path, monkeypatch):
    calls = []

    def fake_build(method, **options):
        calls.append((method, options))
        return FakeDetector()

    monkeypatch.setattr(cli, "build_detector", fake_build)

    def invoke(*options, item=None):
        source = tmp_path / "input.json"
        source.write_text(
            json.dumps(item or {"request_id": "r1", "text": "산책했다."}),
            encoding="utf-8",
        )
        out = tmp_path / "out.json"
        code = cli.main(
            [
                "--db",
                str(tmp_path / "local.sqlite3"),
                "prepare",
                "--input",
                str(source),
                *options,
                "--out",
                str(out),
            ]
        )
        result = json.loads(out.read_text(encoding="utf-8")) if code == 0 else None
        return code, result, calls

    return invoke


def test_cli_ner_options(run):
    code, result, calls = run("--ner-dir", "ner", "--ner-int8")
    assert code == 0
    assert calls == [("ner", {"directory": "ner", "quantized": True})]
    assert "privacy_filter" not in result["measurement"]


def test_cli_privacy_filter_options(run):
    code, result, calls = run(
        "--pf-dir", "pf", "--pf-threshold", "0.5", "--pf-contacts"
    )
    assert code == 0
    assert calls == [
        ("privacy_filter", {"directory": "pf", "threshold": 0.5, "contacts": True})
    ]
    assert result["measurement"]["privacy_filter"] == {"windows": 1}


def test_cli_llm_default_options(run, monkeypatch):
    monkeypatch.setenv("PRIVMASK_DETECTOR_KEY", "secret-key")
    code, result, calls = run()
    assert code == 0
    assert calls == [
        (
            "llm",
            {
                "base_url": "http://127.0.0.1:8081/v1",
                "model": "Qwen3-1.7B-Q8_0",
                "api_key": "secret-key",
                "strategy": "verified",
            },
        )
    ]
    assert set(result) == {
        "request_id",
        "status",
        "registry_revision",
        "resolution_mode",
        "detection_source",
        "mentions",
        "pending",
        "local_fingerprint",
        "measurement",
    }


@pytest.mark.parametrize(
    ("options", "item", "error"),
    [
        (
            ("--ner-dir", "a", "--pf-dir", "b"),
            {"request_id": "r1", "text": "x", "extra": 1},
            "invalid_input_fields",
        ),
        (
            ("--ner-dir", "a", "--pf-dir", "b", "--pf-contacts"),
            None,
            "conflicting_detectors",
        ),
        (("--pf-contacts",), None, "privacy_filter_options_without_pf_dir"),
        (("--pf-threshold", "0.3"), None, "privacy_filter_options_without_pf_dir"),
    ],
)
def test_cli_validation_order_kept(run, capsys, options, item, error):
    code, _, calls = run(*options, item=item)
    assert code == 2
    assert json.loads(capsys.readouterr().err)["error"] == error
    assert calls == []


def test_cli_combined_uses_config_default_strategy(run):
    code, result, calls = run("--combined", "--ner-dir", "ner", "--ner-int8")
    assert code == 0
    assert calls == [
        (
            "combined",
            {
                "ner_directory": "ner",
                "pf_directory": None,
                "quantized": True,
                "combination": None,
            },
        )
    ]
    assert result["measurement"]["combined"] == {"windows": 1}
    assert "privacy_filter" not in result["measurement"]


def test_cli_combined_allows_both_model_dirs_and_strategy(run):
    code, _, calls = run(
        "--combined", "--ner-dir", "n", "--pf-dir", "p", "--strategy", "union"
    )
    assert code == 0
    assert calls[0][1]["pf_directory"] == "p"
    assert calls[0][1]["combination"] == "union"


@pytest.mark.parametrize(
    ("options", "error"),
    [
        (("--combined", "--strategy", "joint"), "invalid_combined_strategy"),
        (("--strategy", "union"), "combined_strategy_requires_combined"),
        (("--combined", "--pf-contacts"), "privacy_filter_options_with_combined"),
        (
            ("--combined", "--pf-threshold", "0.5"),
            "privacy_filter_options_with_combined",
        ),
    ],
)
def test_cli_combined_validation(run, capsys, options, error):
    code, _, calls = run(*options)
    assert code == 2
    assert json.loads(capsys.readouterr().err)["error"] == error
    assert calls == []


@pytest.mark.parametrize(
    ("strategy", "ner", "error"),
    [
        (None, None, "combined_requires_ner_dir"),
        ("union", "n", "combined_requires_pf_dir"),
    ],
)
def test_combined_requires_model_dirs(strategy, ner, error):
    from privmask.combined import CombinedDetector

    with pytest.raises(PrivacyError) as caught:
        CombinedDetector.from_dirs(ner, None, strategy=strategy)
    assert caught.value.code == error
