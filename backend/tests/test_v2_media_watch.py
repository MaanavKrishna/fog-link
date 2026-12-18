"""v2 ways in (Textract, Transcribe, Polly with fake AWS clients), web push, night watch and track record."""

from __future__ import annotations

import base64
import io
import json
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from fastapi.testclient import TestClient

from foglink.adapters.aws_media import Media, MediaError
from foglink.api.app import create_app
from foglink.api.v2 import deps_for
from foglink.engine.contract import to_json
from foglink.engine.timeutil import IST
from foglink.service import Services
from foglink.store.local import SqliteStore
from foglink.v2 import track, webpush
from foglink.v2.assess import assess
from foglink.v2.model import Journey, TimeRange, TrainLegInput
from foglink.v2.nightwatch import RECHECK_SECONDS, NightWatch, WatchError, WatchNotFound

NOW = datetime(2026, 12, 19, 0, 15, tzinfo=IST)
LEG = TrainLegInput("l1", "12230", "MB", "LKO", "2026-12-19")
PUSH: dict[str, Any] = {
    "endpoint": "https://fcm.googleapis.com/fcm/send/abc123",
    "keys": {
        "p256dh": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
        "auth": "BTBZMqHH6r4Tts7J_aSIgg",
    },
}


# ---------- fake AWS clients ----------


class FakeTextract:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def detect_document_text(self, Document: dict[str, bytes]) -> dict[str, Any]:
        self.calls.append(len(Document["Bytes"]))
        lines = [
            "IRCTC E-Ticket",
            "PNR No: 2345678901",
            "Passenger Name: RAVI KUMAR",
            "Train No: 12230",
            "From: MB To: LKO",
            "Date of Journey: 19-12-2026",
            "Departure 01:15",
        ]
        return {"Blocks": [{"BlockType": "LINE", "Text": x} for x in lines] + [{"BlockType": "PAGE"}]}


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_object(self, Bucket: str, Key: str, Body: bytes, **_: Any) -> None:
        self.objects[Key] = Body

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objects:
            raise KeyError(Key)
        return {"Body": io.BytesIO(self.objects[Key])}

    def delete_object(self, Bucket: str, Key: str) -> None:
        self.objects.pop(Key, None)


class FakeTranscribe:
    def __init__(self, s3: FakeS3) -> None:
        self.s3, self.jobs, self.deleted = s3, {}, []  # type: ignore[var-annotated]

    def start_transcription_job(self, **kw: Any) -> None:
        assert kw["IdentifyLanguage"] is True and set(kw["LanguageOptions"]) == {"hi-IN", "en-IN"}
        self.jobs[kw["TranscriptionJobName"]] = {"in": kw["Media"]["MediaFileUri"], "out": kw["OutputKey"], "n": 0}

    def get_transcription_job(self, TranscriptionJobName: str) -> dict[str, Any]:
        job = self.jobs[TranscriptionJobName]
        job["n"] += 1
        if job["n"] == 1:
            return {"TranscriptionJob": {"TranscriptionJobStatus": "IN_PROGRESS"}}
        text = "kal raat Lucknow Mail 12230 se Moradabad se Lucknow jaana hai, mera PNR 2345678901 hai"
        self.s3.objects[job["out"]] = json.dumps({"results": {"transcripts": [{"transcript": text}]}}).encode()
        return {
            "TranscriptionJob": {
                "TranscriptionJobStatus": "COMPLETED",
                "LanguageCode": "hi-IN",
                "Media": {"MediaFileUri": job["in"]},
            }
        }

    def delete_transcription_job(self, TranscriptionJobName: str) -> None:
        self.deleted.append(TranscriptionJobName)


class FakePolly:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def synthesize_speech(self, **kw: Any) -> dict[str, Any]:
        self.calls.append(kw)
        return {"AudioStream": io.BytesIO(b"ID3-mp3-" + kw["LanguageCode"].encode())}


