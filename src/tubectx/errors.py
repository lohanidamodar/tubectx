"""Every expected failure: a stable code for programs, a message, a next step, and an exit code."""

from __future__ import annotations

import json

EXIT = {
    "error": 1,
    "usage": 2,
    "sign_in_needed": 3,
    "wrong_channel": 3,
    "invalid_file": 4,
    "quota_exceeded": 5,
    "upload_limit": 5,
    "confirmation_needed": 6,
    "already_uploaded": 7,
    "possible_duplicate": 7,
    "not_uploaded": 7,
    "not_found": 7,
    "incomplete": 8,
    "network": 9,
}


class TubectxError(Exception):
    def __init__(self, code: str, message: str, hint: str | None = None, **details):
        super().__init__(message)
        self.code, self.message, self.hint, self.details = code, message, hint, details

    @property
    def exit_code(self) -> int:
        return EXIT.get(self.code, 1)

    def as_dict(self) -> dict:
        out = {"code": self.code, "message": self.message}
        if self.hint:
            out["hint"] = self.hint
        return {**out, **self.details}


def from_http(error, context: str | None = None) -> TubectxError:
    """Turn a googleapiclient HttpError into something a person or an agent can act on."""
    status = int(error.resp.status)
    reason, message = "", str(error)
    try:
        body = json.loads(error.content)["error"]
        message = body.get("message", message)
        reason = (body.get("errors") or [{}])[0].get("reason", "")
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    details = {"reason": reason, "httpStatus": status}
    login = f"tubectx login {context}" if context else "tubectx login"
    if reason in ("quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded"):
        return TubectxError(
            "quota_exceeded", f"The Google project's YouTube quota is used up: {message}",
            "Daily quota resets at midnight Pacific Time. Run the same command again after that.", **details)
    if reason == "uploadLimitExceeded":
        return TubectxError(
            "upload_limit", "This channel has reached YouTube's upload limit for now.",
            "Wait, usually up to 24 hours, then run the same command again.", **details)
    if reason == "accessNotConfigured":
        return TubectxError(
            "error", "The YouTube Data API is not turned on in the Google Cloud project.",
            "Enable 'YouTube Data API v3' in the Google Cloud console.", **details)
    if status == 401 or reason in ("insufficientPermissions", "authError"):
        return TubectxError(
            "sign_in_needed", f"YouTube refused this sign-in: {message}",
            f"A person needs to run: {login}", **details)
    if status == 404:
        return TubectxError("not_found", message, **details)
    return TubectxError("error", f"YouTube refused the request ({status} {reason}): {message}", **details)
