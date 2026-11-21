from __future__ import annotations

import base64
import json
import re
from collections.abc import Callable
from contextlib import closing
from datetime import date
from decimal import Decimal
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from webbrowser import Error as BrowserError

from .state import Candidate, State

GMAIL_CREDENTIALS = Path("data/gmail-credentials.json")
GMAIL_TOKEN = Path("data/gmail-token.json")

_GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
_GMAIL_MESSAGES = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
_FLIGHTS_SENDER = "noreply-travel@google.com"
_UP = re.compile(
    r"\b(?:prices?|fares?)\s+(?:(?:are|is|have|has|may|will|likely|expected|projected|to)\s+)*"
    r"(?:increas\w*|rose|risen|ris(?:e|ing)|go(?:ne)?\s+up|went\s+up|up)\b"
    r"|\b(?:price|fare)\s+(?:increase|rise)\b|(?:가격|운임)\s*(?:이|은)?\s*(?:오를|올랐|인상|상승)",
    re.IGNORECASE,
)
_DOWN = re.compile(
    r"\b(?:prices?|fares?)\s+(?:(?:have|has)\s+)?"
    r"(?:dropped|decreased|fell|fallen|gone\s+down|went\s+down)\b"
    r"|^(?:flight\s+)?(?:price|fare)\s+drop(?=\s*[:!]|$)|(?:가격|운임)\s*(?:이|은)?\s*(?:하락|인하|내렸|떨어졌)",
    re.IGNORECASE,
)
_CURRENCY = r"(?:US\$|CA\$|A\$|S\$|HK\$|\$|₩|€|£|¥|KRW|USD|JPY|EUR|GBP)"
_AMOUNT = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?"
_NOW_WAS = re.compile(
    rf"\bnow\s+(?P<currency>{_CURRENCY})\s*(?P<now>{_AMOUNT})\s*"
    rf"\(\s*was\s+(?P=currency)\s*(?P<was>{_AMOUNT})\s*\)",
    re.IGNORECASE,
)
_ROUTE = re.compile(
    r"\b(?P<origin>[A-Z]{3})\b\)?\s*(?:(?i:to\b)|→|->|[-–—])\s*"
    r"(?:[^()\n,]{1,45}\()?\b(?P<destination>[A-Z]{3})\b"
    r"|\b(?P<origin_ko>[A-Z]{3})\s*발\s*(?P<destination_ko>[A-Z]{3})\s*행"
)
_ISO = r"\d{4}-\d{2}-\d{2}"
_RANGE_SEPARATOR = r"\s*(?:to\b|~|[–—-]|→)\s*"
_ISO_RANGE = re.compile(rf"(?<!\d)({_ISO}){_RANGE_SEPARATOR}({_ISO})(?!\d)", re.IGNORECASE)
_WEEKDAYS = {name: i for i, name in enumerate(["mon", "tue", "wed", "thu", "fri", "sat", "sun"])}
_MONTHS = {
    name: i
    for i, name in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}
_DAY = r"Mon|Tue|Wed|Thu|Fri|Sat|Sun"
_MONTH = r"Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"


def _english_date(label: str) -> str:
    return (
        rf"(?:(?P<{label}_weekday>{_DAY})\w*,?\s+)?"
        rf"(?P<{label}_month>{_MONTH})[a-z]*\.?\s+(?P<{label}_day>\d{{1,2}})"
        rf"(?:,?\s+(?P<{label}_year>\d{{4}}))?"
    )


_ENGLISH_RANGE = re.compile(
    rf"\b{_english_date('out')}{_RANGE_SEPARATOR}{_english_date('back')}(?!\d)", re.IGNORECASE
)
_KOREAN_DATE = (
    r"(?:(?P<{label}_year>\d{{4}})\s*년\s*)?(?P<{label}_month>\d{{1,2}})\s*월"
    r"\s*(?P<{label}_day>\d{{1,2}})\s*일(?:\s*\([월화수목금토일]\))?"
)
_KOREAN_RANGE = re.compile(
    rf"(?<!\d){_KOREAN_DATE.format(label='out')}{_RANGE_SEPARATOR}"
    rf"{_KOREAN_DATE.format(label='back')}"
)


class IntegrationError(RuntimeError):
    pass


