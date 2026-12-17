// Personal details are removed from a pasted ticket before it leaves the device. The parser needs the
// train or flight number, stations, dates and times; it never needs a booking reference or contact details.

const EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;
// Indian mobile numbers with or without +91 / 0 and separators, and any run of 10 or more digits (PNR is 10).
const PHONE = /(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}\b/g;
const LONG_DIGITS = /\b\d{10,}\b/g;
// Airline booking references (PNR) are six letters or digits after a label.
const PNR_LABEL = /\b(PNR|Booking\s*(?:ref(?:erence)?|ID)|Confirmation\s*(?:code|no\.?))\s*[:#-]?\s*[A-Z0-9]{5,10}\b/gi;

export function redactTicket(text: string): string {
  return text
    .replace(EMAIL, "[email removed]")
    .replace(PNR_LABEL, "$1 [removed]")
    .replace(PHONE, "[phone removed]")
    .replace(LONG_DIGITS, "[number removed]");
}
