// Interface text in English and Hindi. The voice: a calm person who knows the railways. Short sentences,
// one instruction, a time. No jargon on first view. The Hindi is written the way people speak, not translated
// word for word. Sentences about a trip are composed in src/lib/answer.ts from the API's numbers.

export const en = {
  appName: "Fog Link",
  skip: "Skip to the answer",
  langToggle: "हिन्दी",
  langToggleLabel: "हिन्दी में देखें",
  themeToNight: "Night view",
  themeToDay: "Day view",
  menu: "Menu",
  navLabel: "Fog Link pages",
  navTrip: "Your trip",
  navCheck: "Check a trip",
  navStation: "Station tonight",
  navRecord: "Track record",
  navFog: "Fog tonight",
  navRights: "What you can do",
  navHow: "How it works",
  home: "Fog Link, start again",

  // landing
  inputLabel: "Your ticket, or a flight number",
  inputPlaceholder: "Paste your ticket, or type a flight number like 6E 842",
  submit: "Check my trip",
  tomorrow: "Tomorrow",
  sources: "Sources",

  // reading the input
  reading: "Reading your ticket…",
  serviceDown: "The fog service isn't answering. Try again in a minute.",
  serviceNote: "The live fog service isn't answering. Anything you see is saved or sample data, and says so.",
  busy: "Too many checks at once. Wait a minute, then try again.",
  tryAgain: "Try again",

  // trip: answer
  sampleData: "Sample data: the live service isn't answering, so these numbers are not real.",

  // trip: scene caption (read by screen readers in place of the picture)

  // journey line
  journey: "Your journey",
  change: "{have} to change. You need {need}.",
  late: "{min} min late",
  bandClear: "clear",
  bandMist: "mist",
  bandFog: "fog",
  bandDense: "thick fog",

  // what-if

  // safer options

  // actions
  watch: "Watch",
  share: "Share",
  copied: "Link copied. It shows this trip, read-only.",

  // sheet links
  why: "Why",
  more: "More about this trip",
  rights: "Your rights",
  close: "Close",

  // why sheet

  // rights sheet

  // sources sheet
  asOf: "as of {date}",

  // watch sheet

  // watch confirm and stop pages (restyled in the next pass)
  id: "id",
  token: "token",
  watchStop: "Stop watching this trip",

  // durations
  km: "{n} km",
  m: "{n} m",
};

export type StringKey = keyof typeof en;

export const hi: Record<StringKey, string> = {
  appName: "फ़ॉग लिंक",
  skip: "सीधे जवाब पर जाएँ",
  langToggle: "English",
  langToggleLabel: "View in English",
  themeToNight: "रात का रूप",
  themeToDay: "दिन का रूप",
  menu: "मेन्यू",
  navLabel: "फ़ॉग लिंक के पन्ने",
  navTrip: "आपकी यात्रा",
  navCheck: "यात्रा जाँचें",
  navStation: "आज रात स्टेशन",
  navRecord: "हमारा रिकॉर्ड",
  navFog: "आज रात का कोहरा",
  navRights: "आप क्या कर सकते हैं",
  navHow: "यह कैसे काम करता है",
  home: "फ़ॉग लिंक, फिर से शुरू करें",

  inputLabel: "आपका टिकट, या फ़्लाइट नंबर",
  inputPlaceholder: "टिकट पेस्ट करें, या फ़्लाइट नंबर लिखें, जैसे 6E 842",
  submit: "यात्रा जाँचें",
  tomorrow: "कल",
  sources: "स्रोत",

  reading: "आपका टिकट पढ़ रहे हैं…",
  serviceDown: "कोहरे की सेवा अभी जवाब नहीं दे रही। एक मिनट बाद फिर कोशिश करें।",
  serviceNote: "लाइव कोहरा सेवा जवाब नहीं दे रही। जो दिख रहा है वह सहेजा हुआ या नमूना डेटा है, और यह लिखा भी है।",
  busy: "एक साथ बहुत जाँच हो गईं। एक मिनट रुककर फिर कोशिश करें।",
  tryAgain: "फिर कोशिश करें",

  sampleData: "नमूना डेटा: लाइव सेवा जवाब नहीं दे रही, इसलिए ये आँकड़े असली नहीं हैं।",


  journey: "आपकी यात्रा",
  change: "बदलने को {have} हैं। चाहिए {need}।",
  late: "{min} मिनट लेट",
  bandClear: "साफ़",
  bandMist: "धुंध",
  bandFog: "कोहरा",
  bandDense: "घना कोहरा",



  watch: "नज़र रखें",
  share: "शेयर करें",
  copied: "लिंक कॉपी हो गया। इसमें यह यात्रा सिर्फ़ देखने के लिए है।",

  why: "क्यों",
  more: "इस यात्रा के बारे में और",
  rights: "आपके अधिकार",
  close: "बंद करें",



  asOf: "{date} तक",


  id: "id",
  token: "token",
  watchStop: "इस यात्रा पर नज़र रखना बंद करें",

  km: "{n} किमी",
  m: "{n} मीटर",
};

export function interpolate(s: string, vars?: Record<string, string | number>): string {
  if (!vars) return s;
  return s.replace(/\{(\w+)\}/g, (_, k) => (k in vars ? String(vars[k]) : `{${k}}`));
}