def fake_media() -> Media:
    s3 = FakeS3()
    return Media(bucket="media", textract=FakeTextract(), transcribe=FakeTranscribe(s3), polly=FakePolly(), s3=s3)


# ---------- media adapter ----------


def test_textract_reads_lines_and_refuses_bad_input() -> None:
    m = fake_media()
    text, kind = m.read_document(b"%PDF-1.4 ...", "application/pdf")
    assert kind == "pdf" and "Train No: 12230" in text
    with pytest.raises(MediaError):
        m.read_document(b"x", "text/html")
    with pytest.raises(MediaError):
        m.read_document(b"x" * (4 * 1024 * 1024 + 1), "image/png")


def test_voice_job_round_trip_deletes_everything() -> None:
    m = fake_media()
    job = m.start_voice(b"webm-bytes", "audio/webm;codecs=opus")
    assert any(k.startswith("voice/in/") for k in m.s3.objects)
    assert m.voice_result(job)[0] == "pending"
    status, text, lang = m.voice_result(job)
    assert status == "done" and lang == "hi-IN" and text and "12230" in text
    assert m.s3.objects == {} and m.transcribe.deleted == [job]  # clip, transcript and job are gone
    with pytest.raises(MediaError):
        m.voice_result("../../etc")


def test_polly_kajal_cached_by_text() -> None:
    m = fake_media()
    a = m.speak("Leave home by 01:12.", "en")
    b = m.speak("Leave home by 01:12.", "en")
    assert a == b and len(m.polly.calls) == 1
    call = m.polly.calls[0]
    assert call["VoiceId"] == "Kajal" and call["Engine"] == "neural" and call["LanguageCode"] == "en-IN"
    m.speak("घर से 01:12 तक निकलें।", "hi")
    assert m.polly.calls[1]["LanguageCode"] == "hi-IN"


# ---------- web push ----------