class _VisibleText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in {"head", "script", "style"}:
            self.hidden += 1
        elif tag in {"br", "div", "p", "td", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"head", "script", "style"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def _body_text(message: EmailMessage) -> str:
    texts = []
    for content_type in ("plain", "html"):
        part = message.get_body(preferencelist=(content_type,))
        if part is None:
            continue
        content = part.get_content(errors="replace")[:100_000]
        if content_type == "html":
            parser = _VisibleText()
            parser.feed(content)
            content = "".join(parser.parts)
        texts.append(content)
    return "\n".join(texts)


def _sender_authenticated(message: EmailMessage) -> bool:
    if parseaddr(str(message.get("From", "")))[1].lower() != _FLIGHTS_SENDER:
        return False
    results = str(message.get("Authentication-Results", "")).lower()
    if not results.startswith("mx.google.com;"):
        return False
    return bool(
        any(
            re.match(r"\s*dkim=pass\b", result)
            and re.search(r"\bheader\.i=(?:[^;\s]*?)@google\.com(?=[\s;]|$)", result)
            for result in results.split(";")
        )
    )


def _date_in_range(match: re.Match, label: str, earliest: date | None, *, english: bool) -> date:
    month_text = match[label + "_month"]
    month = _MONTHS[month_text.lower()] if english else int(month_text)
    day = int(match[label + "_day"])
    year_text = match[label + "_year"]
    if year_text:
        year = int(year_text)
    elif earliest is not None:
        year = earliest.year + ((month, day) < (earliest.month, earliest.day))
    else:
        raise ValueError
    value = date(year, month, day)
    weekday = match[label + "_weekday"] if english else None
    if weekday and value.weekday() != _WEEKDAYS[weekday.lower()]:
        raise ValueError
    return value


def _email_date_ranges(text: str, received: date | None) -> set[tuple[date, date]] | None:
    ranges = set()
    try:
        for start, end in _ISO_RANGE.findall(text):
            ranges.add((date.fromisoformat(start), date.fromisoformat(end)))
        for pattern, english in ((_ENGLISH_RANGE, True), (_KOREAN_RANGE, False)):
            for match in pattern.finditer(text):
                first = _date_in_range(match, "out", received, english=english)
                last = _date_in_range(match, "back", first, english=english)
                ranges.add((first, last))
    except ValueError:
        return None
    return ranges


def match_price_drop(raw_email: bytes, tracked: list[Candidate]) -> Candidate | None:
    """Match one authenticated, unambiguous round-trip price drop to an active track."""
    try:
        message = BytesParser(policy=policy.default).parsebytes(raw_email)
        if not _sender_authenticated(message):
            return None
        subject = " ".join(str(message.get("Subject", "")).split())
        text = subject + "\n" + _body_text(message)
        if _UP.search(text):
            return None
        comparison = _NOW_WAS.search(subject)
        if comparison:
            if Decimal(comparison["now"].replace(",", "")) >= Decimal(
                comparison["was"].replace(",", "")
            ):
                return None
        elif not _DOWN.search(subject):
            return None
        header_date = message.get("Date")
        received = parsedate_to_datetime(str(header_date)).date() if header_date else None
    except (KeyError, LookupError, TypeError, ValueError):
        return None

    ranges = _email_date_ranges(text, received)
    if not ranges or len(ranges) != 1:
        return None
    dates = next(iter(ranges))
    pairs = {
        (
            (match["origin"] or match["origin_ko"]).upper(),
            (match["destination"] or match["destination_ko"]).upper(),
        )
        for match in _ROUTE.finditer(text)
    }
    matching = {
        candidate
        for candidate in tracked
        if (candidate.outbound, candidate.return_date) == dates
        and (candidate.origin, candidate.destination) in pairs
    }
    if len(matching) != 1:
        return None
    candidate = next(iter(matching))
    route = {(candidate.origin, candidate.destination), (candidate.destination, candidate.origin)}
    return candidate if pairs <= route else None


def _save_token(path: Path, contents: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        dir=path.parent,
        prefix=".gmail-token-",
        suffix=".tmp",
        delete=False,
        mode="w",
        encoding="utf-8",
    ) as temporary:
        temp_path = Path(temporary.name)
        try:
            temporary.write(contents)
        except OSError:
            temporary.close()
            temp_path.unlink(missing_ok=True)
            raise
    try:
        temp_path.replace(path)
    finally:
        temp_path.unlink(missing_ok=True)


def authorize_gmail(
    credentials_path: Path | str = GMAIL_CREDENTIALS,
    token_path: Path | str = GMAIL_TOKEN,
) -> None:
    """Request Gmail read-only consent interactively and save the local token."""
    try:
        from google.auth.exceptions import GoogleAuthError
        from google_auth_oauthlib.flow import InstalledAppFlow
        from oauthlib.oauth2 import OAuth2Error
        from requests.exceptions import RequestException
    except ImportError:
        raise IntegrationError("Gmail 선택 의존성을 먼저 설치해 주세요.") from None

    try:
        flow = InstalledAppFlow.from_client_secrets_file(
            str(credentials_path), [_GMAIL_SCOPE], autogenerate_code_verifier=True
        )
        if flow.client_type != "installed":
            raise ValueError
        credentials = flow.run_local_server(
            host="127.0.0.1",
            port=0,
            authorization_prompt_message=None,
            success_message="Gmail read-only authorization received. You may close this tab.",
            timeout_seconds=180,
            prompt="consent",
        )
        if set(credentials.granted_scopes or credentials.scopes or ()) != {_GMAIL_SCOPE}:
            raise ValueError
        _save_token(Path(token_path), credentials.to_json())
    except (
        AttributeError,
        BrowserError,
        GoogleAuthError,
        KeyError,
        OAuth2Error,
        OSError,
        RequestException,
        TypeError,
        ValueError,
    ):
        raise IntegrationError(
            "Gmail 읽기 전용 인증에 실패했습니다. 데스크톱 OAuth 파일과 브라우저 승인 상태를 확인하세요."
        ) from None


def _gmail_get(session, url: str, params: dict) -> dict:
    response = session.get(url, params=params, timeout=15, allow_redirects=False)
    if response.status_code != 200:
        raise IntegrationError(f"Gmail 읽기 요청에 실패했습니다 (HTTP {response.status_code}).")
    result = response.json()
    if not isinstance(result, dict):
        raise TypeError
    return result


def sync_gmail(
    state: State,
    token_path: Path | str = GMAIL_TOKEN,
    eligible: Callable[[Candidate], bool] | None = None,
) -> tuple[int, int]:
    """Read recent Google Flights mail and queue exact matches without retaining messages."""
    tracked = [
        track.candidate
        for track in state.tracks(active_only=True)
        if eligible is None or eligible(track.candidate)
    ]
    if not tracked:
        return 0, 0
    try:
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2.credentials import Credentials
        from requests.exceptions import RequestException
    except ImportError:
        raise IntegrationError("Gmail 선택 의존성을 먼저 설치해 주세요.") from None

    path = Path(token_path)
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        if stored.get("scopes") != [_GMAIL_SCOPE]:
            raise ValueError
        credentials = Credentials.from_authorized_user_info(stored, [_GMAIL_SCOPE])
    except (AttributeError, OSError, ValueError):
        raise IntegrationError(
            "유효한 Gmail 읽기 전용 토큰을 찾지 못했습니다. Gmail 인증을 먼저 진행하세요."
        ) from None

    examined = added = 0
    params = {"q": f"from:{_FLIGHTS_SENDER} newer_than:30d", "maxResults": 100}
    try:
        with AuthorizedSession(credentials, max_refresh_attempts=1, refresh_timeout=15) as session:
            while True:
                page = _gmail_get(session, _GMAIL_MESSAGES, params)
                for item in page.get("messages", []):
                    message_id = item["id"]
                    if state.has_gmail_message(message_id):
                        continue
                    message = _gmail_get(
                        session,
                        f"{_GMAIL_MESSAGES}/{quote(message_id, safe='')}",
                        {"format": "raw"},
                    )
                    raw = message["raw"]
                    decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
                    candidate = match_price_drop(decoded, tracked)
                    added += int(state.record_gmail_message(message_id, candidate))
                    examined += 1
                page_token = page.get("nextPageToken")
                if not page_token:
                    break
                params["pageToken"] = page_token
    except (GoogleAuthError, KeyError, OSError, RequestException, TypeError, ValueError):
        raise IntegrationError(
            "Gmail 동기화에 실패했습니다. 읽기 권한과 네트워크 상태를 확인하세요."
        ) from None
    finally:
        if credentials.token != stored.get("token"):
            try:
                _save_token(path, credentials.to_json())
            except OSError:
                raise IntegrationError("갱신된 Gmail 읽기 토큰을 저장하지 못했습니다.") from None
    return examined, added


def send_telegram(text: str, token: str, chat_id: str) -> bool:
    """Return success only when Telegram confirms message delivery to the chat."""
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", token) or not chat_id or not 1 <= len(text) <= 4096:
        return False
    payload = json.dumps(
        {"chat_id": chat_id, "text": text, "link_preview_options": {"is_disabled": True}},
        ensure_ascii=False,
    ).encode("utf-8")
    try:
        with closing(HTTPSConnection("api.telegram.org", timeout=15)) as connection:
            connection.request(
                "POST",
                f"/bot{token}/sendMessage",
                body=payload,
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            with closing(connection.getresponse()) as response:
                if response.status != 200:
                    return False
                result = json.load(response)
    except (HTTPException, OSError, ValueError):
        return False
    return isinstance(result, dict) and result.get("ok") is True
