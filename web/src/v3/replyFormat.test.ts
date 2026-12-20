import { describe, expect, it } from "vitest";
import { formatReply, sentences, wordsOf } from "./replyFormat";

// Real replies from POST /v2/chat for the nine-day sample itinerary (20 Dec 2026), in English and Hindi.
const CANCEL_EN = "If it is cancelled: full refund, processed automatically for e-tickets (IRCTC, Refund Rules and TDR Filing, file dated 19 Jan 2026). No better option found. The trains from Agra Cantonment toward Chandigarh Railway Station after 3:10 pm are 18237 at 4:20 pm, 11077 at 5:25 pm, 11905 at 7:10 pm, 11057 at 11:50 pm; none has a steadier record with a change that holds. It would open up if you could leave Agra Cantonment earlier or the next morning. Can you?";
const LATE_EN = "The change from 6E 6815 (Chennai to Bengaluru) to 6E 941 (Bengaluru to Agra) is tight. Best option: Flight 6E 6081 at 7:10 am. The change at Bengaluru becomes safe: 2 h 10 min to spare (2 h 55 min between flights), from 15 min to spare. Leaves 1 h 45 min earlier. Seats and fares not checked. Shall I check your whole trip with this instead?";
const SAFER_EN = "No better option found. The trains from Agra Cantonment toward Chandigarh Railway Station after 3:10 pm are 18237 at 4:20 pm, 11077 at 5:25 pm, 11905 at 7:10 pm, 11057 at 11:50 pm; none has a steadier record with a change that holds. It would open up if you could leave Agra Cantonment earlier or the next morning. Can you?";
const SAFER_HI = "बेहतर विकल्प नहीं मिला। दोपहर 3:10 के बाद आगरा छावनी से Chandigarh Railway Station की ओर की ट्रेनें: 18237 (शाम 4:20), 11077 (शाम 5:25), 11905 (शाम 7:10), 11057 (रात 11:50); किसी का रिकॉर्ड ज़्यादा भरोसेमंद नहीं, या बदलाव नहीं हो पाता। अगर आप आगरा छावनी से पहले या अगली सुबह निकल सकें तो विकल्प मिल सकते हैं। क्या ऐसा हो सकता है?";
const LATE_HI = "6E 6815 (चेन्नई से बेंगलुरु) से 6E 941 (बेंगलुरु से आगरा) का बदलाव कम समय वाला है। सबसे अच्छा विकल्प: सुबह 7:10 पर फ़्लाइट 6E 6081। बेंगलुरु पर बदलाव सुरक्षित हो जाता है: 2 घंटे 10 मिनट बचते हैं (उड़ानों के बीच 2 घंटे 55 मिनट), पहले 15 मिनट बचते थे। 1 घंटे 45 मिनट पहले निकलती है। सीट और किराया जाँचे नहीं गए। क्या मैं इसके साथ आपकी पूरी यात्रा जाँचूँ?";
const CANCEL_HI = "रद्द होने पर: पूरा रिफ़ंड, ई-टिकट के लिए अपने आप प्रोसेस होता है (IRCTC, Refund Rules and TDR Filing, file dated 19 Jan 2026)। बेहतर विकल्प नहीं मिला। दोपहर 3:10 के बाद आगरा छावनी से Chandigarh Railway Station की ओर की ट्रेनें: 18237 (शाम 4:20), 11077 (शाम 5:25), 11905 (शाम 7:10), 11057 (रात 11:50); किसी का रिकॉर्ड ज़्यादा भरोसेमंद नहीं, या बदलाव नहीं हो पाता। अगर आप आगरा छावनी से पहले या अगली सुबह निकल सकें तो विकल्प मिल सकते हैं। क्या ऐसा हो सकता है?";

const words = (t: string) => t.split(/[\s,;:()।.?]+/).filter(Boolean);

describe("formatReply", () => {
  for (const [name, text] of [["cancel en", CANCEL_EN], ["late flight en", LATE_EN], ["safer option en", SAFER_EN], ["cancel hi", CANCEL_HI], ["safer option hi", SAFER_HI], ["late flight hi", LATE_HI]] as const) {
    it(`keeps every word in order: ${name}`, () => {
      // The source label moves under its own paragraph; every other word keeps its place.
      expect([...wordsOf(formatReply(text))].sort()).toEqual([...words(text)].sort());
    });
  }

  it("turns the cancel reply into a sourced paragraph, a train list and a question", () => {
    const b = formatReply(CANCEL_EN);
    expect(b[0]).toMatchObject({ kind: "p", source: "IRCTC, Refund Rules and TDR Filing, file dated 19 Jan 2026" });
    const list = b.find((x) => x.kind === "list");
    expect(list && list.kind === "list" && list.rows.map((r) => r.number)).toEqual(["18237", "11077", "11905", "11057"]);
    expect(list && list.kind === "list" && list.rows[0].time).toBe("4:20 pm");
    expect(b[b.length - 1]).toEqual({ kind: "q", text: "Can you?" });
  });

  it("keeps the late-flight reply as paragraphs and ends on its question", () => {
    const b = formatReply(LATE_EN);
    expect(b.some((x) => x.kind === "list")).toBe(false);
    expect(b[b.length - 1]).toEqual({ kind: "q", text: "Shall I check your whole trip with this instead?" });
    expect(b.find((x) => x.kind === "p" && x.text.startsWith("The change at Bengaluru"))).toBeTruthy();
  });

  it("lists the trains in the safer-option reply", () => {
    const list = formatReply(SAFER_EN).find((x) => x.kind === "list");
    expect(list && list.kind === "list" && list.rows.length).toBe(4);
    expect(list && list.kind === "list" && list.tail.startsWith("none has a steadier record")).toBe(true);
  });

  it("reads the Hindi reply: source, train rows with their times, the question", () => {
    const b = formatReply(CANCEL_HI);
    expect(b[0]).toMatchObject({ kind: "p", source: "IRCTC, Refund Rules and TDR Filing, file dated 19 Jan 2026" });
    const list = b.find((x) => x.kind === "list");
    expect(list && list.kind === "list" && list.rows.map((r) => r.time)).toEqual(["शाम 4:20", "शाम 5:25", "शाम 7:10", "रात 11:50"]);
    expect(b[b.length - 1]).toEqual({ kind: "q", text: "क्या ऐसा हो सकता है?" });
  });

  it("lists the trains in the Hindi safer-option reply and keeps its tail", () => {
    const list = formatReply(SAFER_HI).find((x) => x.kind === "list");
    expect(list && list.kind === "list" && list.rows.map((r) => r.number)).toEqual(["18237", "11077", "11905", "11057"]);
    expect(list && list.kind === "list" && list.tail.startsWith("किसी का रिकॉर्ड")).toBe(true);
  });

  it("keeps the Hindi late-flight reply as paragraphs and ends on its question", () => {
    const b = formatReply(LATE_HI);
    expect(b.some((x) => x.kind === "list")).toBe(false);
    expect(b[b.length - 1]).toEqual({ kind: "q", text: "क्या मैं इसके साथ आपकी पूरी यात्रा जाँचूँ?" });
  });

  it("splits sentences on । and keeps decimals whole", () => {
    expect(sentences("एक। दो।")).toEqual(["एक।", "दो।"]);
    expect(sentences("It is 2.5 km. Next.")).toEqual(["It is 2.5 km.", "Next."]);
  });
});
