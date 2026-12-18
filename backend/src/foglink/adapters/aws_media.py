"""Amazon Textract (read a ticket image or PDF), Amazon Transcribe (a short voice clip, Hindi or English) and
Amazon Polly (speak the summary, neural voice Kajal). Only text comes back; the plain-code parser does the rest.

Privacy: uploaded files are read and deleted. Images and PDFs go to Textract as bytes and are never stored. A voice
clip is put in the private media bucket only for Transcribe to read; the clip, the transcript file and the job are
deleted as soon as the text is read, and a 1-day bucket lifecycle removes anything left behind. Spoken audio is
cached by a hash of the generated text (no personal data is in that text).
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib
import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from foglink.engine.contract import Lang, SourceRef

MAX_UPLOAD_BYTES = 4 * 1024 * 1024
MAX_AUDIO_BYTES = 512 * 1024  # a short spoken sentence: about 30 s of compressed speech
# Paid per use, so capped per day and month (store counters), and per client per day. Our own limits; no free-tier
# figure is assumed.
MEDIA_LIMITS = {  # service: (monthly, daily, per client daily)
    "textract": (1000, 150, 10),
    "transcribe": (400, 60, 5),
    "polly": (3000, 300, 30),
}
MAX_SPEAK_CHARS = 1500
VOICE = "Kajal"  # Polly neural voice that speaks hi-IN and en-IN
LANGUAGES = {"en": "en-IN", "hi": "hi-IN"}
DOCUMENT_TYPES = {"image/jpeg": "image", "image/png": "image", "application/pdf": "pdf"}
AUDIO_TYPES = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/m4a": "mp4",
    "audio/x-m4a": "mp4",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/mpeg": "mp3",
    "audio/flac": "flac",
}
JOB_PREFIX = "foglink-voice-"

TEXTRACT_SOURCE = SourceRef(
    "amazon-textract", "Text read by Amazon Textract", "https://aws.amazon.com/textract/", "live"
)
TRANSCRIBE_SOURCE = SourceRef(
    "amazon-transcribe", "Speech to text by Amazon Transcribe", "https://aws.amazon.com/transcribe/", "live"
)
POLLY_SOURCE = SourceRef("amazon-polly", "Voice by Amazon Polly (Kajal)", "https://aws.amazon.com/polly/", "live")


class MediaError(Exception):
    """A media request that cannot be served (bad type, too large, service refused). Safe to show."""


def _client(name: str, region: str | None) -> Any:
    try:
        boto3 = importlib.import_module("boto3")
    except ModuleNotFoundError as e:
        # boto3 ships with the AWS Lambda Python runtime; a local run needs `uv run --with boto3` and AWS credentials.
        raise MediaError(
            f"{name} needs the AWS SDK for Python (boto3), which is not installed in this local environment; "
            "on AWS Lambda it is part of the Python runtime"
        ) from e
    return boto3.client(name, region_name=region) if region else boto3.client(name)


@dataclass
class Media:
    bucket: str | None  # private bucket for voice clips and spoken audio; None locally
    region: str | None = None
    local_dir: Path | None = None  # local cache for spoken audio when there is no bucket
    textract: Any = None
    transcribe: Any = None
    polly: Any = None
    s3: Any = None

    def _c(self, name: str) -> Any:
        existing = getattr(self, name)
        if existing is None:
            existing = _client(name, self.region)
            setattr(self, name, existing)
        return existing

    # ---------- Textract ----------

    def read_document(self, body: bytes, content_type: str) -> tuple[str, Literal["image", "pdf"]]:
        kind = DOCUMENT_TYPES.get(content_type.split(";")[0].strip().lower())
        if kind is None:
            raise MediaError("upload a JPEG, PNG or PDF")
        if not body or len(body) > MAX_UPLOAD_BYTES:
            raise MediaError("file must be 1 byte to 4 MB")
        textract = self._c("textract")  # outside the try: a missing SDK says so plainly
        try:
            response = textract.detect_document_text(Document={"Bytes": body})
        except Exception as e:  # botocore errors carry no personal data; report the code only
            raise MediaError(f"Textract could not read the file ({_code(e)})") from e
        lines = [b.get("Text", "") for b in response.get("Blocks", []) if b.get("BlockType") == "LINE"]
        return "\n".join(lines), kind  # type: ignore[return-value]

    # ---------- Transcribe ----------

    def start_voice(self, body: bytes, content_type: str) -> str:
        if not self.bucket:
            raise MediaError("voice input is not configured here")
        fmt = AUDIO_TYPES.get(content_type.split(";")[0].strip().lower())
        if fmt is None:
            raise MediaError("send webm, ogg, mp4, wav, mp3 or flac audio")
        if not body or len(body) > MAX_AUDIO_BYTES:
            raise MediaError("audio must be a short clip: at most 512 KB (about 30 seconds)")
        s3, transcribe = self._c("s3"), self._c("transcribe")
        job = JOB_PREFIX + secrets.token_hex(12)
        key = f"voice/in/{job}.{fmt}"
        try:
            s3.put_object(Bucket=self.bucket, Key=key, Body=body, ContentType=content_type)
            transcribe.start_transcription_job(
                TranscriptionJobName=job,
                Media={"MediaFileUri": f"s3://{self.bucket}/{key}"},
                MediaFormat=fmt,
                IdentifyLanguage=True,
                LanguageOptions=list(LANGUAGES.values()),
                OutputBucketName=self.bucket,
                OutputKey=f"voice/out/{job}.json",
            )
        except Exception as e:
            self._delete(key)
            raise MediaError(f"Transcribe could not start ({_code(e)})") from e
        return job

    def voice_result(self, job: str) -> tuple[Literal["pending", "done", "failed"], str | None, str | None]:
        """(status, text, language code). Deletes the clip, transcript and job once finished."""
        if not job.startswith(JOB_PREFIX) or not job[len(JOB_PREFIX) :].isalnum() or len(job) > 64:
            raise MediaError("unknown voice job")
        try:
            info = self._c("transcribe").get_transcription_job(TranscriptionJobName=job)["TranscriptionJob"]
        except Exception as e:
            raise MediaError(f"unknown voice job ({_code(e)})") from e
        status = info.get("TranscriptionJobStatus")
        if status in ("QUEUED", "IN_PROGRESS"):
            return "pending", None, None
        text: str | None = None
        lang = info.get("LanguageCode")
        try:
            if status == "COMPLETED" and self.bucket:
                obj = self._c("s3").get_object(Bucket=self.bucket, Key=f"voice/out/{job}.json")
                data = json.loads(obj["Body"].read())
                text = " ".join(t.get("transcript", "") for t in data.get("results", {}).get("transcripts", []))
        except Exception:  # a missing or unreadable transcript is a failed job, not a server error
            text = None
        finally:
            self._cleanup(job, info)
        return ("done" if text is not None else "failed"), text, lang

    def _cleanup(self, job: str, info: dict[str, Any]) -> None:
        uri = (info.get("Media") or {}).get("MediaFileUri", "")
        if self.bucket and uri.startswith(f"s3://{self.bucket}/"):
            self._delete(uri[len(f"s3://{self.bucket}/") :])
        self._delete(f"voice/out/{job}.json")
        # The 1-day lifecycle and job expiry clean up whatever is left.
        with contextlib.suppress(Exception):
            self._c("transcribe").delete_transcription_job(TranscriptionJobName=job)

    def _delete(self, key: str) -> None:
        if not self.bucket:
            return
        with contextlib.suppress(Exception):
            self._c("s3").delete_object(Bucket=self.bucket, Key=key)

    # ---------- Polly ----------

    def speak(self, text: str, lang: Lang, on_miss: Callable[[], None] | None = None) -> bytes:
        """MP3 of `text` (our generated summary) in Kajal's voice, cached by text hash."""
        text = text[:MAX_SPEAK_CHARS]
        key = f"speak/{hashlib.sha256(f'{lang}:{text}'.encode()).hexdigest()[:32]}.mp3"
        cached = self._read_cache(key)
        if cached is not None:
            return cached
        polly = self._c("polly")
        if on_miss is not None:
            on_miss()  # counted only when Polly is really called (a cached answer is free)
        try:
            response = polly.synthesize_speech(
                Engine="neural", VoiceId=VOICE, LanguageCode=LANGUAGES[lang], OutputFormat="mp3", Text=text
            )
            audio: bytes = response["AudioStream"].read()
        except Exception as e:
            raise MediaError(f"Polly could not speak ({_code(e)})") from e
        self._write_cache(key, audio)
        return audio

    def _read_cache(self, key: str) -> bytes | None:
        if self.bucket:
            try:
                body: bytes = self._c("s3").get_object(Bucket=self.bucket, Key=key)["Body"].read()
                return body
            except Exception:
                return None
        if self.local_dir is not None and (self.local_dir / key).exists():
            return (self.local_dir / key).read_bytes()
        return None

    def _write_cache(self, key: str, audio: bytes) -> None:
        if self.bucket:
            with contextlib.suppress(Exception):
                self._c("s3").put_object(Bucket=self.bucket, Key=key, Body=audio, ContentType="audio/mpeg")
        elif self.local_dir is not None:
            path = self.local_dir / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(audio)


def _code(error: Exception) -> str:
    response = getattr(error, "response", None)
    if isinstance(response, dict):
        return str(response.get("Error", {}).get("Code", type(error).__name__))
    return type(error).__name__
