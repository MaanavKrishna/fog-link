"""Write out/rules.json from the verified rule table (plan sections 2 and 3).

Every quote below was checked against the source text in raw/rules/ (see tests/test_rules.py,
which re-reads the source documents when they are present). Deadlines are data for plain code to
evaluate; nothing here is decided by a text model.
"""

from __future__ import annotations

from common import RAW, fetch, write_json
from rules_hi import HI
from sources import BY_ID, ref

IRCTC = "irctc-refund-rules"
PIB_RAIL = "pib-railways-2026-03-24"
CAR = "dgca-car-m4"

TDR_CAVEAT = ("The IRCTC rules (file dated 19 Jan 2026) require an online claim (TDR). A Ministry of "
              "Railways release of 24 Mar 2026 says the TDR requirement for e-tickets \"has been "
              "removed\". No implementing notice found and the IRCTC document is not updated. "
              "File the claim anyway to be safe, and confirm on IRCTC.")

RULES = [
    # ---------------- trains ----------------
    {
        "id": "train-late-3h", "mode": "train",
        "situation": ("Train runs more than 3 hours late against its scheduled departure from the "
                      "station where your journey starts, and you choose not to travel."),
        "entitlement": ("Full refund with no cancellation charge or clerkage, for confirmed, RAC, "
                        "waitlisted and Tatkal tickets. The concerned zonal railway decides whether to "
                        "accept the claim and how much to refund, not IRCTC."),
        "action": "File the online claim (TDR) for an e-ticket before the train actually departs.",
        "deadline": {"kind": "before", "anchor": "actualDeparture", "offsetMinutes": 0},
        "status": "unsettled", "caveat": TDR_CAVEAT,
        "quote": "the TDR is filed online before the actual departure of the train for availing full refund",
        "source": ref(IRCTC),
    },
    {
        "id": "train-cancelled", "mode": "train",
        "situation": "Railways cancel the train.",
        "entitlement": "Full refund, processed automatically for e-tickets.",
        "action": "Nothing to file for an e-ticket.",
        "deadline": {"kind": "none"},
        "status": "settled",
        "quote": "Refund will be processed automatically w.e.f. 01/07/2015",
        "source": ref(IRCTC),
    },
    {
        "id": "train-missed-connection", "mode": "train",
        "situation": "You miss a connecting train because the first train ran late.",
        "entitlement": ("Refund for the missed onward journey may be granted. Decided by the zonal "
                        "railway; not guaranteed."),
        "action": ("The two tickets must be linked PNRs. File the claim (TDR) within 3 hours of the "
                   "actual arrival of the train you travelled on."),
        "deadline": {"kind": "within", "anchor": "firstLegActualArrival", "offsetMinutes": 180},
        "status": "unsettled",
        "caveat": ("Two open questions. (1) Claim: " + TDR_CAVEAT + " (2) Linking: the conditions "
                   "come only from press reports of 2019 (not an official source, not verified by "
                   "this project). As reported, the second ticket is linked to "
                   "the first PNR at the time of booking it; no source supports linking two existing "
                   "tickets later, and whether the option still exists on IRCTC is not confirmed."),
        "quote": ("PNRs should be linked PNRs and TDR shall be filed within Three Hours of actual "
                  "arrival of train by which passenger has traveled."),
        "source": ref(IRCTC),
    },
    {
        "id": "train-cancel-confirmed-flat", "mode": "train",
        "situation": "You cancel a confirmed ticket well ahead of departure.",
        "entitlement": ("Refund minus a flat charge per passenger: AC First/Executive Rs 240, First "
                        "Class/AC 2 Tier Rs 200, AC Chair Car/AC 3 Tier/AC 3 Economy Rs 180 (GST "
                        "added on AC classes), Sleeper Rs 120, Second Rs 60."),
        "action": "Cancel before the flat-charge window closes.",
        "deadline": {"kind": "before", "anchor": "scheduledDeparture", "offsetMinutes": 72 * 60},
        "status": "unsettled",
        "caveat": ("IRCTC rules say the flat charge applies more than 48 hours before departure. A "
                   "Ministry of Railways release of 24 Mar 2026 says the 48, 12 and 4 hour windows "
                   "\"have been revised to 72, 24, and 8 hours\". The stricter 72 hours is used here. "
                   "Confirm on IRCTC."),
        "quote": ("If the ticket is presented for cancellation more than forty eight hours in advance "
                  "of the scheduled departure of the train"),
        "source": ref(IRCTC),
    },
    {
        "id": "train-cancel-confirmed-cutoff", "mode": "train",
        "situation": "You cancel a confirmed ticket close to departure.",
        "entitlement": ("25% of fare deducted in the first window (48 to 12 hours, or 72 to 24 hours "
                        "under the revised rule), 50% in the second (12 to 4 hours, or 24 to 8 "
                        "hours), in each case at least the flat per-passenger charge, plus GST on AC "
                        "classes. No refund after the last cut-off."),
        "action": "Cancel, or file the claim, before the last cut-off to get any refund.",
        "deadline": {"kind": "before", "anchor": "scheduledDeparture", "offsetMinutes": 8 * 60},
        "status": "unsettled",
        "caveat": ("IRCTC rules give a last cut-off of 4 hours before scheduled departure. A Ministry "
                   "of Railways release of 24 Mar 2026 says it is now 8 hours (windows 72, 24, 8). The "
                   "stricter 8 hours is used here. Confirm on IRCTC."),
        "quote": ("No refund of fare shall be admissible on the ticket having confirmed reservation in "
                  "case ticket is not cancelled or TDR not filed online upto four hours before the "
                  "scheduled departure of the train."),
        "source": ref(IRCTC),
    },
    {
        "id": "train-cancel-rac-waitlist", "mode": "train",
        "situation": "You cancel an RAC or waitlisted ticket.",
        "entitlement": "Refund minus Rs 60 clerkage per passenger (plus GST). Nothing after the cut-off.",
        "action": "Cancel at least 30 minutes before scheduled departure.",
        "deadline": {"kind": "before", "anchor": "scheduledDeparture", "offsetMinutes": 30},
        "status": "settled",
        "quote": ("shall be made after deducting the clerkage if the ticket is present for "
                  "cancellation upto thirty minutes before the scheduled departure of the train"),
        "source": ref(IRCTC),
    },
    {
        "id": "train-tatkal-confirmed", "mode": "train",
        "situation": "You cancel a confirmed Tatkal ticket yourself.",
        "entitlement": "No refund. (A train more than 3 hours late still follows the late-train rule.)",
        "action": "None.",
        "deadline": {"kind": "none"},
        "status": "settled",
        "quote": "No refund of fare shall be admissible on confirmed Tatkal Tickets.",
        "source": ref(IRCTC),
    },
    {
        "id": "train-eticket-after-chart", "mode": "train",
        "situation": "You want to cancel an e-ticket after the reservation chart is prepared.",
        "entitlement": "Online cancellation is possible only until chart preparation; after that, by claim only.",
        "action": "Cancel before the chart is prepared; after that, file a claim (TDR).",
        "deadline": {"kind": "none"},
        "status": "unsettled",
        "caveat": ("Chart time is not a fixed hour: the 24 Mar 2026 release says charts are now "
                   "prepared \"9-18 hours before departure\" (a 10-hour figure is press only). The same "
                   "release says the TDR requirement for e-tickets has been removed; the IRCTC document "
                   "is not updated. Confirm on IRCTC."),
        "quote": "E-Ticket can be cancelled online till preparation of charts",
        "source": ref(IRCTC),
    },
    {
        "id": "train-vande-bharat-sleeper", "mode": "train",
        "situation": "You cancel a confirmed Vande Bharat Sleeper or Amrit Bharat II ticket.",
        "entitlement": ("25% of fare deducted more than 72 hours ahead, 50% from 72 to 8 hours, "
                        "no refund inside 8 hours."),
        "action": "Cancel at least 8 hours before scheduled departure to get any refund.",
        "deadline": {"kind": "before", "anchor": "scheduledDeparture", "offsetMinutes": 8 * 60},
        "status": "settled",
        "quote": ("if the ticket is presented for cancellation in less than eight hours of the "
                  "scheduled departure of the train, no refund shall be granted."),
        "source": ref(IRCTC),
    },
    # ---------------- flights ----------------
    {
        "id": "flight-delay-6h", "mode": "flight",
        "situation": "Domestic flight expected to be delayed more than 6 hours from its scheduled time.",
        "entitlement": "Choice of an alternate flight within 6 hours, or a full refund.",
        "action": "Ask the airline for the alternate flight or the refund.",
        "deadline": {"kind": "none"},
        "status": "settled",
        "caveat": ("Para 3.4.4 exempts airlines from the meals and hotel facilities (Para 3.8) in "
                   "weather; its text does not exempt this alternate-or-refund option."),
        "quote": ("airlines shall offer an option of either an alternate flight within a period of 6 "
                  "hours or full refund of ticket to the passenger."),
        "source": ref(CAR),
    },
    {
        "id": "flight-delay-meals", "mode": "flight",
        "situation": ("Flight expected to be delayed 2 hours or more (block time up to 2.5 h), 3 hours "
                      "or more (2.5 to 5 h), or 4 hours or more (longer), and you checked in on time."),
        "entitlement": ("Meals and refreshments, but not owed when the delay is due to extraordinary "
                        "circumstances such as meteorological conditions (fog)."),
        "action": "Ask at the airline desk; in fog the airline may decline.",
        "deadline": {"kind": "none"},
        "status": "settled",
        "caveat": ("Para 3.4.4 with Para 1.5: the airline \"shall not be obliged to adhere to Para "
                   "3.8\" when the delay is caused by extraordinary circumstances, which include "
                   "meteorological conditions."),
        "quote": "if the passenger has checked in on time, and if the airline expects a delay",
        "source": ref(CAR),
    },
    {
        "id": "flight-delay-hotel", "mode": "flight",
        "situation": ("Total delay more than 24 hours, or more than 6 hours for a flight scheduled to "
                      "depart between 20:00 and 03:00."),
        "entitlement": ("Hotel accommodation when necessary (including transfers), but not owed when "
                        "the delay is due to meteorological conditions (fog)."),
        "action": "Ask at the airline desk; in fog the airline may decline.",
        "deadline": {"kind": "none"},
        "status": "settled",
        "caveat": ("Para 3.4.4 with Para 1.5 exempt airlines from Para 3.8 facilities in "
                   "extraordinary circumstances, including meteorological conditions."),
        "quote": ("more than 6 hrs for flights scheduled to depart between 2000 and 0300 hrs"),
        "source": ref(CAR),
    },
    {
        "id": "flight-cancel-refund", "mode": "flight",
        "situation": "Airline cancels your flight.",
        "entitlement": ("An alternate flight or a refund, as acceptable to you. The weather exemption "
                        "in Para 3.3.4 covers only compensation, so the text does not remove this "
                        "choice in fog."),
        "action": "Choose the alternate flight or the refund.",
        "deadline": {"kind": "none"},
        "status": "settled",
        "quote": "the airline shall offer an alternate flight or refund the ticket, as acceptable to the passenger.",
        "source": ref(CAR),
    },
    {
        "id": "flight-cancel-compensation", "mode": "flight",
        "situation": "Airline cancels your flight and told you less than 24 hours before departure.",
        "entitlement": ("The airline either provides an alternate flight acceptable to you, or a full "
                        "refund plus compensation: Rs 5,000 (block time up to 1 h), Rs 7,500 (1 to 2 h), "
                        "Rs 10,000 (over 2 h), or the one-way basic fare plus fuel charge if less. Not "
                        "payable when the cancellation is due to weather or other extraordinary "
                        "circumstances (Para 3.3.4), or if you gave no email or phone number at booking "
                        "(Para 3.3.3)."),
        "action": "Ask the airline; expect a refusal when fog caused the cancellation.",
        "deadline": {"kind": "none"},
        "status": "settled",
        "quote": "INR 10,000 or booked one-way basic fare plus airline fuel charge, whichever is less",
        "source": ref(CAR),
    },
    {
        "id": "flight-separate-tickets", "mode": "flight",
        "situation": ("You miss an onward flight booked on a separate ticket, or a flight after a "
                      "late train."),
        "entitlement": ("Nothing in the rules. Only a connecting flight on the same ticket number is "
                        "covered; train-to-flight connections have no rule in either regime."),
        "action": "Contact the onward airline early; any rebooking is at its discretion.",
        "deadline": {"kind": "none"},
        "status": "settled",
        "quote": "missed the connecting flight booked on the same ticket number of an airline",
        "source": ref(CAR),
    },
]


