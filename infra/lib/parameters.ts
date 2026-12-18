/**
 * SSM parameter names (under ssmPrefix) the functions may read. The same lists build the IAM grants and the
 * FOGLINK_SSM_PARAMETERS variable, so the backend (backend/src/foglink/secrets.py) never asks for a name its role
 * may not read. A test on each side checks these names against secrets.py.
 */
export const SOURCE_KEY_PARAMETERS: readonly string[] = ["railradar-api-key", "aerodatabox-rapidapi-key"];
export const WATCH_KEY_PARAMETERS: readonly string[] = ["watch-key", "watch-hmac-key"];
/** Web push: the VAPID private key (API and night watch check function). */
export const WEBPUSH_KEY_PARAMETERS: readonly string[] = ["vapid-private-key"];
