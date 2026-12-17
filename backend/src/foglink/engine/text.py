"""Every sentence the API shows a traveller, in English and Hindi, as templates.

Code fills in the numbers; nothing here is written by a text model. Numbers, times, codes and train or flight
numbers stay as digits and Latin letters in both languages so they read the same on a ticket.
"""

from __future__ import annotations

from typing import Any

from foglink.engine.contract import FogBand, Lang

BAND_NAMES: dict[Lang, dict[FogBand, str]] = {
    "en": {"clear": "clear", "mist": "mist", "fog": "fog", "dense": "dense fog"},
    "hi": {"clear": "साफ़", "mist": "धुंध", "fog": "कोहरा", "dense": "घना कोहरा"},
}

_T: dict[str, dict[Lang, str]] = {
    # ---- places and modes
    "mode.train": {"en": "Train {number}", "hi": "ट्रेन {number}"},
    "mode.flight": {"en": "Flight {number}", "hi": "फ़्लाइट {number}"},
    "place.proxy_label": {"en": "{code} (via {iata})", "hi": "{code} ({iata} के ज़रिए)"},
    "place.proxy_note": {
        "en": "{name} ({code}) uses fog data from the nearest airport, {city} ({iata}).",
        "hi": "{name} ({code}) के लिए सबसे पास के हवाई अड्डे, {city} ({iata}), का कोहरा डेटा लिया गया है।",
    },
    # ---- exposure reasons
    "exp.departs": {"en": "Departs", "hi": "रवानगी"},
    "exp.arrives": {"en": "Arrives", "hi": "पहुँच"},
    "exp.no_place": {
        "en": "{role} {place} {time} IST: no fog history for this place.",
        "hi": "{role} {place} {time} IST: इस जगह का कोहरे का पुराना रिकॉर्ड नहीं है।",
    },
    "exp.no_hour": {
        "en": "{role} {place} {time} IST: no fog history for this hour.",
        "hi": "{role} {place} {time} IST: इस घंटे का कोहरे का पुराना रिकॉर्ड नहीं है।",
    },
    "exp.history": {
        "en": "{role} {place} {time} IST: {pct}% of past reports at {hour}:00 IST were below 550 m "
        "({window}, winters {winters}, {reports} reports).",
        "hi": "{role} {place} {time} IST: {hour}:00 IST की पिछली रिपोर्टों में से {pct}% में दृश्यता 550 m से कम थी "
        "({window}, सर्दियाँ {winters}, {reports} रिपोर्ट)।",
    },
    "exp.kind.live": {"en": "Latest report", "hi": "ताज़ा रिपोर्ट"},
    "exp.kind.forecast": {"en": "Forecast", "hi": "पूर्वानुमान"},
    "exp.kind.variation": {"en": "Forecast {kind} group", "hi": "पूर्वानुमान का {kind} हिस्सा"},
    "exp.forecast": {
        "en": "{kind} for {place} then: {vis}{band} band, scored {score}.",
        "hi": "उस समय {place} के लिए {kind}: {vis}{band}, अंक {score}।",
    },
    "exp.average": {
        "en": "{place}: average of history and forecast, ({hist} + {fc}) / 2 = {avg}.",
        "hi": "{place}: पुराने रिकॉर्ड और पूर्वानुमान का औसत, ({hist} + {fc}) / 2 = {avg}।",
    },
    "exp.cat3": {
        "en": "{place} is certified for CAT III landings: {score} x {factor} = {reduced}.",
        "hi": "{place} पर CAT III लैंडिंग की मंज़ूरी है: {score} x {factor} = {reduced}।",
    },
    "exp.worse_end": {
        "en": "Exposure is the worse end: {score} of 100.",
        "hi": "दोनों सिरों में जो ज़्यादा है, वही अंक: 100 में से {score}।",
    },
    "exp.unknown": {
        "en": "No fog history or forecast for either end, so the score is 0: unknown, not safe.",
        "hi": "किसी भी सिरे का न पुराना रिकॉर्ड है न पूर्वानुमान, इसलिए अंक 0 है: इसका मतलब अनजान है, सुरक्षित नहीं।",
    },
    "exp.on_time": {
        "en": "On-time record at {airport}, {month}: {pct}% for {airline} (DGCA monthly figure, all day, "
        "reported by the airline).",
        "hi": "{airport} पर {month} में {airline} की समय-पालन दर: {pct}% (DGCA का मासिक आँकड़ा, पूरे दिन का, "
        "एयरलाइन द्वारा बताया गया)।",
    },
    "exp.on_time_season": {
        "en": "On-time record at {airport} in the fog season ({months}): ({parts}) / {count} = {pct}% for {airline} "
        "(DGCA monthly figures, all day, reported by the airline).",
        "hi": "कोहरे के मौसम ({months}) में {airport} पर {airline} की समय-पालन दर: ({parts}) / {count} = {pct}% "
        "(DGCA के मासिक आँकड़े, पूरे दिन के, एयरलाइन द्वारा बताए गए)।",
    },
    "exp.on_time_december": {
        "en": "{month} was {pct}%, but DGCA's report for that month shows disruption at one airline, "
        "so it is not used.",
        "hi": "{month} में यह {pct}% थी, पर DGCA की उस महीने की रिपोर्ट एक एयरलाइन में गड़बड़ी दिखाती है, "
        "इसलिए इसे नहीं लिया गया।",
    },
    "exp.on_time_group": {
        "en": "{airline} has no figure of its own in the DGCA report; "
        "this is the {group} group figure, which includes it.",
        "hi": "DGCA रिपोर्ट में {airline} का अलग आँकड़ा नहीं है; यह {group} समूह का आँकड़ा है, जिसमें यह शामिल है।",
    },
    "exp.on_time_none": {
        "en": "No DGCA on-time figure for {airline} at {airport}.",
        "hi": "{airport} पर {airline} का DGCA समय-पालन आँकड़ा नहीं है।",
    },
    # ---- connections
    "tr.train_train_same": {
        "en": "train to train at the same station: walk to the platform",
        "hi": "एक ही स्टेशन पर ट्रेन से ट्रेन: प्लेटफ़ॉर्म तक जाना",
    },
    "tr.train_train_other": {
        "en": "train to train across stations: cross the city",
        "hi": "अलग स्टेशनों पर ट्रेन से ट्रेन: शहर पार करना",
    },
    "tr.train_flight": {
        "en": "train to flight: reach the airport, check in and clear security",
        "hi": "ट्रेन से फ़्लाइट: हवाई अड्डे पहुँचना, चेक-इन और सुरक्षा जाँच",
    },
    "tr.flight_flight_same": {
        "en": "flight to flight on separate tickets: collect bags and check in again",
        "hi": "अलग टिकटों पर फ़्लाइट से फ़्लाइट: सामान लेना और फिर से चेक-इन",
    },
    "tr.flight_flight_other": {
        "en": "flight to flight across airports: transfer between airports",
        "hi": "अलग हवाई अड्डों पर फ़्लाइट से फ़्लाइट: एक हवाई अड्डे से दूसरे तक जाना",
    },
    "tr.flight_train": {
        "en": "flight to train: collect bags and reach the station",
        "hi": "फ़्लाइट से ट्रेन: सामान लेना और स्टेशन पहुँचना",
    },
    "conn.why_override": {"en": "the transfer time you set", "hi": "आपका दिया हुआ बदलने का समय"},
    "conn.why_default": {
        "en": "default allowance for {what}; change it if yours differs",
        "hi": "{what} के लिए मान लिया गया समय; आपका अलग हो तो बदलें",
    },
    "conn.broken": {
        "en": "{leg} is {state}, so this connection cannot be made as booked.",
        "hi": "{leg} {state} है, इसलिए यह कनेक्शन बुकिंग के मुताबिक़ नहीं बन सकता।",
    },
    "state.cancelled": {"en": "cancelled", "hi": "रद्द"},
    "state.diverted": {"en": "diverted", "hi": "दूसरी जगह भेजी गई"},
    "conn.basis_live": {"en": "live status", "hi": "लाइव स्थिति"},
    "conn.basis_live_late": {"en": "live status, {minutes} min late", "hi": "लाइव स्थिति, {minutes} मिनट देर"},
    "conn.basis_assumed": {
        "en": "what-if: {minutes} min later than scheduled",
        "hi": "मान लें: समय-सारणी से {minutes} मिनट देर",
    },
    "conn.basis_scheduled": {"en": "scheduled; no live status", "hi": "समय-सारणी से; लाइव स्थिति नहीं"},
    "conn.expected": {
        "en": "{leg} expected at {place} {time} IST ({basis}).",
        "hi": "{leg} {place} पर {time} IST पहुँचने की उम्मीद ({basis})।",
    },
    "conn.departs": {
        "en": "{leg} departs {place} {time} IST (scheduled).",
        "hi": "{leg} {place} से {time} IST पर रवाना (समय-सारणी)।",
    },
    "conn.buffer": {
        "en": "Buffer: {dep} - {arr} = {buffer} min.",
        "hi": "बीच का समय: {dep} - {arr} = {buffer} मिनट।",
    },
    "conn.needed": {"en": "Needed: {needed} min ({why}).", "hi": "ज़रूरी: {needed} मिनट ({why})।"},
    "conn.risky": {
        "en": "{buffer} - {needed} = {spare} min: short by {short} min. Risky.",
        "hi": "{buffer} - {needed} = {spare} मिनट: {short} मिनट कम। जोखिम भरा।",
    },
    "conn.tight": {
        "en": "{buffer} - {needed} = {spare} min spare, under the {margin} min margin. Tight.",
        "hi": "{buffer} - {needed} = {spare} मिनट बचे, {margin} मिनट की गुंजाइश से कम। समय कम है।",
    },
    "conn.safe": {
        "en": "{buffer} - {needed} = {spare} min spare. Safe.",
        "hi": "{buffer} - {needed} = {spare} मिनट बचे। सुरक्षित।",
    },
    "conn.slack": {
        "en": "{leg} can run up to {spare} min later than this before the connection breaks.",
        "hi": "{leg} इससे {spare} मिनट तक और देर से चले तब भी कनेक्शन बना रहेगा।",
    },
    # ---- assumptions
    "assume.margin": {
        "en": "A connection with less than {minutes} min to spare after the transfer time is called Tight.",
        "hi": "बदलने के समय के बाद {minutes} मिनट से कम बचें तो कनेक्शन को 'समय कम' कहा जाता है।",
    },
    "assume.transfer": {
        "en": "Default transfer time, {what}: {minutes} min. An assumption of this app, not an official minimum.",
        "hi": "बदलने का मान लिया गया समय, {what}: {minutes} मिनट। यह इस ऐप का अनुमान है, कोई सरकारी न्यूनतम नहीं।",
    },
    "assume.override": {
        "en": "Transfer time you set for every connection: {minutes} min.",
        "hi": "हर कनेक्शन के लिए आपका दिया हुआ बदलने का समय: {minutes} मिनट।",
    },
    # ---- headline
    "head.risky_short": {
        "en": "Risky: {prev} leaves you {short} min short for {next}.",
        "hi": "जोखिम: {prev} के बाद {next} के लिए {short} मिनट कम पड़ते हैं।",
    },
    "head.risky_broken": {
        "en": "Risky: the connection to {next} cannot be made as booked.",
        "hi": "जोखिम: {next} का कनेक्शन बुकिंग के मुताबिक़ नहीं बन सकता।",
    },
    "head.tight": {
        "en": "Tight: {prev} can run only {spare} min late before {next} is at risk.",
        "hi": "समय कम: {prev} सिर्फ़ {spare} मिनट देर से चले तो {next} ख़तरे में आ जाएगी।",
    },
    "head.safe": {
        "en": "Safe: {spare} min to spare between {prev} and {next}.",
        "hi": "सुरक्षित: {prev} और {next} के बीच {spare} मिनट बचे हैं।",
    },
    "head.no_legs": {"en": "No legs to assess.", "hi": "जाँचने के लिए कोई यात्रा नहीं।"},
    "head.leg_broken": {"en": "Risky: {leg} is {state}.", "hi": "जोखिम: {leg} {state} है।"},
    "head.unknown": {
        "en": "No fog history or forecast for this trip; no connection to check.",
        "hi": "इस यात्रा के लिए कोहरे का न पुराना रिकॉर्ड है न पूर्वानुमान; जाँचने को कोई कनेक्शन नहीं।",
    },
    "head.single": {
        "en": "Fog exposure {score} of 100 for this trip; no connection to check.",
        "hi": "इस यात्रा पर कोहरे का असर 100 में से {score}; जाँचने को कोई कनेक्शन नहीं।",
    },
    # ---- actions
    "act.role.departure": {"en": "departure", "hi": "रवानगी"},
    "act.role.arrival": {"en": "arrival", "hi": "पहुँच"},
    "act.fog_title": {
        "en": "{band} expected at {place} around your {role} ({time} IST)",
        "hi": "आपकी {role} ({time} IST) के आसपास {place} पर {band} की संभावना",
    },
    "act.fog_detail_flight": {
        "en": "The airport weather for that hour (latest report or forecast) puts visibility in the {band} band. "
        "Check your flight with the airline before you set out.",
        "hi": "उस घंटे के हवाई अड्डे के मौसम (ताज़ा रिपोर्ट या पूर्वानुमान) के अनुसार दृश्यता {band} की श्रेणी में है। "
        "निकलने से पहले एयरलाइन से अपनी फ़्लाइट की जानकारी लें।",
    },
    "act.fog_detail_train": {
        "en": "The airport weather for that hour (latest report or forecast) puts visibility in the {band} band. "
        "Check live running status before you set out.",
        "hi": "उस घंटे के हवाई अड्डे के मौसम (ताज़ा रिपोर्ट या पूर्वानुमान) के अनुसार दृश्यता {band} की श्रेणी में है। "
        "निकलने से पहले ट्रेन की लाइव स्थिति देखें।",
    },
    "act.conn_risky_title": {"en": "Your connection to {next} is at risk", "hi": "{next} का आपका कनेक्शन ख़तरे में है"},
    "act.conn_risky_more": {
        "en": "Look at the later options listed, and the rights below.",
        "hi": "नीचे दिए बाद के विकल्प और अपने अधिकार देखें।",
    },
    "act.conn_tight_title": {"en": "Keep a backup for {next}", "hi": "{next} के लिए दूसरा विकल्प तैयार रखें"},
    "act.deadline": {"en": "Deadline {time} IST on {date}.", "hi": "आख़िरी समय {date} को {time} IST।"},
    "act.deadline_passed": {
        "en": "The deadline passed at {time} IST on {date}.",
        "hi": "आख़िरी समय {date} को {time} IST पर निकल गया।",
    },
    "act.estimated": {
        "en": "Worked out from the scheduled time because no live time is available; it moves if the leg runs late.",
        "hi": "लाइव समय न होने से यह समय-सारणी से निकाला गया है; देर होने पर यह बदलेगा।",
    },
    "act.unsettled": {"en": "Unsettled: {caveat}", "hi": "पक्का नहीं: {caveat}"},
    "act.unsettled_default": {"en": "official sources disagree.", "hi": "सरकारी स्रोतों में अंतर है।"},
    "rule.english_only": {
        "en": "",
        "hi": "इस नियम का हिंदी पाठ अभी उपलब्ध नहीं है; अंग्रेज़ी पाठ दिखाया गया है।",
    },
    # ---- statuses
    "status.no_train_key": {
        "en": "No live train key configured; showing the timetable only.",
        "hi": "लाइव ट्रेन जानकारी चालू नहीं है; सिर्फ़ समय-सारणी दिखाई गई है।",
    },
    "status.no_flight_key": {
        "en": "No live flight key configured; showing the schedule only.",
        "hi": "लाइव फ़्लाइट जानकारी चालू नहीं है; सिर्फ़ समय-सारणी दिखाई गई है।",
    },
    "status.train_too_early": {
        "en": "Live status starts within two days of departure; showing the timetable.",
        "hi": "लाइव स्थिति रवानगी से दो दिन पहले से मिलती है; अभी समय-सारणी दिखाई गई है।",
    },
    "status.source_error_train": {
        "en": "Live train data unavailable ({detail}); showing the timetable.",
        "hi": "लाइव ट्रेन जानकारी नहीं मिली ({detail}); समय-सारणी दिखाई गई है।",
    },
    "status.source_error_flight": {
        "en": "Live flight data unavailable ({detail}); showing the schedule only.",
        "hi": "लाइव फ़्लाइट जानकारी नहीं मिली ({detail}); सिर्फ़ समय-सारणी दिखाई गई है।",
    },
    "status.not_on_route": {
        "en": "{code} is not on this train's route; times are estimates.",
        "hi": "{code} इस ट्रेन के रास्ते में नहीं है; समय अनुमान हैं।",
    },
    "status.no_live_position": {
        "en": "RailRadar has no live position for this run yet; times are from the timetable.",
        "hi": "RailRadar के पास इस यात्रा की लाइव जगह अभी नहीं है; समय, समय-सारणी से हैं।",
    },
    "status.unknown_airport": {
        "en": "{code} is not a known airport; showing the schedule only.",
        "hi": "{code} कोई जाना-पहचाना हवाई अड्डा नहीं है; सिर्फ़ समय-सारणी दिखाई गई है।",
    },
    "status.flight_too_early": {
        "en": "The airport board is checked from 24 hours before departure.",
        "hi": "हवाई अड्डे का बोर्ड रवानगी से 24 घंटे पहले से देखा जाता है।",
    },
    "status.flight_past": {
        "en": "This flight left more than 12 hours ago; the board is no longer checked.",
        "hi": "यह फ़्लाइट 12 घंटे से पहले जा चुकी है; अब बोर्ड नहीं देखा जाता।",
    },
    "status.not_on_board": {
        "en": "{number} is not on the {airport} departures board for that window.",
        "hi": "{number} उस समय के {airport} रवानगी बोर्ड पर नहीं है।",
    },
    "status.board_schedule_only": {
        "en": "The airport board has schedule data only for this flight, not live updates.",
        "hi": "हवाई अड्डे के बोर्ड पर इस फ़्लाइट की सिर्फ़ समय-सारणी है, लाइव जानकारी नहीं।",
    },
    "status.not_a_train_number": {
        "en": "{number} is not a five-digit train number, so live status was not looked up.",
        "hi": "{number} पाँच अंकों का ट्रेन नंबर नहीं है, इसलिए लाइव स्थिति नहीं देखी गई।",
    },
    "status.no_live_board": {
        "en": "Live flight status is available only at Delhi, Mumbai and Bengaluru; {airport} shows the schedule.",
        "hi": "लाइव फ़्लाइट स्थिति सिर्फ़ दिल्ली, मुंबई और बेंगलुरु में मिलती है; {airport} की समय-सारणी दिखाई गई है।",
    },
    "status.budget": {
        "en": "Today's or this month's allowance for live {source} data is used up; showing the schedule only.",
        "hi": "लाइव {source} जानकारी की आज या इस महीने की सीमा पूरी हो गई है; सिर्फ़ समय-सारणी दिखाई गई है।",
    },
    # ---- pulse
    "pulse.estimate": {
        "en": "Estimated from aircraft positions near the airport; counts can miss aircraft out of receiver range.",
        "hi": "हवाई अड्डे के पास विमानों की जगह से अनुमान; रिसीवर की पहुँच से बाहर के विमान छूट सकते हैं।",
    },
    "pulse.collecting": {
        "en": "Collecting: counts need positions taken about a minute apart.",
        "hi": "जानकारी जुट रही है: गिनती के लिए लगभग एक मिनट के अंतर पर ली गई जगहें चाहिए।",
    },
    "pulse.no_baseline": {
        "en": "No usual level yet for this hour: it needs at least {days} earlier days of positions, so this count "
        "cannot be called higher or lower than normal.",
        "hi": "इस घंटे का सामान्य स्तर अभी नहीं है: इसके लिए कम से कम {days} पिछले दिनों की जानकारी चाहिए, इसलिए "
        "इस गिनती को सामान्य से कम या ज़्यादा नहीं कहा जा सकता।",
    },
    "pulse.stale": {"en": "Latest positions are from {time}.", "hi": "सबसे नई जगहें {time} की हैं।"},
    # ---- ticket reading
    "ticket.no_legs": {
        "en": "No train or flight number found in the message.",
        "hi": "संदेश में कोई ट्रेन या फ़्लाइट नंबर नहीं मिला।",
    },
    "ticket.model_unusable": {
        "en": "A text model was asked to fill the gaps, but its answer could not be used.",
        "hi": "ख़ाली जगहें भरने के लिए टेक्स्ट मॉडल से पूछा गया, पर उसका जवाब इस्तेमाल नहीं हो सका।",
    },
    "ticket.model_rejected": {
        "en": "A text model was asked to fill the gaps, but none of its values passed the checks.",
        "hi": "ख़ाली जगहें भरने के लिए टेक्स्ट मॉडल से पूछा गया, पर उसका कोई भी मान जाँच में सही नहीं निकला।",
    },
    "ticket.model_filled": {
        "en": "Filled by a text model: {fields}; check them.",
        "hi": "टेक्स्ट मॉडल ने भरा: {fields}; इन्हें जाँच लें।",
    },
    "ticket.bad_date": {"en": "Could not read the date '{raw}'.", "hi": "तारीख़ '{raw}' पढ़ी नहीं जा सकी।"},
    "ticket.unlabelled_times": {
        "en": "Times were found without a departure or arrival label, so none was used.",
        "hi": "समय मिले पर उन पर रवानगी या पहुँच का निशान नहीं था, इसलिए कोई इस्तेमाल नहीं किया गया।",
    },
    "ticket.arrival_inferred": {
        "en": "The arrival date is not stated; it is taken as the first {time} after departure.",
        "hi": "पहुँचने की तारीख़ नहीं लिखी है; रवानगी के बाद का पहला {time} माना गया है।",
    },
    "ticket.arrival_before": {
        "en": "The arrival is not after the departure; both times were left out.",
        "hi": "पहुँच का समय रवानगी के बाद नहीं है; दोनों समय छोड़ दिए गए।",
    },
    "ticket.many_dates": {
        "en": "Several dates were found and none is marked as the journey date.",
        "hi": "कई तारीख़ें मिलीं और किसी पर यात्रा की तारीख़ का निशान नहीं है।",
    },
    "ticket.order_unknown": {
        "en": "Some departure times are missing, so the legs are kept in the order written.",
        "hi": "कुछ रवानगी समय नहीं मिले, इसलिए यात्राएँ लिखे गए क्रम में रखी गई हैं।",
    },
    "ticket.leg_note": {"en": "{number}: {note}", "hi": "{number}: {note}"},
    # ---- lookup
    "lookup.flight_none": {
        "en": "{number} is not in the DGCA schedule on {date}.",
        "hi": "{number}, {date} को DGCA समय-सारणी में नहीं है।",
    },
    "lookup.flight_sectors": {
        "en": "This flight number flies {count} sectors that day; keep the one you are on.",
        "hi": "यह फ़्लाइट नंबर उस दिन {count} हिस्सों में उड़ता है; जिसमें आप हैं, वही रखें।",
    },
    "lookup.no_timetable": {
        "en": "No current, licensed train timetable is available to this app, so trains cannot be looked up; "
        "enter the times from your ticket.",
        "hi": "इस ऐप के पास ट्रेन की कोई मौजूदा, लाइसेंस वाली समय-सारणी नहीं है, इसलिए ट्रेन खोजी नहीं जा सकती; "
        "अपने टिकट से समय भरें।",
    },
    "lookup.train_unknown": {
        "en": "Train {number} is not in the timetable data.",
        "hi": "ट्रेन {number} समय-सारणी में नहीं है।",
    },
    "lookup.train_stations": {
        "en": "Train {number} does not run between those stations in that order; pick from its stops.",
        "hi": "ट्रेन {number} उन स्टेशनों के बीच उस क्रम में नहीं चलती; उसके स्टेशनों में से चुनें।",
    },
    "lookup.train_not_running": {
        "en": "Train {number} does not reach that station on {date} by its timetable.",
        "hi": "समय-सारणी के अनुसार ट्रेन {number}, {date} को उस स्टेशन पर नहीं पहुँचती।",
    },
    # ---- examples
    "ex.train_flight.title": {
        "en": "Overnight train into Delhi, then a morning flight to Bengaluru",
        "hi": "रात की ट्रेन से दिल्ली, फिर सुबह की फ़्लाइट से बेंगलुरु",
    },
    "ex.flight_flight.title": {
        "en": "Lucknow to Delhi, then on to Bengaluru on a separate ticket",
        "hi": "लखनऊ से दिल्ली, फिर अलग टिकट पर बेंगलुरु",
    },
    "ex.flight_real": {
        "en": "{number} {origin} {dep}-{arr} is a real row of the DGCA winter schedule 2026, operating on {date}.",
        "hi": "{number} {origin} {dep}-{arr}, DGCA शीतकालीन समय-सारणी 2026 की असली पंक्ति है, {date} को चलती है।",
    },
    "ex.train_name": {"en": "Illustrative overnight train", "hi": "उदाहरण के लिए रात की ट्रेन"},
    "ex.train_illustrative": {
        "en": "The train leg is illustrative: its number and times are an example, not from a verified timetable.",
        "hi": "ट्रेन वाला हिस्सा सिर्फ़ उदाहरण है: इसका नंबर और समय किसी जाँची हुई समय-सारणी से नहीं हैं।",
    },
}


def t(lang: Lang, key: str, **values: Any) -> str:
    """The template for `key` in `lang`, filled with `values`. English is used if a Hindi template is missing."""
    templates = _T[key]
    return (templates.get(lang) or templates["en"]).format(**values)


def band_name(lang: Lang, band: FogBand) -> str:
    return BAND_NAMES[lang][band]


def keys() -> set[str]:
    return set(_T)


def missing_translations() -> list[str]:
    return sorted(k for k, v in _T.items() if not v.get("hi") and v.get("en"))
