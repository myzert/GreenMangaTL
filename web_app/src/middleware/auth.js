const crypto = require("crypto");

const COOKIE_NAME = "nnk_session";

function signSession(username, secret) {
  const exp = Math.floor(Date.now() / 1000) + 86400 * 7;
  const payload = `${username}:${exp}`;
  const sig = crypto.createHmac("sha256", secret).update(payload).digest("hex");
  return `${payload}:${sig}`;
}

function verifySession(token, secret) {
  if (!token || typeof token !== "string") return null;
  const parts = token.split(":");
  if (parts.length !== 3) return null;
  const [username, expStr, sig] = parts;
  if (Number(expStr) < Math.floor(Date.now() / 1000)) return null;
  const expected = crypto.createHmac("sha256", secret).update(`${username}:${expStr}`).digest("hex");
  if (sig.length !== expected.length) return null;
  if (!crypto.timingSafeEqual(Buffer.from(sig), Buffer.from(expected))) return null;
  return username;
}

function requireAuth(secret) {
  return (req, res, next) => {
    if (req.query?.dl && /^\/api\/jobs\/[^/]+\/download$/.test(req.path)) {
      return next();
    }
    const token = req.cookies?.[COOKIE_NAME];
    const user = verifySession(token, secret);
    if (!user) {
      if (req.path.startsWith("/api/")) {
        return res.status(401).json({ detail: "Unauthorized" });
      }
      const nextUrl = encodeURIComponent(req.originalUrl || "/");
      return res.redirect(`/login?next=${nextUrl}`);
    }
    req.user = user;
    next();
  };
}

module.exports = { COOKIE_NAME, signSession, verifySession, requireAuth };
