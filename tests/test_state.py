import io
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from trip_deal_watcher.integrations import match_price_drop, send_telegram
from trip_deal_watcher.state import Candidate, RunInProgress, State

NOW = datetime(2026, 11, 21, tzinfo=UTC)
CANDIDATE = Candidate("ICN", "DAD", date(2026, 12, 4), date(2026, 12, 8))


def price_email(
    subject: str = "Your tracked flight to Da Nang is now $248 (was $277)",
    text: str = "Fri, Dec 4–Tue, Dec 8\nRound trip · 3 adults\nICN–DAD",
    authenticated: bool = True,
) -> bytes:
    message = EmailMessage()
    message["From"] = "Google Flights <noreply-travel@google.com>"
    message["Subject"] = subject
    message["Date"] = "Sat, 21 Nov 2026 01:00:00 +0900"
    if authenticated:
        message["Authentication-Results"] = "mx.google.com; dkim=pass header.i=@google.com;"
    message.set_content(text)
    return message.as_bytes()


class StateTests(unittest.TestCase):
    def test_tracks_and_queue_are_independent_and_old_check_preserves_new_event(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "state.sqlite3"
            with State(path) as state:
                self.assertTrue(state.add_track(CANDIDATE))
                self.assertEqual(state.tracks(active_only=True), [])
                self.assertEqual(state.pending_candidates(), [])
                self.assertTrue(state.set_track_active(CANDIDATE, True))
                self.assertFalse(state.add_track(CANDIDATE))
                self.assertTrue(state.tracks()[0].active)
                self.assertTrue(state.add_candidate(CANDIDATE))
                self.assertFalse(state.add_candidate(CANDIDATE))
                old = state.pending_candidates()[0]
                self.assertTrue(state.record_gmail_message("example-mail", CANDIDATE))
                self.assertFalse(state.record_gmail_message("example-mail", CANDIDATE))
                state.record_result(CANDIDATE, {"total": 3_000_000}, NOW, old.version)
            with State(path) as state:
                current = state.pending_candidates()[0]
                self.assertEqual(current.version, old.version + 1)
                self.assertEqual(state.last_result(CANDIDATE), (NOW, {"total": 3_000_000}))
                state.record_result(CANDIDATE, {"total": 2_950_000}, NOW, current.version)
                self.assertEqual(state.pending_candidates(), [])
                self.assertTrue(state.add_candidate(CANDIDATE))

    def test_notification_history_is_per_channel_and_file_lock_serializes_checks(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "state.sqlite3"
            with State(path) as state, State(path) as other:
                with state.run_lock(), self.assertRaises(RunInProgress), other.run_lock():
                    self.fail("second check acquired the same lock")
                with other.run_lock():
                    state.record_notification(CANDIDATE, "console", 3_000_000, NOW)
                self.assertEqual(other.last_notification(CANDIDATE, "console"), 3_000_000)
                self.assertIsNone(other.last_notification(CANDIDATE, "telegram"))
                self.assertTrue(other.has_notifications("console"))
                self.assertFalse(other.has_notifications("telegram"))

    def test_telegram_outbox_persists_and_distinguishes_delivery_from_expiry(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "state.sqlite3"
            departure = NOW + timedelta(days=5)
            with State(path) as state:
                state.queue_telegram(CANDIDATE, 3_000_000, "old fare", departure)
                state.queue_telegram(CANDIDATE, 2_950_000, "new fare", departure)
            with State(path) as state:
                state.finish_telegram(CANDIDATE, 3_000_000, NOW)
                self.assertIsNone(state.last_notification(CANDIDATE, "telegram"))
                queued = state.pending_telegram()[0]
                self.assertEqual((queued.candidate, queued.total), (CANDIDATE, 2_950_000))
                self.assertEqual((queued.text, queued.departure), ("new fare", departure))
                state.finish_telegram(CANDIDATE, queued.total, NOW)
                self.assertEqual(state.last_notification(CANDIDATE, "telegram"), queued.total)
                self.assertEqual(state.pending_telegram(), [])
                state.queue_telegram(CANDIDATE, 2_900_000, "expired fare", departure)
                state.finish_telegram(CANDIDATE, 2_900_000, None)
                self.assertEqual(state.last_notification(CANDIDATE, "telegram"), queued.total)
                self.assertEqual(state.pending_telegram(), [])

    def test_call_reservation_is_atomic_and_cache_expires(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "state.sqlite3"
            with State(path) as state:
                state.put_cache("request", NOW, {"price": 100})
                self.assertEqual(
                    state.get_cache("request", NOW, timedelta(hours=1)), {"price": 100}
                )
                self.assertIsNone(
                    state.get_cache("request", NOW + timedelta(hours=1), timedelta(hours=1))
                )

            def reserve(_index: int) -> bool:
                with State(path) as db:
                    return db.reserve_call("2026-11", 3)

            with ThreadPoolExecutor(max_workers=5) as executor:
                self.assertEqual(sum(executor.map(reserve, range(10))), 3)
            with State(path) as state:
                self.assertEqual(state.api_usage("2026-11"), 3)
                self.assertFalse(state.reserve_call("2026-12", 0))
                self.assertTrue(state.reserve_call("2026-12", 1))


class IntegrationTests(unittest.TestCase):
    def test_gmail_match_exact_authenticated_fare_drop(self):
        self.assertEqual(match_price_drop(price_email(), [CANDIDATE]), CANDIDATE)
        self.assertEqual(
            match_price_drop(
                price_email("운임이 내렸습니다", "ICN발 DAD행\n2026년 12월 4일~12월 8일"),
                [CANDIDATE],
            ),
            CANDIDATE,
        )

    def test_gmail_rejects_increase_spoof_and_ambiguous_dates_or_routes(self):
        uncertain = [
            price_email("Your tracked flight is now $277 (was $248)"),
            price_email("Prices are likely to go up", "ICN–DAD\n2026-12-04–2026-12-08"),
            price_email(authenticated=False),
            price_email(text="ICN–DAD · Any dates"),
            price_email(text="ICN–DAD\nFri, Dec 4–Wed, Dec 8"),
            price_email(text="ICN–DAD\n2026-12-04–2026-12-08\n2026-12-05–2026-12-08"),
            price_email(text="ICN–DAD\nICN–BKK\n2026-12-04–2026-12-08"),
        ]
        for message in uncertain:
            with self.subTest(message=message[:50]):
                self.assertIsNone(match_price_drop(message, [CANDIDATE]))

    def test_telegram_requires_positive_confirmation(self):
        class Response(io.BytesIO):
            status = 200

        with patch("trip_deal_watcher.integrations.HTTPSConnection") as factory:
            connection = factory.return_value
            connection.getresponse.side_effect = [
                Response(b'{"ok":false}'),
                Response(b'{"ok":true}'),
            ]
            self.assertFalse(send_telegram("sample", "123:sample", "100"))
            self.assertTrue(send_telegram("sample", "123:sample", "100"))
            args, kwargs = connection.request.call_args
            self.assertEqual(args[:2], ("POST", "/bot123:sample/sendMessage"))
            self.assertEqual(json.loads(kwargs["body"])["text"], "sample")