# Contract v1.1: the situation, detected by code from leg statuses, that makes a rule apply.
TRIGGERS = {
    "train-late-3h": "train-late-over-3h",
    "train-cancelled": "train-cancelled",
    "train-missed-connection": "train-missed-connection",
    "train-cancel-confirmed-flat": "user-cancels",
    "train-cancel-confirmed-cutoff": "user-cancels",
    "train-cancel-rac-waitlist": "user-cancels",
    "train-tatkal-confirmed": "user-cancels",
    "train-eticket-after-chart": "user-cancels",
    "train-vande-bharat-sleeper": "user-cancels",
    "flight-delay-meals": "flight-delayed-2h",
    "flight-delay-6h": "flight-delayed-over-6h",
    "flight-delay-hotel": "flight-delayed-hotel",
    "flight-cancel-refund": "flight-cancelled",
    "flight-cancel-compensation": "flight-cancelled",
    "flight-separate-tickets": "missed-onward-flight",
}
for _r in RULES:
    _r["trigger"] = TRIGGERS[_r["id"]]
    _r["hi"] = HI[_r["id"]]  # contract v1.2: Hindi text; quote stays in English


def fetch_documents() -> None:
    """Cache the source documents so tests/test_outputs.py can re-check every quote."""
    fetch(BY_ID[IRCTC]["url"], RAW / "rules" / "irctc_refund.pdf")
    fetch(BY_ID[CAR]["url"], RAW / "rules" / "car_m4.pdf")
    fetch(BY_ID[PIB_RAIL]["url"], RAW / "rules" / "pib_2244597.html")


if __name__ == "__main__":
    fetch_documents()
    print(write_json("rules.json", RULES), len(RULES), "rules")