def test_push_encryption_matches_rfc8291_vector() -> None:
    server = ec.derive_private_key(
        int.from_bytes(webpush.b64u_decode("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1()
    )
    body = webpush.encrypt(
        b"When I grow up, I want to be a watermelon",
        PUSH["keys"]["p256dh"],
        PUSH["keys"]["auth"],
        salt=webpush.b64u_decode("DGv6ra1nlYgDCS1FRnbzlw"),
        server_key=server,
    )
    assert webpush.b64u(body) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
        "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN"
    )


def test_vapid_header_is_a_valid_es256_jwt() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    raw = key.private_numbers().private_value.to_bytes(32, "big")
    vapid = webpush.Vapid.from_raw(webpush.b64u(raw), "mailto:alerts@example.invalid")
    header = vapid.header("https://fcm.googleapis.com/fcm/send/x", now=1_000_000)
    token = header.split("t=")[1].split(",")[0]
    head, claims, sig = token.split(".")
    assert json.loads(webpush.b64u_decode(claims)) == {
        "aud": "https://fcm.googleapis.com",
        "exp": 1_000_000 + 12 * 3600,
        "sub": "mailto:alerts@example.invalid",
    }
    raw_sig = webpush.b64u_decode(sig)
    der = encode_dss_signature(int.from_bytes(raw_sig[:32], "big"), int.from_bytes(raw_sig[32:], "big"))
    key.public_key().verify(der, f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    assert header.endswith(f"k={webpush.b64u(pub)}")


def test_push_endpoints_are_allow_listed() -> None:
    assert webpush.allowed_endpoint("https://fcm.googleapis.com/fcm/send/x")
    assert webpush.allowed_endpoint("https://web.push.apple.com/abc")
    assert not webpush.allowed_endpoint("http://fcm.googleapis.com/x")
    assert not webpush.allowed_endpoint("https://169.254.169.254/latest")
    assert not webpush.allowed_endpoint("https://evil.example/fcm.googleapis.com")


# ---------- night watch ----------


@pytest.fixture
def services(make_services: Callable[..., Services]) -> Services:
    return make_services(now=NOW, train_key="test-key")


def _watch(services: Services, clock: list[datetime], pushed: list[dict[str, str]]) -> NightWatch:
    started: list[str] = []

    def push(sub: dict[str, str], message: dict[str, str]) -> int:
        pushed.append(message)
        return 201

    return NightWatch(
        store=services.store,
        assess=lambda j, wid: assess(j, deps_for(services, f"nightwatch:{wid}")),
        clock=lambda: clock[0],
        starter=lambda wid: started.append(wid) or f"arn:exec:{wid}",  # type: ignore[func-returns-value]
        push=push,
    )


def test_night_watch_lifecycle(services: Services) -> None:
    clock, pushed = [NOW], []  # type: ignore[var-annotated]
    nw = _watch(services, clock, pushed)
    created = nw.create(Journey([LEG], 30, "en"), PUSH, None, 20, "abcd2345", "client-1")
    assert created.status == "active" and created.shareCode == "abcd2345"
    view = nw.view(created.id, created.token)
    assert view.channels.push and not view.channels.email and view.lastLeaveHome is not None
    raw = json.dumps(services.store.get("nightwatch", created.id))
    assert created.token not in raw  # only its hash is stored
    with pytest.raises(WatchNotFound):
        nw.view(created.id, "wrong")

    # Inside the window: re-check every 30 minutes; nothing changed, so no alert.
    step = nw.check(created.id)
    assert step == {"watchId": created.id, "done": False, "waitSeconds": RECHECK_SECONDS}
    assert pushed == []

    # Leave time moves by more than the threshold: one push with the new time.
    record = services.store.get("nightwatch", created.id)
    assert record is not None
    record["lastLeave"] = to_json(
        TimeRange("2026-12-19T00:00:00+05:30", "2026-12-19T00:30:00+05:30", "2026-12-19T00:30:00+05:30", "estimate")
    )
    services.store.put("nightwatch", created.id, record, 3600)
    nw.check(created.id)
    assert len(pushed) == 1 and "01:12" in pushed[0]["body"] and pushed[0]["share"] == "abcd2345"
    assert nw.view(created.id, created.token).alerts[0].reasonCode == "running-late"

    # After the journey ends the run finishes and the push subscription is dropped.
    clock[0] = NOW + timedelta(days=1)
    assert nw.check(created.id)["done"] is True
    ended = services.store.get("nightwatch", created.id)
    assert ended is not None and ended["push"] is None

    # Stop: next check ends the run.
    other = nw.create(Journey([LEG], 30, "en"), PUSH, None, 20, "zzzz2345", "client-1")
    clock[0] = NOW
    nw.stop(other.id, other.token)
    assert nw.check(other.id)["done"] is True


def test_night_watch_refusals(services: Services) -> None:
    nw = _watch(services, [NOW], [])
    j = Journey([LEG], 30, "en")
    with pytest.raises(WatchError):
        nw.create(j, None, None, 20, "c", None)
    with pytest.raises(WatchError):
        nw.create(j, {**PUSH, "endpoint": "https://attacker.example/x"}, None, 20, "c", None)
    with pytest.raises(WatchError):
        nw.create(j, None, "someone@example.com", 20, "c", None)  # no mailer configured: refuse, never store
    with pytest.raises(WatchError):
        nw.create(j, PUSH, None, 5, "c", None)
    for _ in range(5):
        nw.create(j, PUSH, None, 20, "c", "busy")
    with pytest.raises(WatchError):
        nw.create(j, PUSH, None, 20, "c", "busy")


def test_waits_until_the_window_opens(services: Services) -> None:
    nw = _watch(services, [NOW], [])
    far = TrainLegInput("l1", "12230", "MB", "LKO", "2026-12-25", scheduledDep="2026-12-25T01:15:00+05:30")
    created = nw.create(Journey([far], 30, "en"), PUSH, None, 20, "c", None)
    step = nw.check(created.id)
    assert step["done"] is False and step["waitSeconds"] > RECHECK_SECONDS


# ---------- track record ----------


def test_track_record_logs_and_settles(tmp_path: Any) -> None:
    store = SqliteStore(tmp_path / "t.db")
    said = TimeRange("2026-12-19T07:27:00+05:30", "2026-12-19T07:31:00+05:30", "2026-12-19T07:55:00+05:30", "estimate")
    track.log_estimate(store, "12230", "LKO", "2026-12-19T06:40:00+05:30", said, NOW)
    track.log_estimate(store, "12230", "LKO", "2026-12-19T06:40:00+05:30", said, NOW + timedelta(minutes=5))  # too soon
    track.log_estimate(store, "12302", "CNB", "2026-12-19T05:00:00+05:30", said, NOW)
    pending = track.summary(store, NOW)
    assert pending.total == 2 and pending.settled == 0
    track.settle(store, "12230", "LKO", "2026-12-19T06:40:00+05:30", datetime(2026, 12, 19, 8, 10, tzinfo=IST))
    track.settle(store, "12302", "CNB", "2026-12-19T05:00:00+05:30", datetime(2026, 12, 19, 7, 40, tzinfo=IST))
    done = track.summary(store, NOW)
    assert done.settled == 2 and done.misses == 1 and done.within == 1
    assert done.recentMisses[0].outcome == "late" and done.recentMisses[0].errorMinutes == 39


def test_assessment_logs_an_estimate(services: Services) -> None:
    assess(Journey([LEG], 30, "en"), deps_for(services, None))
    record = track.summary(services.store, NOW)
    assert record.total == 1 and record.recent[0].subject == "12230 at LKO"


# ---------- API ----------


def _client(services: Services, media: Media) -> TestClient:
    options = {
        "media_factory": lambda: media,
        "nightwatch_factory": lambda: _watch(services, [NOW], []),
        "vapid_key": lambda: "PUBKEY",
    }
    return TestClient(create_app(lambda: services, v2_options=options))


def test_api_parse_text_upload_voice_speak(services: Services) -> None:
    media = fake_media()
    client = _client(services, media)
    r = client.post("/api/v2/parse", json={"text": "Train 12230 MB to LKO on 19 Dec, PNR 2345678901", "lang": "en"})
    assert r.status_code == 200, r.text
    assert "2345678901" not in r.text and r.json()["input"] == "text"

    up = client.post("/api/v2/parse/upload", content=b"%PDF-1.4", headers={"content-type": "application/pdf"})
    assert up.status_code == 200, up.text
    body = up.json()
    assert body["input"] == "pdf" and body["sources"][0]["id"] == "amazon-textract"
    assert "recognisedText" not in body  # the read text never comes back, upload or voice
    assert "2345678901" not in up.text and "RAVI" not in up.text
    assert client.post("/api/v2/parse/upload", content=b"x", headers={"content-type": "text/html"}).status_code == 400

    job = client.post("/api/v2/parse/voice", content=b"webm", headers={"content-type": "audio/webm"})
    assert job.status_code == 202
    job_id = job.json()["jobId"]
    assert client.get(f"/api/v2/parse/voice/{job_id}").json()["status"] == "pending"
    done = client.get(f"/api/v2/parse/voice/{job_id}").json()
    assert done["status"] == "done" and done["result"]["input"] == "voice"
    assert "recognisedText" not in done["result"]
    assert "2345678901" not in json.dumps(done)

    a = client.post("/api/v2/assess", json={"journey": to_json(Journey([LEG], 30, "en"))}).json()
    audio = client.get(f"/api/v2/speak/{a['spoken']['audioKey']}?lang=hi")
    assert audio.status_code == 200 and audio.headers["content-type"] == "audio/mpeg"
    assert client.get("/api/v2/speak/unknownkey").status_code == 404


def test_api_watch_and_track_record(services: Services) -> None:
    client = _client(services, fake_media())
    assert client.get("/api/v2/push/key").json() == {"vapidPublicKey": "PUBKEY"}
    j = to_json(Journey([LEG], 30, "en"))
    r = client.post("/api/v2/watch", json={"journey": j, "push": PUSH})
    assert r.status_code == 201, r.text
    created = r.json()
    view = client.get(f"/api/v2/watch/{created['id']}", headers={"x-watch-token": created["token"]})
    assert view.status_code == 200 and view.json()["status"] == "active"
    assert client.get(f"/api/v2/watch/{created['id']}", headers={"x-watch-token": "no"}).status_code == 404
    assert client.post("/api/v2/watch", json={"journey": j}).status_code == 400
    assert client.post("/api/v2/watch", json={"journey": j, "push": PUSH, "extra": 1}).status_code == 400
    assert (
        client.delete(f"/api/v2/watch/{created['id']}", headers={"x-watch-token": created["token"]}).status_code == 204
    )
    share = client.get(f"/api/v2/share/{created['shareCode']}")
    assert share.status_code == 200
    assert client.get("/api/v2/track-record").json()["total"] >= 1


def test_b64_round_trip_without_padding() -> None:
    for raw in (b"", b"\x00", b"\x00\xff", bytes(range(31)), bytes(range(32))):
        encoded = webpush.b64u(raw)
        assert "=" not in encoded and "+" not in encoded and "/" not in encoded
        assert webpush.b64u_decode(encoded) == raw
    assert webpush.b64u(b"\xfb\xff") == base64.urlsafe_b64encode(b"\xfb\xff").decode().rstrip("=")


# ---------- review fixes: night watch ----------


def _shifted(base: Any, minutes: int, live: bool = True) -> Any:
    """`base` assessment with the leave window moved by `minutes`; with live=False, as if the live read was lost."""
    from dataclasses import replace as dc_replace

    from foglink.engine.timeutil import parse_iso, to_ist_iso

    d = timedelta(minutes=minutes)
    r = base.leaveHome.range
    moved = TimeRange(
        to_ist_iso(parse_iso(r.earliest) + d),
        to_ist_iso(parse_iso(r.likely) + d),
        to_ist_iso(parse_iso(r.latest) + d),
        r.label,
    )
    legs = base.legs
    if not live:
        legs = [dc_replace(x, inputs=[i for i in x.inputs if i.kind != "live-delay"]) for x in base.legs]
    return dc_replace(base, leaveHome=dc_replace(base.leaveHome, range=moved), legs=legs)


def _scripted_watch(services: Services, script: list[Any], pushed: list[dict[str, str]]) -> NightWatch:
    real = assess(Journey([LEG], 30, "en"), deps_for(services, None))
    steps = iter(script)

    def scripted(_: Journey, __: str) -> Any:
        step = next(steps)
        if isinstance(step, Exception):
            raise step
        return _shifted(real, *step) if isinstance(step, tuple) else real

    return NightWatch(
        store=services.store,
        assess=scripted,
        clock=lambda: NOW,
        push=lambda sub, msg: pushed.append(msg) or 201,  # type: ignore[func-returns-value]
    )


def test_slow_drift_still_alerts(services: Services) -> None:
    pushed: list[dict[str, str]] = []
    nw = _scripted_watch(services, ["create", (15,), (30,), (45,)], pushed)
    w = nw.create(Journey([LEG], 30, "en"), PUSH, None, 20, "c", None)
    nw.check(w.id)  # +15 min against the baseline: below 20, no alert
    assert pushed == []
    nw.check(w.id)  # +30 against the same baseline: alert
    assert len(pushed) == 1 and "30 min" in pushed[0]["body"]
    nw.check(w.id)  # +15 against the new baseline: no alert
    assert len(pushed) == 1


def test_losing_the_live_read_is_not_an_alert(services: Services) -> None:
    pushed: list[dict[str, str]] = []
    nw = _scripted_watch(services, ["create", (-60, False), (-60, False), (0,)], pushed)
    w = nw.create(Journey([LEG], 30, "en"), PUSH, None, 20, "c", None)
    nw.check(w.id)
    nw.check(w.id)
    assert pushed == []  # history-only estimates moved the window by an hour: not a change in the trip
    nw.check(w.id)  # live again, same as before
    assert pushed == []


def test_failing_checks_retry_then_end_with_status(services: Services) -> None:
    from foglink.v2.nightwatch import MAX_FAILURES, RETRY_SECONDS

    nw = _scripted_watch(services, ["create", *[RuntimeError("source down")] * MAX_FAILURES], [])
    w = nw.create(Journey([LEG], 30, "en"), PUSH, None, 20, "c", None)
    for _ in range(MAX_FAILURES - 1):
        assert nw.check(w.id) == {"watchId": w.id, "done": False, "waitSeconds": RETRY_SECONDS}
    assert nw.check(w.id)["done"] is True
    view = nw.view(w.id, w.token)
    assert view.status == "ended" and not view.channels.push


def test_watch_refuses_email_and_far_trips(services: Services) -> None:
    nw = _watch(services, [NOW], [])
    with pytest.raises(WatchError, match="push only"):
        nw.create(Journey([LEG], 30, "en"), PUSH, "someone@example.com", 20, "c", None)
    far = TrainLegInput("l1", "12230", "MB", "LKO", "2026-12-28", scheduledDep="2026-12-28T01:15:00+05:30")
    with pytest.raises(WatchError, match="7 days"):
        nw.create(Journey([far], 30, "en"), PUSH, None, 20, "c", None)


# ---------- review fixes: cost and budget ----------


def test_failures_are_cached_for_five_minutes_at_most(tmp_path: Any) -> None:
    from foglink.adapters.http import ERROR_TTL_SECONDS, SourceUnavailable, cached

    store = SqliteStore(tmp_path / "s.db")
    seen: list[int | None] = []
    real_put = store.put

    def put(namespace: str, key: str, value: Any, ttl_seconds: int | None = None) -> None:
        seen.append(ttl_seconds)
        real_put(namespace, key, value, ttl_seconds)

    store.put = put  # type: ignore[method-assign]

    def fail() -> Any:
        raise SourceUnavailable("timeout")

    with pytest.raises(SourceUnavailable):
        cached(store, "rr-schedule", "12230", 7 * 24 * 3600, fail)
    assert seen == [ERROR_TTL_SECONDS] and ERROR_TTL_SECONDS <= 300
    cached(store, "rr-schedule", "12002", 7 * 24 * 3600, lambda: {"ok": 1})
    assert seen[-1] == 7 * 24 * 3600  # a success keeps its full time


def test_watch_has_its_own_railradar_allowance(tmp_path: Any) -> None:
    import httpx

    from foglink.adapters.http import BudgetExhausted, make_client
    from foglink.adapters.railradar_v2 import PER_CLIENT_DAILY_V2, PER_WATCH_DAILY, RailRadarData

    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"success": True, "data": []}))
    rail = RailRadarData(make_client(transport), SqliteStore(tmp_path / "s.db"), "key")
    for i in range(PER_CLIENT_DAILY_V2):
        rail.search_trains(f"train {i}", "visitor")
    with pytest.raises(BudgetExhausted):
        rail.search_trains("one more", "visitor")
    for i in range(PER_WATCH_DAILY - PER_CLIENT_DAILY_V2 + 5):  # well past a visitor's share, under the daily total
        rail.search_trains(f"watch {i}", "nightwatch:abc")


