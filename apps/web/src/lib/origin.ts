/**
 * Whether a request comes from this site's own pages. Browsers send Sec-Fetch-Site; older
 * clients may only send Origin, which must then name the host the request was sent to.
 */
export function isSameOrigin(headers: Headers): boolean {
  const site = headers.get("sec-fetch-site");
  if (site !== null) return site === "same-origin";
  const origin = headers.get("origin");
  if (origin === null) return true; // not a browser cross-site request
  let host: string;
  try {
    host = new URL(origin).host;
  } catch {
    return false;
  }
  const hosts = [headers.get("x-forwarded-host"), headers.get("host")];
  return hosts.some((value) => value !== null && value.split(",")[0]?.trim() === host);
}
