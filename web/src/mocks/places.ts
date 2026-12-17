import type { Airport, SourceRef } from "../api/types";

const capSrc: SourceRef = {
  id: "sample",
  label: "Sample data for layout and offline use",
  url: "",
  freshness: "sample",
};

const a = (iata: string, icao: string, name: string, city: string, lat: number, lon: number, cat3: boolean): Airport => ({
  iata,
  icao,
  name,
  city,
  lat,
  lon,
  cat3,
  capabilityNote: cat3 ? "Listed as CAT III capable (sample entry)" : "Capability not confirmed (sample entry)",
  capabilitySource: capSrc,
});

export const SAMPLE_AIRPORTS: Airport[] = [
  a("DEL", "VIDP", "Indira Gandhi International", "Delhi", 28.5665, 77.1031, true),
  a("LKO", "VILK", "Chaudhary Charan Singh International", "Lucknow", 26.7606, 80.8893, true),
  a("ATQ", "VIAR", "Sri Guru Ram Dass Jee International", "Amritsar", 31.7096, 74.7973, true),
  a("JAI", "VIJP", "Jaipur International", "Jaipur", 26.8242, 75.8122, true),
  a("BLR", "VOBL", "Kempegowda International", "Bengaluru", 13.1986, 77.7066, true),
  a("VNS", "VEBN", "Lal Bahadur Shastri International", "Varanasi", 25.4524, 82.8593, false),
  a("PAT", "VEPT", "Jay Prakash Narayan International", "Patna", 25.5913, 85.088, false),
  a("BOM", "VABB", "Chhatrapati Shivaji Maharaj International", "Mumbai", 19.0896, 72.8656, false),
];

/** Railway stations to their nearest airport, for drawing fog over a train leg. Sample subset. */
export const STATION_AIRPORT: Record<string, string> = {
  NDLS: "DEL",
  DLI: "DEL",
  NZM: "DEL",
  ANVT: "DEL",
  LKO: "LKO",
  LJN: "LKO",
  ASR: "ATQ",
  JP: "JAI",
  BSB: "VNS",
  PNBE: "PAT",
  CNB: "LKO",
};

export const PLACE_NAMES: Record<string, string> = {
  NDLS: "New Delhi",
  DLI: "Old Delhi",
  NZM: "Hazrat Nizamuddin",
  ANVT: "Anand Vihar",
  LKO: "Lucknow",
  LJN: "Lucknow Jn",
  ASR: "Amritsar",
  JP: "Jaipur",
  BSB: "Varanasi",
  PNBE: "Patna",
  CNB: "Kanpur",
  DEL: "Delhi",
  BLR: "Bengaluru",
  ATQ: "Amritsar",
  JAI: "Jaipur",
  VNS: "Varanasi",
  PAT: "Patna",
  BOM: "Mumbai",
};

export function airportFor(code: string): string | null {
  if (SAMPLE_AIRPORTS.some((x) => x.iata === code)) return code;
  return Object.hasOwn(STATION_AIRPORT, code) ? STATION_AIRPORT[code] : null;
}

/** Display name for a station or airport code, if known locally. Own keys only. */
export function placeName(code: string): string | undefined {
  return Object.hasOwn(PLACE_NAMES, code) ? PLACE_NAMES[code] : undefined;
}