def _media_client(services: Services, media: Media, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("FOGLINK_RATE_LIMITS", "0")  # isolate the daily caps from the per-minute limit
    return _client(services, media)


def test_media_daily_caps(services: Services, monkeypatch: pytest.MonkeyPatch) -> None:
    from foglink.adapters import aws_media

    monkeypatch.setitem(aws_media.MEDIA_LIMITS, "textract", (1000, 150, 3))  # below the 10-a-minute rate limit
    media = fake_media()
    client = _client(services, media)
    codes = [
        client.post("/api/v2/parse/upload", content=b"%PDF", headers={"content-type": "application/pdf"})
        for _ in range(4)
    ]
    assert [r.status_code for r in codes] == [200, 200, 200, 429]
    assert codes[-1].json()["error"] == "media-limit"
    assert len(media.textract.calls) == 3  # the refused one never reached Textract


def test_voice_clip_size_cap(services: Services, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _media_client(services, fake_media(), monkeypatch)
    big = client.post("/api/v2/parse/voice", content=b"x" * (512 * 1024 + 1), headers={"content-type": "audio/webm"})
    assert big.status_code == 400 and "30 seconds" in big.json()["detail"]


def test_polly_is_charged_only_on_a_cache_miss(services: Services, monkeypatch: pytest.MonkeyPatch) -> None:
    media = fake_media()
    client = _media_client(services, media, monkeypatch)
    a = client.post("/api/v2/assess", json={"journey": to_json(Journey([LEG], 30, "en"))}).json()
    for _ in range(3):
        assert client.get(f"/api/v2/speak/{a['spoken']['audioKey']}?lang=hi").status_code == 200
    assert len(media.polly.calls) == 1
    from datetime import UTC

    assert services.store.get("budget", f"media-polly:{datetime.now(UTC):%Y-%m}") == 1


# ---------- review fixes: reliability ----------


def test_voice_polling_is_a_read() -> None:
    from foglink.api.guard import route_group

    assert route_group("/api/v2/parse/voice") == "media"
    assert route_group("/api/v2/parse/voice/foglink-voice-abc123") == "read"
    assert route_group("/api/v2/parse/upload") == "media" and route_group("/api/v2/speak/abc") == "media"


def test_missing_transcript_is_a_failed_job_and_still_cleaned_up() -> None:
    m = fake_media()
    job = m.start_voice(b"webm", "audio/webm")
    m.voice_result(job)  # pending

    def broken(Bucket: str, Key: str) -> Any:
        raise RuntimeError("NoSuchKey")

    m.s3.get_object = broken
    status, text, _ = m.voice_result(job)
    assert status == "failed" and text is None
    assert not any(k.startswith("voice/") for k in m.s3.objects) and m.transcribe.deleted == [job]


def test_push_port_and_refusing_service(services: Services) -> None:
    assert not webpush.allowed_endpoint("https://fcm.googleapis.com:8443/x")
    assert webpush.allowed_endpoint("https://fcm.googleapis.com:443/x")
    statuses = iter([500] * 10)
    nw = NightWatch(
        store=services.store,
        assess=lambda j, wid: assess(j, deps_for(services, None)),
        clock=lambda: NOW,
        push=lambda sub, msg: next(statuses),
    )
    w = nw.create(Journey([LEG], 30, "en"), PUSH, None, 20, "c", None)
    record = services.store.get("nightwatch", w.id)
    assert record is not None
    from foglink.v2.model import WatchAlert
    from foglink.v2.nightwatch import MAX_FAILURES

    for _ in range(MAX_FAILURES):
        nw._notify(record, WatchAlert("t", "running-late", "x"), Journey([LEG], 30, "en"))
    assert record["push"] is None and record["pushFailures"] == MAX_FAILURES


def test_naive_after(services: Services) -> None:
    """Over HTTP a time without an offset is IST (the contract's default zone); a naive datetime reaching the service
    directly is refused instead of raising TypeError."""
    from foglink.api.requests import BadRequest
    from foglink.api.v2 import rail_for
    from foglink.v2 import service as v2

    r = _client(services, fake_media()).get(
        "/api/v2/alternatives?from=NDLS&to=LKO&date=2026-12-19&after=2026-12-19T00:00:00"
    )
    assert r.status_code == 200
    with pytest.raises(BadRequest, match="offset"):
        v2.alternatives(rail_for(services), "NDLS", "LKO", NOW.date(), datetime(2026, 12, 19), None, None, None)


def test_track_record_summary_is_cached(services: Services) -> None:
    client = _client(services, fake_media())
    first = client.get("/api/v2/track-record").json()
    assess(Journey([LEG], 30, "en"), deps_for(services, None))  # logs a new estimate
    assert client.get("/api/v2/track-record").json() == first  # served from the 5-minute cache
    assert services.store.get("track-summary", "en") == first


def test_out_of_time_uses_the_timetable(services: Services, transport: Any) -> None:
    deps = deps_for(services, None, seconds=0.0)  # the deadline has already passed
    a = assess(Journey([LEG], 30, "en"), deps)
    assert not [r for r in transport.requests if r.url.host == "api.railradar.in"]
    leg = a.legs[0]
    assert leg.state == "unknown" or any("timetable" in i.text for i in leg.inputs)


def test_delete_stops_the_execution(services: Services) -> None:
    stopped: list[str] = []
    nw = NightWatch(
        store=services.store,
        assess=lambda j, wid: assess(j, deps_for(services, None)),
        clock=lambda: NOW,
        starter=lambda wid: f"arn:aws:states:ap-south-1:1:execution:x:watch-{wid}",
        stopper=stopped.append,
    )
    options = {"media_factory": fake_media, "nightwatch_factory": lambda: nw, "vapid_key": lambda: None}
    client = TestClient(create_app(lambda: services, v2_options=options))
    w = client.post("/api/v2/watch", json={"journey": to_json(Journey([LEG], 30, "en")), "push": PUSH}).json()
    r = client.delete(f"/api/v2/watch/{w['id']}", headers={"x-watch-token": w["token"]})
    assert r.status_code == 204
    assert stopped == [f"arn:aws:states:ap-south-1:1:execution:x:watch-{w['id']}"]
    assert nw.check(w["id"])["done"] is True


def test_voice_notes_follow_the_asked_language(services: Services) -> None:
    class Silent(FakeTranscribe):
        def get_transcription_job(self, TranscriptionJobName: str) -> dict[str, Any]:
            job = self.jobs[TranscriptionJobName]
            self.s3.objects[job["out"]] = json.dumps(
                {"results": {"transcripts": [{"transcript": "hello there"}]}}
            ).encode()
            return {
                "TranscriptionJob": {
                    "TranscriptionJobStatus": "COMPLETED",
                    "LanguageCode": "en-IN",
                    "Media": {"MediaFileUri": job["in"]},
                }
            }

    s3 = FakeS3()
    media = Media(bucket="media", textract=FakeTextract(), transcribe=Silent(s3), polly=FakePolly(), s3=s3)
    client = _client(services, media)
    job = client.post("/api/v2/parse/voice", content=b"webm", headers={"content-type": "audio/webm"}).json()["jobId"]
    done = client.get(f"/api/v2/parse/voice/{job}?lang=hi").json()
    notes = done["result"]["notes"]
    assert notes and all(re.search(r"[\u0900-\u097F]", n) for n in notes)  # heard as English, asked in Hindi


def test_receiver_text_names_the_rule(services: Services) -> None:
    client = _client(services, fake_media())
    code = client.post("/api/v2/share", json={"journey": to_json(Journey([LEG], 30, "en"))}).json()["code"]
    v = client.get(f"/api/v2/share/{code}?travel=30").json()
    likely, earliest = v["arrival"]["likely"][11:16], v["arrival"]["earliest"][11:16]
    assert f"likely arrival at {likely}" in v["text"] and f"as early as {earliest}" in v["text"]
    assert v["leaveAt"]["likely"][11:16] in v["text"] and v["leaveAt"]["earliest"][11:16] in v["text"]
