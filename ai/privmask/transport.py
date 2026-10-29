"""응답 크기를 제한한 JSON HTTP 클라이언트. 탐지는 루프백으로 제한한다."""

import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request

from .protocol import ERROR_STAGES, REMOTE_ERRORS, PrivacyError, canonical_json


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise PrivacyError("http_redirect_rejected")


def check_url(url, local_only=False):
    parsed = urllib.parse.urlsplit(url)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise PrivacyError("invalid_endpoint")
    if parsed.query or parsed.fragment:
        raise PrivacyError("invalid_endpoint")
    if local_only:
        try:
            local = ipaddress.ip_address(parsed.hostname).is_loopback
        except ValueError:
            local = parsed.hostname == "localhost"
        if not local:
            raise PrivacyError("detector_must_be_local")
    return url.rstrip("/")


def post_json(url, body, api_key=None, timeout=120, local_only=False):
    check_url(url, local_only)
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if api_key:
        headers["Authorization"] = "Bearer " + api_key
    request = urllib.request.Request(
        url, data=canonical_json(body).encode("utf-8"), headers=headers
    )
    # 원문 탐지가 기기 밖으로 우회되지 않도록 환경 프록시를 사용하지 않는다.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise PrivacyError("http_response_too_large")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise PrivacyError("invalid_http_json")
        return result
    except PrivacyError:
        raise
    except urllib.error.HTTPError as exc:
        code = exc.code
        remote_code, stage = None, "transport"
        try:
            raw = exc.read(4097)
            if len(raw) <= 4096:
                error = json.loads(raw)
                if (
                    isinstance(error, dict)
                    and isinstance(error.get("error"), str)
                    and error["error"] in REMOTE_ERRORS
                ):
                    remote_code = error["error"]
                    if (
                        isinstance(error.get("stage"), str)
                        and error["stage"] in ERROR_STAGES
                    ):
                        stage = error["stage"]
        except (OSError, ValueError):
            pass
        finally:
            exc.close()
        raise PrivacyError(
            "http_status_" + str(code), stage=stage, remote_code=remote_code
        ) from None
    except (OSError, ValueError, urllib.error.URLError):
        raise PrivacyError("http_request_failed") from None


def chat(
    base_url,
    model,
    messages,
    *,
    api_key=None,
    local_only=False,
    structured=False,
    max_tokens=1536,
    grammar=None,
):
    body = {
        "model": model,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    if structured:
        body["response_format"] = {"type": "json_object"}
        if isinstance(structured, dict):
            body["response_format"]["schema"] = structured
    if grammar is not None:
        body["grammar"] = grammar
    result = post_json(
        check_url(base_url, local_only) + "/chat/completions",
        body,
        api_key,
        local_only=local_only,
    )
    try:
        choice = result["choices"][0]
        if choice.get("finish_reason") not in ("stop", None):
            raise PrivacyError("model_output_truncated")
        content = choice["message"]["content"]
        if not isinstance(content, str) or not content.strip():
            raise PrivacyError("model_output_empty")
        return content
    except (KeyError, IndexError, TypeError):
        raise PrivacyError("invalid_model_response") from None
