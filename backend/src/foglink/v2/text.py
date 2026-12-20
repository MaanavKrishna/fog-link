"""v2 sentences in English and Hindi, as templates. Code fills the numbers; no text model writes anything here.
Times stay as HH:MM digits and codes stay in Latin letters in both languages."""

from __future__ import annotations

import re
from typing import Any

from foglink.engine.contract import Lang

APP_NAME = "Fog Link"  # the one place the product name lives ; templates use {app}

_T: dict[str, dict[Lang, str]] = {
    # recorded runs (RailRadar journeys overlay): counts, never a probability
    "hist.arrival": {
        "en": "On time on {n} of {runs} recorded runs at {place}; about {mean} min late on average; worst recorded "
        "{worst} min.",
        "hi": "{place} पर {runs} दर्ज यात्राओं में से {n} में समय पर; औसतन लगभग {mean} मिनट देर; सबसे ज़्यादा दर्ज देरी "
        "{worst} मिनट।",
    },
    "hist.arrival.early": {
        "en": "On time on {n} of {runs} recorded runs at {place}; on average about {mean} min early; worst recorded "
        "{worst} min late.",
        "hi": "{place} पर {runs} दर्ज यात्राओं में से {n} में समय पर; औसतन लगभग {mean} मिनट पहले; सबसे ज़्यादा दर्ज "
        "देरी {worst} मिनट।",
    },
    "hist.departure": {
        "en": "Left {place} on time on {n} of {runs} recorded runs; about {mean} min late on average; worst recorded "
        "{worst} min.",
        "hi": "{runs} दर्ज यात्राओं में से {n} में {place} से समय पर चली; औसतन लगभग {mean} मिनट देर; सबसे ज़्यादा दर्ज "
        "देरी {worst} मिनट।",
    },
    "hist.departure.early": {
        "en": "Left {place} on time on {n} of {runs} recorded runs; worst recorded {worst} min late.",
        "hi": "{runs} दर्ज यात्राओं में से {n} में {place} से समय पर चली; सबसे ज़्यादा दर्ज देरी {worst} मिनट।",
    },
    "hist.too_few": {
        "en": "Too few recorded runs at {place} to say ({runs}).",
        "hi": "{place} पर कहने के लिए दर्ज यात्राएँ बहुत कम हैं ({runs})।",
    },
    "hist.rel_too_few": {
        "en": "Too few recorded runs to say how often it is cancelled ({runs}).",
        "hi": "यह कितनी बार रद्द होती है, कहने के लिए दर्ज यात्राएँ बहुत कम हैं ({runs})।",
    },
    "hist.cancelled": {
        "en": "Cancelled on {n} of its last {runs} recorded runs.",
        "hi": "पिछली {runs} दर्ज यात्राओं में से {n} में रद्द हुई।",
    },
    "hist.not_cancelled": {
        "en": "Not cancelled in its last {runs} recorded runs.",
        "hi": "पिछली {runs} दर्ज यात्राओं में एक बार भी रद्द नहीं हुई।",
    },
    "hist.diverted": {"en": "Diverted on {n}.", "hi": "{n} बार रास्ता बदला गया।"},
    "absorb.plain": {
        "en": "You miss this only if {leg} is more than {minutes} min late.",
        "hi": "यह तभी छूटेगा जब {leg} {minutes} मिनट से ज़्यादा देर हो।",
    },
    "absorb.history": {
        "en": "You miss this only if {leg} is more than {minutes} min late. It was on time on {n} of {runs} recorded "
        "runs; worst {worst} min.",
        "hi": "यह तभी छूटेगा जब {leg} {minutes} मिनट से ज़्यादा देर हो। {runs} दर्ज यात्राओं में से {n} में यह समय पर "
        "थी; सबसे ज़्यादा {worst} मिनट।",
    },
    "absorb.never": {
        "en": "You miss this only if {leg} is more than {minutes} min late: never that late in {runs} recorded runs "
        "(worst {worst} min).",
        "hi": "यह तभी छूटेगा जब {leg} {minutes} मिनट से ज़्यादा देर हो: {runs} दर्ज यात्राओं में कभी इतनी देर नहीं हुई "
        "(सबसे ज़्यादा {worst} मिनट)।",
    },
    "risk.cancel": {
        "en": "{leg}: cancelled on {n} of its last {runs} recorded runs.",
        "hi": "{leg}: पिछली {runs} दर्ज यात्राओं में से {n} में रद्द हुई।",
    },
    "risk.late": {
        "en": "{leg}: late on {n} of {runs} recorded runs at your station; about {mean} min on average, worst {worst} "
        "min.",
        "hi": "{leg}: आपके स्टेशन पर {runs} दर्ज यात्राओं में से {n} में देर; औसतन लगभग {mean} मिनट, सबसे ज़्यादा {worst} मिनट।",
    },
    "risk.late.early": {
        "en": "{leg}: late on {n} of {runs} recorded runs at your station; usually on time or early, worst "
        "{worst} min.",
        "hi": "{leg}: आपके स्टेशन पर {runs} दर्ज यात्राओं में से {n} में देर; आम तौर पर समय पर या पहले, सबसे ज़्यादा {worst} मिनट।",
    },
    "risk.change.miss": {
        "en": "The change from {a} to {b} is likely to be missed.",
        "hi": "{a} से {b} का बदलाव छूटने की संभावना है।",
    },
    "risk.change.tight": {"en": "The change from {a} to {b} is tight.", "hi": "{a} से {b} का बदलाव कम समय वाला है।"},
    "risk.change.worst": {
        "en": "The change from {a} to {b} holds up to {minutes} min of delay; the worst recorded was {worst} min.",
        "hi": "{a} से {b} का बदलाव {minutes} मिनट तक की देरी झेल सकता है; सबसे ज़्यादा दर्ज देरी {worst} मिनट थी।",
    },
    "risk.fog": {
        "en": "Fog below 550 m on about {n} mornings in 10 at {place} around {hour}.",
        "hi": "{place} पर {hour} के आसपास 10 में से लगभग {n} सुबह कोहरा (550 मी से कम)।",
    },
    "risk.fog.climatology": {
        "en": "Fog below 550 m on about {n} mornings in 10 at {place} around {hour} at this time of year (past "
        "winters).",
        "hi": "साल के इस समय {place} पर {hour} के आसपास 10 में से लगभग {n} सुबह कोहरा (550 मी से कम; पिछली सर्दियाँ)।",
    },
    "risk.diverted": {
        "en": "{leg} is diverted today and will not reach your station.",
        "hi": "{leg} का आज रास्ता बदला गया है और यह आपके स्टेशन नहीं पहुँचेगी।",
    },
    # flight facts (statements, not probabilities)
    "fact.cat3": {
        "en": "{city} has a runway certified for low-visibility (CAT III) landings; whether your flight can use it "
        "depends on the aircraft and crew, which we cannot see.",
        "hi": "{city} में कम दृश्यता (CAT III) में उतरने के लिए प्रमाणित रनवे है; आपकी उड़ान इसका उपयोग कर सकती है या "
        "नहीं, यह विमान और चालक दल पर निर्भर है, जो हमें नहीं दिखते।",
    },
    "fact.not_cat3": {
        "en": "No runway at {city} is on the official low-visibility (CAT III) list; in thick fog arrivals wait or "
        "divert.",
        "hi": "{city} का कोई रनवे कम दृश्यता (CAT III) की आधिकारिक सूची में नहीं है; घने कोहरे में उड़ानें इंतज़ार करती "
        "हैं या कहीं और उतरती हैं।",
    },
    "flight.caveat": {
        "en": "This is not flight status. We do not know whether your aircraft and crew are approved for "
        "low-visibility landings, or how late the incoming aircraft is. Check with your airline before leaving.",
        "hi": "यह उड़ान की स्थिति नहीं है। हमें नहीं पता कि आपका विमान और चालक दल कम दृश्यता में उतरने के लिए स्वीकृत "
        "हैं या नहीं, या आने वाला विमान कितनी देर से है। निकलने से पहले अपनी एयरलाइन से पूछें।",
    },
    "flight.fog.high": {
        "en": "{leg}: fog is {kind} at {city} around the scheduled time, and no runway there is on the official "
        "low-visibility (CAT III) list.",
        "hi": "{leg}: तय समय के आसपास {city} पर कोहरा {kind} है, और वहाँ का कोई रनवे कम दृश्यता (CAT III) सूची में नहीं है।",
    },
    "flight.fog.cat3": {
        "en": "{leg}: fog is {kind} at {city} around the scheduled time; {city} has a CAT III runway.",
        "hi": "{leg}: तय समय के आसपास {city} पर कोहरा {kind} है; {city} में CAT III रनवे है।",
    },
    "flight.fog.odds": {"en": "{leg}: {odds}", "hi": "{leg}: कोहरा: {odds}"},
    "flight.fog.low": {
        "en": "{leg}: no fog reported or forecast at either end around the scheduled times.",
        "hi": "{leg}: तय समय के आसपास किसी भी छोर पर कोहरे की रिपोर्ट या पूर्वानुमान नहीं।",
    },
    "flight.fog.unusual": {
        "en": "{leg}: fog is unusual at both ends at these hours at this time of year (past winters); no forecast "
        "exists this far ahead.",
        "hi": "{leg}: साल के इस समय इन घंटों में दोनों छोर पर कोहरा असामान्य है (पिछली सर्दियाँ); इतने आगे का पूर्वानुमान नहीं होता।",
    },
    "absorb.flight_tail": {
        "en": "We have no run history for flights.",
        "hi": "उड़ानों के लिए हमारे पास पिछली यात्राओं का रिकॉर्ड नहीं है।",
    },
    "risk.fog.one": {
        "en": "Fog below 550 m on about 1 morning in 10 at {place} around {hour}.",
        "hi": "{place} पर {hour} के आसपास 10 में से लगभग 1 सुबह कोहरा (550 मी से कम)।",
    },
    "risk.fog.climatology.one": {
        "en": "Fog below 550 m on about 1 morning in 10 at {place} around {hour} at this time of year (past winters).",
        "hi": "साल के इस समय {place} पर {hour} के आसपास 10 में से लगभग 1 सुबह कोहरा (550 मी से कम; पिछली सर्दियाँ)।",
    },
    "risk.summary.train": {
        "en": "{number}: on time on {n} of {runs} recorded runs; nothing unusual.",
        "hi": "{number}: {runs} दर्ज यात्राओं में से {n} में समय पर; कुछ असामान्य नहीं।",
    },
    "risk.summary.none": {"en": "Nothing unusual found for this trip.", "hi": "इस यात्रा में कुछ असामान्य नहीं मिला।"},
    "fact.fog_days": {
        "en": "Fog below 550 m on {n} of {total} winter days at {city} ({window}, winters {first} to {last}).",
        "hi": "{city} पर {total} सर्दियों के दिनों में से {n} दिन कोहरा 550 मी से कम ({window}, सर्दियाँ {first} से {last})।",
    },
    "fact.airline_on_time": {
        "en": "{airline} flights at {city} were on time {pct}% in the fog months {period} (DGCA monthly figures for "
        "the airline at this airport, not this flight).",
        "hi": "कोहरे के महीनों {period} में {city} पर {airline} की उड़ानें {pct}% समय पर रहीं (DGCA के मासिक आँकड़े, "
        "इस हवाई अड्डे पर एयरलाइन के, इस उड़ान के नहीं)।",
    },
    "fact.rule": {"en": "If it happens: {situation}: {entitlement}", "hi": "अगर ऐसा हो: {situation}: {entitlement}"},
    "alt.timetable": {
        "en": "Later trains from the timetable for {day} (no live data that far ahead); check they run that day.",
        "hi": "{day} के लिए समय-सारणी से बाद की ट्रेनें (इतने आगे का लाइव डेटा नहीं); देख लें कि उस दिन चलती हैं।",
    },
    "alt.next_day": {"en": "Includes trains on the next day, {day}.", "hi": "अगले दिन, {day}, की ट्रेनें भी शामिल हैं।"},
    "check.cancel": {
        "en": "Before you set out, check that {leg} is running; if it is cancelled, {plan}. {rule}",
        "hi": "निकलने से पहले देख लें कि {leg} चल रही है; अगर रद्द हो, तो {plan}। {rule}",
    },
    "check.plan.alt": {"en": "take {train} at {time}", "hi": "{time} पर {train} लें"},
    "check.cancel.only": {
        "en": "Before you set out, check that {leg} is running. {note}. {rule}",
        "hi": "निकलने से पहले देख लें कि {leg} चल रही है। {note}। {rule}",
    },
    "alt.only_direct": {
        "en": "{leg} is the only direct train from {a} to {b}. If it is cancelled you will need to change trains on "
        "the way; ask at the station",
        "hi": "{a} से {b} की सीधी ट्रेन केवल {leg} है। अगर यह रद्द हो तो रास्ते में ट्रेन बदलनी होगी; स्टेशन पर पूछें",
    },
    "check.plan.ask": {"en": "ask for the next train to {place}", "hi": "{place} की अगली ट्रेन के बारे में पूछें"},
    "check.rule": {"en": "If it is cancelled: {entitlement}", "hi": "रद्द होने पर: {entitlement}"},
    "fact.fog_rare": {
        "en": "Fog is rare at {city} at this hour in past winters.",
        "hi": "पिछली सर्दियों में इस समय {city} पर कोहरा कम ही होता था।",
    },
    # verdict and answers (v2.27)
    "verdict.high.one": {"en": "One serious risk on this trip: {what}.", "hi": "इस यात्रा में एक गंभीर जोखिम: {what}।"},
    "verdict.high.many": {
        "en": "{count} serious risks on this trip; the first: {what}.",
        "hi": "इस यात्रा में {count} गंभीर जोखिम; पहला: {what}।",
    },
    "verdict.medium.one": {
        "en": "This trip should work, with 1 thing to watch: {what}.",
        "hi": "यह यात्रा ठीक रहनी चाहिए, बस 1 बात पर ध्यान दें: {what}।",
    },
    "verdict.medium.many": {
        "en": "This trip should work, with {n} things to watch; the first: {what}.",
        "hi": "यह यात्रा ठीक रहनी चाहिए, बस {n} बातों पर ध्यान दें; पहली: {what}।",
    },
    "verdict.low": {
        "en": "This trip looks steady: nothing unusual in the recorded runs or the fog record.",
        "hi": "यह यात्रा स्थिर दिखती है: दर्ज यात्राओं या कोहरे के रिकॉर्ड में कुछ असामान्य नहीं।",
    },
    "verdict.none": {
        "en": "No risk figures for this trip yet.",
        "hi": "इस यात्रा के जोखिम के आँकड़े अभी नहीं हैं।",
    },
    "verdict.r.cancel": {
        "en": "{number} was cancelled on {n} of its last {of} recorded runs",
        "hi": "{number} पिछली {of} दर्ज यात्राओं में से {n} में रद्द हुई",
    },
    "verdict.r.late": {
        "en": "{number} was late on {n} of {of} recorded runs",
        "hi": "{number} {of} दर्ज यात्राओं में से {n} में देर से पहुँची",
    },
    "verdict.r.diverted": {"en": "{number} is diverted today", "hi": "{number} का आज रास्ता बदला गया है"},
    "verdict.r.miss": {
        "en": "the change at {place} is likely to be missed",
        "hi": "{place} पर बदलाव छूटने की संभावना है",
    },
    "verdict.r.tight": {"en": "the change at {place} is tight", "hi": "{place} पर बदलाव में कम समय है"},
    "verdict.r.fog": {
        "en": "fog on about {n} mornings in 10 on {number}'s route",
        "hi": "{number} के रास्ते पर 10 में से लगभग {n} सुबह कोहरा",
    },
    "verdict.r.fog_now": {"en": "fog around {number}'s times", "hi": "{number} के समय के आसपास कोहरा"},
    "q.run": {"en": "Will it run?", "hi": "क्या ट्रेन चलेगी?"},
    "q.late": {"en": "How late?", "hi": "कितनी देर?"},
    "q.changes": {"en": "Will my changes hold?", "hi": "क्या बदलाव हो पाएँगे?"},
    "q.arrive": {"en": "When do I arrive?", "hi": "मैं कब पहुँचूँगा?"},
    "q.leave": {"en": "When do I leave?", "hi": "मैं कब निकलूँ?"},
    "q.fog": {"en": "Fog?", "hi": "कोहरा?"},
    "ans.run.cancelled_runs": {
        "en": "{number} was cancelled on {n} of its last {of} recorded runs",
        "hi": "{number} पिछली {of} दर्ज यात्राओं में से {n} में रद्द हुई",
    },
    "ans.run.none": {
        "en": "{number}: no cancellations in its last {of} recorded runs",
        "hi": "{number}: पिछली {of} दर्ज यात्राओं में एक बार भी रद्द नहीं",
    },
    "ans.run.cancelled": {"en": "{number} is cancelled today (live)", "hi": "{number} आज रद्द है (लाइव)"},
    "ans.run.diverted": {
        "en": "{number} is diverted today and will not reach your station (live)",
        "hi": "{number} का आज रास्ता बदला गया है और यह आपके स्टेशन नहीं पहुँचेगी (लाइव)",
    },
    "ans.late.live": {
        "en": "{number}: running {minutes} min late now (live)",
        "hi": "{number}: अभी {minutes} मिनट देर से (लाइव)",
    },
    "ans.late.history": {
        "en": "{number}: usually about {mean} min late at {place}; worst recorded {worst} min",
        "hi": "{number}: {place} पर आम तौर पर लगभग {mean} मिनट देर; सबसे ज़्यादा दर्ज {worst} मिनट",
    },
    "ans.late.early": {
        "en": "{number}: usually on time or early at {place}; worst recorded {worst} min",
        "hi": "{number}: {place} पर आम तौर पर समय पर या पहले; सबसे ज़्यादा दर्ज {worst} मिनट",
    },
    "ans.change.tight": {
        "en": "{place} is tight: {spare} min to spare.",
        "hi": "{place} पर कम समय: {spare} मिनट बचते हैं।",
    },
    "ans.change.safe": {"en": "{place} is safe: {spare}.", "hi": "{place} सुरक्षित: {spare}।"},
    "ans.change.miss": {
        "en": "{place} is likely to be missed: {likely} min against {needed} needed.",
        "hi": "{place} पर बदलाव छूट सकता है: ज़रूरत {needed} मिनट, बचते {likely} मिनट।",
    },
    "ans.change.unknown": {"en": "{place}: cannot time it yet.", "hi": "{place}: अभी आँका नहीं जा सकता।"},
    "ans.arrive": {
        "en": "{place} between {earliest} and {latest}, {day}",
        "hi": "{place}, {earliest} से {latest} के बीच, {day}",
    },
    "ans.leave": {"en": "Leave home by {latest}", "hi": "घर से {latest} तक निकलें"},
    "ans.leave.later": {
        "en": "We give a leave time from {day}, when live train data opens",
        "hi": "निकलने का समय {day} से बताएँगे, जब लाइव ट्रेन डेटा मिलने लगता है",
    },
    "ans.fog.unusual": {
        "en": "Fog is unusual on this route at these hours",
        "hi": "इन घंटों में इस रास्ते पर कोहरा असामान्य है",
    },
    "in.history_spread": {
        "en": "Range widened by {minutes} min because this train's recorded runs vary widely here (worst {worst} min)",
        "hi": "दायरा {minutes} मिनट बढ़ाया क्योंकि यहाँ इस ट्रेन की दर्ज यात्राओं में बहुत अंतर है (सबसे ज़्यादा {worst} मिनट)",
    },
    # steadier options (v2.33): timetable and recorded-run facts, not availability
    "opt.note": {"en": "Seats and fares not checked.", "hi": "सीट और किराया जाँचे नहीं गए।"},
    "opt.why": {
        "en": "On time on {n} of {runs} recorded runs; cancelled on {cancelled} of its last {checked}.",
        "hi": "{runs} दर्ज यात्राओं में से {n} में समय पर; पिछली {checked} में से {cancelled} में रद्द।",
    },
    "opt.why.none": {"en": "No recorded runs to compare.", "hi": "तुलना के लिए दर्ज यात्राएँ नहीं।"},
    "opt.why.via": {
        "en": "Weaker of the two trains: {worst} Change at {hub}: {gap}.",
        "hi": "दोनों में कमज़ोर ट्रेन: {worst} {hub} पर बदलाव: {gap}।",
    },
    "opt.why.change": {
        "en": "The change at {place} becomes {verdict}: {spare} to spare ({gap} between flights), from {old} to spare.",
        "hi": "{place} पर बदलाव {verdict} हो जाता है: {spare} बचते हैं (उड़ानों के बीच {gap}), पहले {old} बचते थे।",
    },
    "opt.change.safe": {"en": "safe", "hi": "सुरक्षित"},
    "opt.change.tight": {"en": "tight", "hi": "कम समय वाला"},
    "opt.why.fog": {
        "en": "At {place}, fog below 550 m in about {now} reports in 10 around {hour_now}:00, {then} in 10 around "
        "{hour_then}:00 (past winters).",
        "hi": "{place} पर {hour_now}:00 के आसपास 10 में से लगभग {now} रिपोर्ट में कोहरा (550 मी से कम), "
        "{hour_then}:00 के आसपास 10 में से {then} (पिछली सर्दियाँ)।",
    },
    "opt.title.train": {"en": "Train {number} at {time}", "hi": "{time} पर ट्रेन {number}"},
    "opt.title.via": {"en": "{first}, then {second} via {hub}", "hi": "{hub} होकर {first}, फिर {second}"},
    "opt.title.flight": {"en": "Flight {number} at {time}", "hi": "{time} पर फ़्लाइट {number}"},
    "opt.trade.later": {"en": "Arrives {d} later.", "hi": "{d} देर से पहुँचती है।"},
    "opt.trade.earlier": {"en": "Arrives {d} earlier.", "hi": "{d} पहले पहुँचती है।"},
    "opt.trade.same": {"en": "Arrives at the same time.", "hi": "उसी समय पहुँचती है।"},
    "opt.trade.unknown": {"en": "Arrival time not known.", "hi": "पहुँचने का समय पता नहीं।"},
    "opt.trade.later_day": {"en": "Arrives {d} later, on {day}.", "hi": "{d} देर से, {day} को पहुँचती है।"},
    "opt.trade.earlier_day": {"en": "Arrives {d} earlier, on {day}.", "hi": "{d} पहले, {day} को पहुँचती है।"},
    "opt.trade.punctuality": {
        "en": "Late more often than {number}: on time on {n} of {runs} recorded runs against {cur_n} of {cur_runs}.",
        "hi": "{number} से ज़्यादा बार देर: {runs} दर्ज यात्राओं में से {n} में समय पर, जबकि {number} {cur_runs} में से {cur_n} में।",
    },
    "opt.trade.other_airline": {
        "en": "Different airline: separate ticket and baggage.",
        "hi": "अलग एयरलाइन: अलग टिकट और सामान।",
    },
    "opt.trade.leave_home_earlier": {"en": "Leave home {d} earlier.", "hi": "घर से {d} पहले निकलें।"},
    "opt.none.facts_after": {
        "en": "No better option found. The trains from {a} toward {b} after {after} are {list}; none has a steadier "
        "record with a change that holds.",
        "hi": "बेहतर विकल्प नहीं मिला। {after} के बाद {a} से {b} की ओर की ट्रेनें: {list}; किसी का रिकॉर्ड ज़्यादा भरोसेमंद "
        "नहीं, या बदलाव नहीं हो पाता।",
    },
    "opt.none.facts": {
        "en": "No better option found. The trains from {a} toward {b} on {day} are {list}; none has a steadier record "
        "with a change that holds.",
        "hi": "बेहतर विकल्प नहीं मिला। {day} को {a} से {b} की ओर की ट्रेनें: {list}; किसी का रिकॉर्ड ज़्यादा भरोसेमंद "
        "नहीं, या बदलाव नहीं हो पाता।",
    },
    "opt.trade.change": {"en": "One extra change.", "hi": "एक बदलाव ज़्यादा।"},
    "opt.trade.leaves_earlier": {"en": "Leaves {d} earlier.", "hi": "{d} पहले निकलती है।"},
    "opt.none.only_direct": {
        "en": "{leg} is the only direct train from {a} to {b} that day in the timetable we read.",
        "hi": "हमारी पढ़ी समय-सारणी में उस दिन {a} से {b} की सीधी ट्रेन केवल {leg} है।",
    },
    "opt.none.train": {
        "en": "{leg} is the only direct train from {a} to {b} we found with a steadier record",
        "hi": "{a} से {b} के लिए बेहतर रिकॉर्ड वाली सीधी ट्रेन {leg} के अलावा नहीं मिली",
    },
    "opt.none.hub": {
        "en": "No better option found: {note}, and the routes with one change at {hub} arrive later than your plan "
        "allows or are no steadier.",
        "hi": "बेहतर विकल्प नहीं मिला: {note}, और {hub} पर एक बदलाव वाले रास्ते आपकी योजना से देर से पहुँचते हैं या "
        "ज़्यादा भरोसेमंद नहीं।",
    },
    "opt.none.allowance": {
        "en": "Other trains were not looked up: today's train-data allowance is nearly used.",
        "hi": "दूसरी ट्रेनें नहीं देखी गईं: आज का ट्रेन-डेटा भत्ता लगभग ख़त्म है।",
    },
    "opt.none.later": {
        "en": "Other trains are looked up nearer the day.",
        "hi": "दूसरी ट्रेनें यात्रा के दिन के पास देखी जाएँगी।",
    },
    "opt.none.generic": {
        "en": "No better option found in the timetables and recorded runs we can read.",
        "hi": "जो समय-सारणी और दर्ज यात्राएँ हम पढ़ सकते हैं, उनमें बेहतर विकल्प नहीं मिला।",
    },
    "say.option": {"en": "A steadier option exists: {title}.", "hi": "एक ज़्यादा भरोसेमंद विकल्प है: {title}।"},
    # trip conversation (v2.34)
    "chat.hello": {"en": "Ask me about this trip.", "hi": "इस यात्रा के बारे में पूछें।"},
    "chat.option": {"en": "Option: {title}. {why} {tradeoff}", "hi": "विकल्प: {title}। {why} {tradeoff}"},
    "chat.rule": {"en": "If it is cancelled: {text}", "hi": "रद्द होने पर: {text}"},
    "chat.flight.why": {
        "en": "Another flight on {route} that day (DGCA schedule).",
        "hi": "उस दिन {route} पर दूसरी उड़ान (DGCA समय-सारणी)।",
    },
    "chat.no_record": {"en": "No recorded runs for {number} there.", "hi": "वहाँ {number} की दर्ज यात्राएँ नहीं।"},
    "chat.no_rule": {"en": "No rule found for that.", "hi": "उसके लिए कोई नियम नहीं मिला।"},
    "chat.no_fog": {"en": "No fog record for {place}.", "hi": "{place} का कोहरे का रिकॉर्ड नहीं।"},
    "chat.diff.arrive_later": {"en": "Arrives {d} later ({time}).", "hi": "{d} देर से पहुँचेंगे ({time})।"},
    "chat.diff.arrive_earlier": {"en": "Arrives {d} earlier ({time}).", "hi": "{d} पहले पहुँचेंगे ({time})।"},
    "chat.diff.leave": {"en": "Leave home by {time}.", "hi": "घर से {time} तक निकलें।"},
    "chat.diff.gone": {"en": "No longer a risk: {text}", "hi": "अब जोखिम नहीं: {text}"},
    "chat.diff.new": {"en": "New risk: {text}", "hi": "नया जोखिम: {text}"},
    "chat.diff.none": {"en": "Nothing changes in the risks.", "hi": "जोखिमों में कोई बदलाव नहीं।"},
    "chat.refusal": {"en": "I can only help with this trip.", "hi": "मैं केवल इस यात्रा में मदद कर सकता हूँ।"},
    "chat.best": {"en": "Best option: {title}. {why} {tradeoff}", "hi": "सबसे अच्छा विकल्प: {title}। {why} {tradeoff}"},
    "chat.also": {"en": "Also: {title}.", "hi": "और: {title}।"},
    "chat.rule_src": {"en": "If it is cancelled: {text} ({source}).", "hi": "रद्द होने पर: {text} ({source})।"},
    "chat.checked": {
        "en": "Checked your trip with {title}: {verdict}",
        "hi": "{title} के साथ आपकी यात्रा जाँची: {verdict}",
    },
    "chat.that_option": {"en": "that option", "hi": "वह विकल्प"},
    "chat.q.check": {
        "en": "Shall I check your whole trip with this instead?",
        "hi": "क्या मैं इसके साथ आपकी पूरी यात्रा जाँचूँ?",
    },
    "chat.q.open": {
        "en": "It would open up if you could leave {place} earlier or the next morning. Can you?",
        "hi": "अगर आप {place} से पहले या अगली सुबह निकल सकें तो विकल्प मिल सकते हैं। क्या ऐसा हो सकता है?",
    },
    "chat.q.safer": {
        "en": "Shall I look for a steadier option than {number}?",
        "hi": "क्या मैं {number} से ज़्यादा भरोसेमंद विकल्प देखूँ?",
    },
    "chat.q.switch": {
        "en": "Do you want to switch your plan to this?",
        "hi": "क्या आप अपनी योजना इसमें बदलना चाहेंगे?",
    },
    "chat.s.next_morning": {"en": "What if I leave the next morning?", "hi": "अगर मैं अगली सुबह निकलूँ तो?"},
    "chat.s.earlier_flight": {"en": "What if I take an earlier flight?", "hi": "अगर मैं पहले वाली उड़ान लूँ तो?"},
    "chat.s.owed": {"en": "What am I owed if it is cancelled?", "hi": "रद्द होने पर मुझे क्या मिलेगा?"},
    "chat.s.check_with": {"en": "Check my trip with {title}", "hi": "{title} के साथ मेरी यात्रा जाँचें"},
    "chat.s.why": {"en": "Why is that steadier?", "hi": "वह ज़्यादा भरोसेमंद क्यों है?"},
    "chat.s.direct": {"en": "Anything without a change?", "hi": "बिना बदलाव वाला कुछ?"},
    "chat.q.earlier_flight": {
        "en": "An earlier flight into {place} would open more trains. Shall I look at earlier flights?",
        "hi": "{place} के लिए पहले वाली उड़ान से ज़्यादा ट्रेनें मिल सकती हैं। क्या मैं पहले की उड़ानें देखूँ?",
    },
    "chat.q.owed": {
        "en": "Shall I tell you what you are owed if it is cancelled?",
        "hi": "क्या मैं बताऊँ कि रद्द होने पर आपको क्या मिलेगा?",
    },
    "chat.fog.hour": {
        "en": "Fog below 550 m in about {n} reports in 10 at {place} around {hour} in past winters ({window}).",
        "hi": "पिछली सर्दियों में ({window}) {place} पर {hour} के आसपास 10 में से लगभग {n} रिपोर्ट में कोहरा (550 मी से कम)।",
    },
    "chat.fog.leaves": {"en": "{number} leaves there at {time}.", "hi": "{number} वहाँ से {time} पर निकलती है।"},
    "chat.fog.arrives": {"en": "{number} arrives there at {time}.", "hi": "{number} वहाँ {time} पर पहुँचती है।"},
    "chat.switch_hint": {
        "en": 'Use "Switch to this plan" on the page to make it your plan; nothing is booked.',
        "hi": 'इसे अपनी योजना बनाने के लिए पेज पर "इस योजना पर जाएँ" दबाएँ; कुछ भी बुक नहीं होता।',
    },
    "chat.handover": {
        "en": "{total} at {place} between {a} and {b}; {verdict}.",
        "hi": "{a} और {b} के बीच {place} में {total}; {verdict}।",
    },
    "chat.handover.transfer": {
        "en": "That includes {minutes} min to get to {place}.",
        "hi": "इसमें {place} तक पहुँचने के {minutes} मिनट शामिल हैं।",
    },
    "chat.handover.unknown": {
        "en": "The time at {place} between {a} and {b} cannot be worked out yet: {b} could not be read.",
        "hi": "{a} और {b} के बीच {place} में समय अभी नहीं निकाला जा सकता: {b} की जानकारी नहीं मिली।",
    },
    "chat.handover.none": {"en": "This trip has no change between legs.", "hi": "इस यात्रा में कोई बदलाव नहीं है।"},
    "chat.verdict.safe": {"en": "the change is safe", "hi": "बदलाव सुरक्षित है"},
    "chat.verdict.tight": {"en": "the change is tight", "hi": "बदलाव में समय कम है"},
    "chat.verdict.miss": {"en": "the change is likely to be missed", "hi": "बदलाव छूट सकता है"},
    "chat.verdict.unknown": {"en": "the change cannot be timed yet", "hi": "बदलाव अभी आँका नहीं जा सकता"},
    "chat.compare.trip": {"en": "Trip {n}: {headline}", "hi": "यात्रा {n}: {headline}"},
    "chat.compare.worst": {"en": "The riskiest is trip {n}.", "hi": "सबसे जोखिम वाली यात्रा {n} है।"},
    "chat.compare.one": {"en": "This journey is a single trip.", "hi": "यह सफ़र एक ही यात्रा है।"},
    "chat.s.safer": {"en": "Is there a safer option than {number}?", "hi": "क्या {number} से सुरक्षित विकल्प है?"},
    "chat.s.cancel": {"en": "What if {number} is cancelled?", "hi": "अगर {number} रद्द हो तो?"},
    "chat.s.earlier": {"en": "What if I leave a day earlier?", "hi": "अगर मैं एक दिन पहले निकलूँ तो?"},
    # trips of a longer itinerary
    "trip.now": {"en": "Trip {n} of {total}: checked now", "hi": "यात्रा {n} / {total}: अभी जाँची गई"},
    "trip.later": {
        "en": "Trip {n} of {total}, {day}: we will check this nearer the day",
        "hi": "यात्रा {n} / {total}, {day}: इसे यात्रा के दिन के पास जाँचेंगे",
    },
    "trip.done": {"en": "Trip {n} of {total}: already over", "hi": "यात्रा {n} / {total}: पूरी हो चुकी"},
    # estimate inputs
    "in.schedule": {"en": "Scheduled {time}", "hi": "तय समय {time}"},
    "in.live": {
        "en": "Running {minutes} min late now, near {place} (live)",
        "hi": "अभी {minutes} मिनट देर से, {place} के पास (लाइव)",
    },
    "in.live_ontime": {"en": "On time now, near {place} (live)", "hi": "अभी समय पर, {place} के पास (लाइव)"},
    "in.further_loss": {
        "en": "Usually loses {minutes} more min before {stop} (history)",
        "hi": "आम तौर पर {stop} तक {minutes} मिनट और देर होती है (इतिहास)",
    },
    "in.further_gain": {
        "en": "Usually makes up {minutes} min before {stop} (history)",
        "hi": "आम तौर पर {stop} तक {minutes} मिनट की भरपाई होती है (इतिहास)",
    },
    "in.history_delay": {
        "en": "Usually {minutes} min late at {stop} (history)",
        "hi": "आम तौर पर {stop} पर {minutes} मिनट देर (इतिहास)",
    },
    "in.no_live": {
        "en": "No live position yet: schedule and history only",
        "hi": "अभी लाइव जानकारी नहीं: केवल समय-सारणी और इतिहास",
    },
    "in.out_of_time": {
        "en": "Live train data was not read in time: this leg uses the timetable",
        "hi": "लाइव ट्रेन डेटा समय पर नहीं पढ़ा जा सका: यह हिस्सा समय-सारणी से है",
    },
    "in.fog_arrival": {
        "en": "Fog {kind} at {airport} around landing: latest arrival widened by {minutes} min (estimate)",
        "hi": "उतरने के समय {airport} पर कोहरा {kind}: सबसे देर की पहुँच {minutes} मिनट बढ़ाई (अनुमान)",
    },
    "in.fog": {
        "en": "Fog {kind} on the remaining route: latest time widened by {minutes} min (estimate)",
        "hi": "आगे के रास्ते पर कोहरा {kind}: सबसे देर का समय {minutes} मिनट बढ़ाया (अनुमान)",
    },
    "fogkind.observed": {"en": "reported now", "hi": "अभी दर्ज"},
    "fogkind.forecast": {"en": "forecast", "hi": "पूर्वानुमान में"},
    "fogkind.usual": {"en": "usual at this hour", "hi": "इस समय आम"},
    "in.home": {"en": "{minutes} min from home", "hi": "घर से {minutes} मिनट"},
    "in.margin": {"en": "{minutes} min margin before departure", "hi": "रवानगी से {minutes} मिनट पहले"},
    "in.flight_live": {"en": "Airline board: {state} (live)", "hi": "एयरलाइन बोर्ड: {state} (लाइव)"},
    "in.flight_schedule": {"en": "Schedule only ({note})", "hi": "केवल समय-सारणी ({note})"},
    "in.observed": {"en": "Already happened at {time} (live)", "hi": "{time} पर हो चुका (लाइव)"},
    # leave home
    "leave.text": {
        "en": "Leave home between {earliest} and {latest}. Do not leave after {latest}: the train could leave from "
        "{time} at the earliest.",
        "hi": "घर से {earliest} से {latest} के बीच निकलें। {latest} के बाद न निकलें: ट्रेन सबसे जल्दी {time} पर जा सकती है।",
    },
    "leave.flight": {
        "en": "Leave home between {earliest} and {latest} to be at the airport {margin} min before departure.",
        "hi": "रवानगी से {margin} मिनट पहले हवाई अड्डे पहुँचने के लिए घर से {earliest} से {latest} के बीच निकलें।",
    },
    "leave.text.by": {
        "en": "Leave home by {latest}. Do not leave later: the train could leave from {time} at the earliest.",
        "hi": "घर से {latest} तक निकलें। इसके बाद न निकलें: ट्रेन सबसे जल्दी {time} पर जा सकती है।",
    },
    "leave.flight.by": {
        "en": "Leave home by {latest} to be at the airport {margin} min before departure.",
        "hi": "रवानगी से {margin} मिनट पहले हवाई अड्डे पहुँचने के लिए घर से {latest} तक निकलें।",
    },
    "wait.text": {
        "en": "About {hours} of waiting on a cold platform avoided (estimate).",
        "hi": "ठंडे प्लेटफ़ॉर्म पर लगभग {hours} का इंतज़ार बचा (अनुमान)।",
    },
    # handovers
    "ho.safe": {"en": "Safe: {min} to {max} min to spare.", "hi": "सुरक्षित: {min} से {max} मिनट बचते हैं।"},
    "ho.tight": {
        "en": "Tight: likely {likely} min to spare, but as little as {min} min.",
        "hi": "कम समय: संभवतः {likely} मिनट बचेंगे, पर {min} मिनट तक भी हो सकते हैं।",
    },
    "ho.miss": {
        "en": "Likely to miss: {likely} min to spare against {needed} needed.",
        "hi": "छूटने की संभावना: ज़रूरत {needed} मिनट, बचते {likely} मिनट।",
    },
    "ho.flight_connection": {
        "en": "Changing flights at {airport}: {needed} min allowed (estimate).",
        "hi": "{airport} पर फ़्लाइट बदलना: {needed} मिनट माने गए (अनुमान)।",
    },
    "ho.transfer": {
        "en": "{a} and {b} are different places: {minutes} min allowed to get across (estimate; add a ground leg to "
        "change it).",
        "hi": "{a} और {b} अलग जगहें हैं: बीच में जाने के {minutes} मिनट माने गए (अनुमान; बदलने के लिए सड़क का हिस्सा जोड़ें)।",
    },
    "place.airport": {"en": "{city} airport", "hi": "{city} हवाई अड्डा"},
    "ho.unknown": {"en": "Cannot time this handover yet.", "hi": "यह बदलाव अभी आँका नहीं जा सकता।"},
    "weak.handover": {
        "en": "Weakest link: the change from {a} to {b}.",
        "hi": "सबसे कमज़ोर कड़ी: {a} से {b} का बदलाव।",
    },
    "temp.no-airport": {
        "en": "No reporting airport near the start, so no temperature.",
        "hi": "शुरुआत के पास कोई रिपोर्ट देने वाला हवाई अड्डा नहीं, इसलिए तापमान नहीं।",
    },
    "temp.none-near": {
        "en": "No temperature: no airport within {km} km has reported in the last {hours} hours.",
        "hi": "तापमान नहीं: {km} किमी के भीतर किसी हवाई अड्डे ने पिछले {hours} घंटों में रिपोर्ट नहीं दी।",
    },
    "temp.silent": {
        "en": "No temperature: {city} airport has not reported in the last 3 hours.",
        "hi": "तापमान नहीं: {city} हवाई अड्डे ने पिछले 3 घंटों में रिपोर्ट नहीं दी।",
    },
    "temp.none": {
        "en": "No temperature: {city} airport's latest report does not give one.",
        "hi": "तापमान नहीं: {city} हवाई अड्डे की ताज़ा रिपोर्ट में तापमान नहीं है।",
    },
    "temp.far": {
        "en": "Temperature from {city} airport, {km} km away; it may differ at the station.",
        "hi": "तापमान {city} हवाई अड्डे से, {km} किमी दूर; स्टेशन पर अलग हो सकता है।",
    },
    "label.leg": {"en": "{title} ({a} to {b})", "hi": "{title} ({a} से {b})"},
    "label.ground": {"en": "the ground transfer", "hi": "सड़क से जाना"},
    "weak.appointment": {
        "en": "Weakest link: reaching {place} by {time}.",
        "hi": "सबसे कमज़ोर कड़ी: {time} तक {place} पहुँचना।",
    },
    "weak.leg": {"en": "Weakest link: {a}.", "hi": "सबसे कमज़ोर कड़ी: {a}।"},
    # moves
    "move.leave-as-planned": {
        "en": "Leave as planned; we keep checking.",
        "hi": "योजना के अनुसार निकलें; हम जाँचते रहेंगे।",
    },
    "move.wait-at-home": {
        "en": "Stay at home until {until}, and leave by {latest} at the latest. The train is running late.",
        "hi": "{until} तक घर पर रुकें, और {latest} तक ज़रूर निकल जाएँ। ट्रेन देर से चल रही है।",
    },
    "move.leave-by": {"en": "Leave by {latest} at the latest.", "hi": "{latest} तक ज़रूर निकल जाएँ।"},
    "move.leave-by.late": {
        "en": "Leave by {latest} at the latest. The train is running late, so there is no need to go earlier.",
        "hi": "{latest} तक ज़रूर निकल जाएँ। ट्रेन देर से चल रही है, इसलिए पहले जाने की ज़रूरत नहीं।",
    },
    "move.leave-now": {
        "en": "Leave now: the latest safe time to leave, {latest}, has passed.",
        "hi": "अभी निकलें: निकलने का आख़िरी सुरक्षित समय, {latest}, निकल चुका है।",
    },
    "move.leave-as-planned.by": {
        "en": "Leave as planned, by {latest} at the latest; we keep checking.",
        "hi": "योजना के अनुसार निकलें, {latest} तक ज़रूर; हम जाँचते रहेंगे।",
    },
    "move.take-alternative-train": {
        "en": "Take train {number} instead: it gives about {spare} min to spare.",
        "hi": "इसकी जगह ट्रेन {number} लें: लगभग {spare} मिनट बचेंगे।",
    },
    "move.cancel-and-refund": {
        "en": "Train {number} is 3+ hours late at your station: cancel for a full refund before it leaves "
        "(about {deadline} at the earliest).",
        "hi": "ट्रेन {number} आपके स्टेशन पर 3+ घंटे देर है: पूरे रिफ़ंड के लिए इसके चलने से पहले रद्द करें (सबसे जल्दी लगभग {deadline})।",
    },
    "move.cancel-and-refund.diverted": {
        "en": "Train {number} is diverted and will not reach your station: plan another way; ask the railway about a "
        "refund for the part not travelled.",
        "hi": "ट्रेन {number} का रास्ता बदला गया है और यह आपके स्टेशन नहीं पहुँचेगी: दूसरा साधन देखें; न की गई यात्रा "
        "के रिफ़ंड के बारे में रेलवे से पूछें।",
    },
    "in.partly_cancelled": {
        "en": "Partly cancelled today: this run stops short of your station (live)",
        "hi": "आज आंशिक रूप से रद्द: यह ट्रेन आपके स्टेशन से पहले रुक जाएगी (लाइव)",
    },
    "in.diverted": {
        "en": "Diverted today, but your stations are still on its route (live)",
        "hi": "आज रास्ता बदला गया, पर आपके स्टेशन अब भी रास्ते में हैं (लाइव)",
    },
    "in.diverted_past": {
        "en": "Diverted today: it will not reach your station (live)",
        "hi": "आज रास्ता बदला गया: यह आपके स्टेशन नहीं पहुँचेगी (लाइव)",
    },
    "in.rescheduled": {
        "en": "Rescheduled today: it leaves later than its timetable (live)",
        "hi": "आज समय बदला गया: यह समय-सारणी से देर से चलेगी (लाइव)",
    },
    "move.cancel-and-refund.cancelled": {
        "en": "Train {number} is cancelled: the fare is refunded in full.",
        "hi": "ट्रेन {number} रद्द है: पूरा किराया वापस मिलता है।",
    },
    "move.rebook-or-refund-flight": {
        "en": "Flight {number}: over 6 hours late or cancelled, the airline must offer another flight or a full "
        "refund. In fog no meals, hotel or compensation are owed.",
        "hi": "फ़्लाइट {number}: 6 घंटे से ज़्यादा देर या रद्द हो तो एयरलाइन को दूसरी फ़्लाइट या पूरा रिफ़ंड देना "
        "होगा। कोहरे में भोजन, होटल या मुआवज़ा देय नहीं।",
    },
    "move.fix-handover": {
        "en": "The change from {a} to {b} is likely to be missed: about {likely} min against {needed} needed. Look for "
        "a later connection now, before you set out.",
        "hi": "{a} से {b} का बदलाव छूटने की संभावना है: ज़रूरत {needed} मिनट, बचते लगभग {likely} मिनट। निकलने से "
        "पहले अभी कोई बाद का साधन देखें।",
    },
    "move.tell-receiver": {
        "en": "Tell the person meeting you: likely arrival {likely} (between {earliest} and {latest}).",
        "hi": "आपको लेने आने वाले को बताएँ: संभावित पहुँच {likely} ({earliest} से {latest} के बीच)।",
    },
    # spoken
    "say.handover.miss": {
        "en": "The change from {a} to {b} is likely to be missed.",
        "hi": "{a} से {b} का बदलाव छूटने की संभावना है।",
    },
    "say.handover.tight": {
        "en": "The change from {a} to {b} is tight: as little as {min} minutes to spare.",
        "hi": "{a} से {b} का बदलाव कम समय वाला है: केवल {min} मिनट तक बच सकते हैं।",
    },
    "say.leave": {"en": "Leave home by {latest}.", "hi": "घर से {latest} तक निकलें।"},
    "say.train": {
        "en": "{name} is running {minutes} minutes late.",
        "hi": "{name} {minutes} मिनट देर से चल रही है।",
    },
    "say.train_ontime": {"en": "{name} is running on time.", "hi": "{name} समय पर चल रही है।"},
    "say.arrive": {
        "en": "You will likely reach {place} at {likely}, between {earliest} and {latest}.",
        "hi": "आप संभवतः {likely} पर {place} पहुँचेंगे, {earliest} से {latest} के बीच।",
    },
    "say.fog": {"en": "Fog is {kind} on the way.", "hi": "रास्ते में कोहरा {kind}।"},
    "say.move": {"en": "Best move: {text}", "hi": "सबसे अच्छा कदम: {text}"},
    "say.estimate": {
        "en": "These are estimates, not guarantees.",
        "hi": "ये अनुमान हैं, गारंटी नहीं।",
    },
    # cannot assess
    "cant.train-data-limit": {
        "en": "We could not read train {number}: today's train data allowance is used up. It opens again at {reset}.",
        "hi": "ट्रेन {number} की जानकारी नहीं पढ़ी जा सकी: आज की ट्रेन डेटा सीमा पूरी हो गई। यह {reset} पर फिर खुलेगी।",
    },
    "cant.train-not-found": {
        "en": "Train {number} was not found. Please check the number.",
        "hi": "ट्रेन {number} नहीं मिली। कृपया नंबर जाँच लें।",
    },
    "cant.train-does-not-run-this-way": {
        "en": "Train {number} runs from {a} to {b}, not from {frm} to {to}. "
        "Please check the direction or the stations.",
        "hi": "ट्रेन {number} {a} से {b} जाती है, {frm} से {to} नहीं। कृपया दिशा या स्टेशन जाँच लें।",
    },
    "cant.station-not-on-route": {
        "en": "Train {number} runs from {a} to {b} and does not stop at both {frm} and {to}. "
        "Please check the stations.",
        "hi": "ट्रेन {number} {a} से {b} जाती है और {frm} व {to} दोनों पर नहीं रुकती। कृपया स्टेशन जाँच लें।",
    },
    "cant.train-does-not-run-that-day": {
        "en": "Train {number} does not run from your station on {date}; it runs on: {days}.",
        "hi": "ट्रेन {number} {date} को आपके स्टेशन से नहीं चलती; यह इन दिनों चलती है: {days}।",
    },
    "cant.source-down": {
        "en": "Train data is not available just now. Please try again in a few minutes.",
        "hi": "ट्रेन डेटा अभी उपलब्ध नहीं है। कृपया कुछ मिनट बाद फिर कोशिश करें।",
    },
    "cant.suggest-from": {
        "en": "Train {number} leaves from {sug}, not {asked}. Use {sug}?",
        "hi": "ट्रेन {number} {sug} से चलती है, {asked} से नहीं। {sug} लें?",
    },
    "cant.suggest-to": {
        "en": "Train {number} arrives at {sug}, not {asked}. Use {sug}?",
        "hi": "ट्रेन {number} {sug} पहुँचती है, {asked} नहीं। {sug} लें?",
    },
    "fit.changed": {
        "en": "{old} changed to {new}, where train {number} stops; please check",
        "hi": "{old} को {new} किया गया, जहाँ ट्रेन {number} रुकती है; कृपया जाँच लें",
    },
    "cant.no-leave-time": {
        "en": "No leave time is given until the train can be read.",
        "hi": "ट्रेन की जानकारी मिलने तक निकलने का समय नहीं बताया जाएगा।",
    },
    "in.limit": {
        "en": "Your train-data allowance for today is used up (it opens again at {reset}); this is from the timetable",
        "hi": "आज की आपकी ट्रेन डेटा सीमा पूरी हो गई ({reset} पर फिर खुलेगी); यह समय-सारणी से है",
    },
    "in.not_started": {
        "en": "This train has not started its run yet; times are from the timetable and its usual running",
        "hi": "यह ट्रेन अभी अपनी यात्रा पर नहीं निकली है; समय समय-सारणी और इसके आम चलने से हैं",
    },
    "in.timetable": {
        "en": "Timetable, not live: live train data could not be read",
        "hi": "समय-सारणी, लाइव नहीं: लाइव ट्रेन डेटा नहीं पढ़ा जा सका",
    },
    # night watch
    "nw.title": {"en": "{app}: your trip changed", "hi": "{app}: आपकी यात्रा में बदलाव"},
    "nw.leave_later": {
        "en": "You can leave later: by {time} ({minutes} min later than before).",
        "hi": "आप देर से निकल सकते हैं: {time} तक (पहले से {minutes} मिनट बाद)।",
    },
    "nw.leave_earlier": {
        "en": "Leave earlier: by {time} ({minutes} min earlier than before).",
        "hi": "जल्दी निकलें: {time} तक (पहले से {minutes} मिनट पहले)।",
    },
    "nw.cancelled": {"en": "A leg is cancelled. {move}", "hi": "एक हिस्सा रद्द है। {move}"},
    "nw.move": {"en": "New best move: {move}", "hi": "नया सबसे अच्छा कदम: {move}"},
    "nw.confirm_subject": {"en": "Confirm {app} alerts", "hi": "{app} अलर्ट की पुष्टि करें"},
    "nw.confirm_body": {
        "en": "Someone asked for {app} trip alerts at this address. To get them, open: {link}\n"
        "If it was not you, ignore this email; nothing more will be sent.",
        "hi": "इस पते पर {app} यात्रा अलर्ट माँगे गए हैं। पाने के लिए खोलें: {link}\n"
        "अगर यह आपने नहीं माँगा, तो इसे अनदेखा करें; आगे कुछ नहीं भेजा जाएगा।",
    },
    # route fog
    "rf.airport": {
        "en": "Fog reading from {city} airport, {km} km away.",
        "hi": "कोहरे की रिपोर्ट {city} हवाई अड्डे से, {km} किमी दूर।",
    },
    "rf.history": {
        "en": "Past winters' fog from {city} airport, {km} km away.",
        "hi": "पिछली सर्दियों का कोहरा {city} हवाई अड्डे से, {km} किमी दूर।",
    },
    "rf.no-fog-reading-near": {
        "en": "No fog reading near this station: no airport within {km} km has reported in the last {hours} hours.",
        "hi": "इस स्टेशन के पास कोहरे की रिपोर्ट नहीं: {km} किमी के भीतर किसी हवाई अड्डे ने पिछले {hours} घंटों में रिपोर्ट नहीं दी।",
    },
    "rf.weather-unavailable": {
        "en": "Airport weather could not be fetched just now.",
        "hi": "हवाई अड्डे का मौसम अभी नहीं मिल सका।",
    },
    "rf.airport-far": {
        "en": "That airport is over 75 km from this station, so its weather may differ here.",
        "hi": "यह हवाई अड्डा इस स्टेशन से 75 किमी से ज़्यादा दूर है, इसलिए यहाँ का मौसम अलग हो सकता है।",
    },
    "rf.airport-reports-rarely": {
        "en": "That airport reports only now and then.",
        "hi": "यह हवाई अड्डा कभी-कभार ही मौसम रिपोर्ट देता है।",
    },
    "rf.superseded.forecast": {
        "en": "The official forecast for this hour has fog below 550 m ({vis}); it takes the place of the odds.",
        "hi": "इस घंटे के आधिकारिक पूर्वानुमान में 550 मीटर से कम दृश्यता वाला कोहरा है ({vis}); यह संभावना की जगह लेता है।",
    },
    "rf.superseded.live": {
        "en": "The airport is reporting fog below 550 m now ({vis}); that takes the place of the odds.",
        "hi": "हवाई अड्डा अभी 550 मीटर से कम दृश्यता वाला कोहरा बता रहा है ({vis}); यह संभावना की जगह लेता है।",
    },
    "rf.vis": {"en": "{m} m", "hi": "{m} मीटर"},
    # receiver
    "recv.text": {
        "en": "Likely arrival at {place}: {likely} (between {earliest} and {latest}).",
        "hi": "{place} पर संभावित पहुँच: {likely} ({earliest} से {latest} के बीच)।",
    },
    "recv.leave": {
        "en": " Leave at {for_likely} to be there for the likely arrival at {likely}; it could be as early as "
        "{earliest}, so leave at {for_earliest} not to miss them.",
        "hi": " {likely} की संभावित पहुँच के लिए {for_likely} पर निकलें; ट्रेन {earliest} तक भी पहुँच सकती है, "
        "इसलिए उन्हें न चूकने के लिए {for_earliest} पर निकलें।",
    },
    "recv.unknown": {"en": "Arrival cannot be estimated yet.", "hi": "पहुँच का अनुमान अभी नहीं लग सकता।"},
    "hours": {"en": "{h} h {m} min", "hi": "{h} घंटे {m} मिनट"},
    "minutes": {"en": "{m} min", "hi": "{m} मिनट"},
}


