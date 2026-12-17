"""Every sentence of a watch email, in English and Hindi, as templates.

Plain text only. Subjects carry no personal data. Numbers, times, codes and train or flight numbers stay as digits
and Latin letters in both languages, as in `foglink.engine.text`.
"""

from __future__ import annotations

from typing import Any

from foglink.engine.contract import Lang, Verdict

VERDICT_NAMES: dict[Lang, dict[Verdict, str]] = {
    "en": {"safe": "safe", "tight": "tight", "risky": "risky", "unknown": "unknown"},
    "hi": {"safe": "सुरक्षित", "tight": "समय कम", "risky": "जोखिम", "unknown": "अनजान"},
}

_T: dict[str, dict[Lang, str]] = {
    "trip.leg": {
        "en": "{leg}: {from_} to {to}, departs {date} {time} IST",
        "hi": "{leg}: {from_} से {to}, रवानगी {date} {time} IST",
    },
    "confirm.subject": {
        "en": "Confirm your Fog Link trip watch",
        "hi": "Fog Link: यात्रा पर नज़र रखने की पुष्टि करें",
    },
    "confirm.body": {
        "en": "Someone asked Fog Link to email this address about this trip:\n{trip}\n\n"
        "Fog Link checks the trip on a schedule and emails only when something changes: the overall verdict, "
        "a deadline coming close, or fog forecast where a leg departs or arrives.\n\n"
        "To start, open this link within 24 hours:\n{confirm}\n\n"
        "If this was not you, ignore this email. Nothing more is sent, and the request is deleted after 24 hours.\n\n"
        "Cancel now: {stop}\n",
        "hi": "किसी ने Fog Link से इस पते पर इस यात्रा के बारे में ईमेल भेजने को कहा है:\n{trip}\n\n"
        "Fog Link तय समय पर यात्रा जाँचता है और सिर्फ़ बदलाव होने पर ईमेल भेजता है: कुल नतीजा बदले, "
        "कोई समय-सीमा पास आए, या किसी हिस्से की रवानगी या पहुँच की जगह पर कोहरे का पूर्वानुमान हो।\n\n"
        "शुरू करने के लिए 24 घंटे के अंदर यह लिंक खोलें:\n{confirm}\n\n"
        "अगर यह आपने नहीं किया, तो इस ईमेल को अनदेखा करें। आगे कुछ नहीं भेजा जाएगा और 24 घंटे बाद अनुरोध मिटा "
        "दिया जाएगा।\n\n"
        "अभी रद्द करें: {stop}\n",
    },
    "alert.subject": {
        "en": "Fog Link: your watched trip has changed",
        "hi": "Fog Link: आपकी यात्रा में बदलाव",
    },
    "alert.intro": {
        "en": "Changes since the last check of your trip:",
        "hi": "पिछली जाँच के बाद आपकी यात्रा में ये बदलाव हैं:",
    },
    "alert.verdict": {
        "en": "- Verdict now {new} (was {old}): {headline}",
        "hi": "- नतीजा अब {new} (पहले {old}): {headline}",
    },
    "alert.action": {
        "en": "- Act by {date} {time} IST: {title}",
        "hi": "- {date} {time} IST तक करें: {title}",
    },
    "alert.fog_dep": {
        "en": "- {band} forecast at {place} when {leg} departs, {time} IST.",
        "hi": "- {leg} की रवानगी के समय, {time} IST, {place} पर {band} का पूर्वानुमान।",
    },
    "alert.fog_arr": {
        "en": "- {band} forecast at {place} when {leg} arrives, {time} IST.",
        "hi": "- {leg} के पहुँचने के समय, {time} IST, {place} पर {band} का पूर्वानुमान।",
    },
    "alert.footer": {
        "en": "Fog Link checks again on its own until 2 hours after your last arrival, then deletes this watch.\n\n"
        "Stop these emails: {stop}\n",
        "hi": "Fog Link आपकी आख़िरी पहुँच के 2 घंटे बाद तक अपने आप जाँचता रहेगा, फिर यह निगरानी मिटा देगा।\n\n"
        "ये ईमेल बंद करें: {stop}\n",
    },
}


def t(lang: Lang, key: str, **values: Any) -> str:
    templates = _T[key]
    return (templates.get(lang) or templates["en"]).format(**values)


def verdict_name(lang: Lang, verdict: Verdict) -> str:
    return VERDICT_NAMES[lang][verdict]


def missing_translations() -> list[str]:
    return sorted(k for k, v in _T.items() if not v.get("hi") or not v.get("en"))
