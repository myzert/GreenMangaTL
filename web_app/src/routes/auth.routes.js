const express = require("express");
const { COOKIE_NAME, signSession } = require("../middleware/auth");

function createAuthRouter({ username, password, sessionSecret }) {
  const router = express.Router();

  router.get("/login", (req, res) => {
    res.render("login", { error: null, nextUrl: req.query.next || "/" });
  });

  router.post("/login", (req, res) => {
    const { username: u, password: p, nextUrl } = req.body;
    if (u !== username || p !== password) {
      return res.status(401).render("login", { error: "Username atau password salah.", nextUrl: nextUrl || "/" });
    }
    const token = signSession(u, sessionSecret);
    res.cookie(COOKIE_NAME, token, {
      httpOnly: true,
      sameSite: "lax",
      maxAge: 86400 * 7 * 1000,
    });
    const safeNext = nextUrl && String(nextUrl).startsWith("/") ? nextUrl : "/";
    return res.redirect(safeNext);
  });

  router.get("/logout", (req, res) => {
    res.clearCookie(COOKIE_NAME);
    res.redirect("/login");
  });

  return router;
}

module.exports = { createAuthRouter };