def t(lang: Lang, key: str, **values: Any) -> str:
    return _T[key][lang].format(app=APP_NAME, **values)


def both(key: str, **values: Any) -> dict[Lang, str]:
    return {"en": t("en", key, **values), "hi": t("hi", key, **values)}


# Not a time already read out: "4:20 pm", "दोपहर 3:10", "रात 11:50" (a second pass would turn it into "सुबह").
_HHMM = re.compile(r"(?<![\d:])(?<!रात )(?<!सुबह )(?<!दोपहर )(?<!शाम )([01]\d|2[0-3]):([0-5]\d)\b(?!\s?(?:am|pm|बजे))")


def clock_12(text: str, lang: Lang) -> str:
    """HH:MM in a sentence as a 12-hour time read naturally: "3:10 pm"; in Hindi with the part of the day before it
    ("दोपहर 3:10")."""

    def say(m: re.Match[str]) -> str:
        h, minute = int(m.group(1)), m.group(2)
        twelve = h % 12 or 12
        clock = f"{twelve}:{minute}" if minute != "00" else f"{twelve}"
        if lang == "en":
            return f"{clock} {'am' if h < 12 else 'pm'}"
        part = "रात" if h < 4 or h >= 20 else "सुबह" if h < 12 else "दोपहर" if h < 16 else "शाम"
        return f"{part} {clock} बजे" if minute == "00" else f"{part} {clock}"

    return _HHMM.sub(say, text)


def duration(lang: Lang, minutes: int) -> str:
    h, m = divmod(max(0, minutes), 60)
    return t(lang, "hours", h=h, m=m) if h else t(lang, "minutes", m=m)
