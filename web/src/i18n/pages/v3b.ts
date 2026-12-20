// Words for the version 3 Cannot say and Receiver screens. Hindi written as people speak it.
const en = {
  cvTitle: "We cannot give a leave time for this trip",
  cvRead: "What we read",
  cvThisOne: "This is the one we cannot time",
  rxGoing: "Going to meet someone at {place}",
};

const hi: { [K in keyof typeof en]: string } = {
  cvTitle: "इस यात्रा के लिए निकलने का समय नहीं बता सकते",
  cvRead: "हमने यह पढ़ा",
  cvThisOne: "इसी का समय नहीं निकल पा रहा",
  rxGoing: "{place} पर किसी को लेने जा रहे हैं",
};

export const v3bStrings = { en, hi };
