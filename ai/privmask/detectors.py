"""CLI와 평가 스크립트가 같은 방식으로 탐지기를 만드는 함수."""

from .detection import LocalModelDetector
from .protocol import PrivacyError

METHODS = ("llm", "ner", "privacy_filter", "combined")


def build_detector(
    method,
    *,
    directory=None,
    quantized=False,
    threshold=0.0,
    contacts=False,
    base_url="http://127.0.0.1:8081/v1",
    model="local",
    api_key=None,
    strategy="verified",
    keep_all_labels=False,
    ner_directory=None,
    pf_directory=None,
    combination=None,
    pf_threshold=None,
    strip_josa=None,
    strip_honorific=None,
    ner_window=None,
    config=None,
):
    """keep_all_labels는 평가 전용이다. 버린 라벨은 detector.discarded_mentions에 담긴다."""
    if method not in METHODS:
        raise PrivacyError("invalid_detector_method", stage="detection")
    # 선택 의존성(onnxruntime·torch)은 해당 경로를 고를 때만 불러온다.
    if method == "ner":
        from .ner import NERDetector

        return NERDetector(directory, quantized, keep_all_labels=keep_all_labels)
    if method == "privacy_filter":
        from .privacy_filter import PrivacyFilterDetector

        return PrivacyFilterDetector.from_dir(
            directory, threshold, contacts, keep_all_labels=keep_all_labels
        )
    if method == "combined":
        from .combined import CombinedDetector

        # 결합 설정의 기본값은 privmask/combined.toml(내부 평가로 정함)을 따른다.
        return CombinedDetector.from_dirs(
            ner_directory,
            pf_directory,
            quantized,
            strategy=combination,
            pf_threshold=pf_threshold,
            strip_josa=strip_josa,
            strip_honorific=strip_honorific,
            ner_window=ner_window,
            keep_all_labels=keep_all_labels,
            config=config,
        )
    if keep_all_labels:
        # LLM 탐지 결과에는 모델 라벨이 없어 버린 라벨을 돌려줄 수 없다.
        raise PrivacyError("keep_all_labels_unsupported", stage="detection")
    return LocalModelDetector(base_url, model, api_key, strategy=strategy)
