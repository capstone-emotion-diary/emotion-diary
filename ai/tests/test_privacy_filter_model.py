"""실제 Privacy Filter 모델로 도는 테스트. 모델 파일이 없으면 건너뛴다."""

from pathlib import Path

import pytest

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "privacy-filter"

pytestmark = [
    pytest.mark.privacy_filter_model,
    pytest.mark.skipif(
        not (MODEL_DIR / "manifest.json").exists(),
        reason="python -m scripts.setup_privacy_filter 로 모델을 먼저 준비",
    ),
]


@pytest.fixture(scope="module")
def detector():
    from privmask.privacy_filter import PrivacyFilterDetector

    return PrivacyFilterDetector.from_dir(MODEL_DIR)


def test_real_model_returns_valid_source_offsets(detector):
    text = "My friend Alice Kim called me at 010-1234-5678 yesterday."
    mentions = detector.detect(text)
    for mention in mentions:
        assert text[mention.start : mention.end] == mention.surface
        assert mention.type in ("PERSON", "PHONE", "EMAIL")
    assert any(m.type == "PERSON" for m in mentions)
    assert [m.source for m in mentions if m.type == "PHONE"] == ["rule"]


def test_real_model_never_returns_organization(detector):
    text = "가람대학교 도서관에서 공부했다."
    assert all(m.type != "ORGANIZATION" for m in detector.detect(text))
