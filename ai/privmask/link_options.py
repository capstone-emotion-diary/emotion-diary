"""대화와 파일 CLI가 같은 검증된 대상 연결 설정을 사용한다."""

import argparse

from .linking import DEFAULT_LINK_FORMAT, DEFAULT_LINK_MODEL
from .protocol import PrivacyError


def add_link_options(parser):
    parser.add_argument(
        "--link-context",
        action="store_true",
        help="임베딩 상위 N개 + 로컬 LLM 대상 판정",
    )
    parser.add_argument("--link-top-k", type=int, default=5)
    parser.add_argument(
        "--early-collision-review",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="자동 탐지한 단일 기관명이 확인된 여러 기관에 있으면 판정 모델 호출 전에 보류",
    )
    parser.add_argument(
        "--link-wire-format",
        choices=["legacy", "input", "compact"],
        default=DEFAULT_LINK_FORMAT,
        help="로컬 동일인 판정의 입출력 형식",
    )
    parser.add_argument("--link-e5-dir", help="로컬 E5 모델 폴더")
    parser.add_argument(
        "--link-e5-file",
        default="model_qint8_avx512_vnni.onnx",
        help="manifest에 해시가 있는 ONNX 파일; Android는 ARM 호환 파일 사용",
    )
    parser.add_argument("--link-model-url", default="http://127.0.0.1:8081/v1")
    parser.add_argument("--link-model", default=DEFAULT_LINK_MODEL)
    parser.add_argument(
        "--link-model-revision",
        help="GGUF 해시 또는 고정 revision; 실행 모델과 일치시킬 것",
    )


def context_resolver(args):
    if not args.link_context:
        return None
    if not args.link_e5_dir:
        raise PrivacyError("link_embedding_required", stage="identity")
    from privacy_memory.semantic import E5Embedder

    from .collision_review import CollisionReviewResolver
    from .linking import LocalLinkJudge
    from .retrieval import CandidateRetriever

    return CollisionReviewResolver(
        CandidateRetriever(
            E5Embedder(args.link_e5_dir, model_file=args.link_e5_file), args.link_top_k
        ),
        LocalLinkJudge(
            args.link_model_url,
            args.link_model,
            model_revision=args.link_model_revision,
            wire_format=args.link_wire_format,
        ),
        review_people=False,
        early_collision_review=getattr(args, "early_collision_review", True),
    )
