const path = require("path");
const crypto = require("crypto");
require("dotenv").config({ path: path.resolve(__dirname, "../.env") });

const express = require("express");
const cookieParser = require("cookie-parser");
const { requireAuth } = require("./middleware/auth");
const { createAuthRouter } = require("./routes/auth.routes");
const { createProjectRouter } = require("./routes/project.routes");

const app = express();
const PORT = Number(process.env.PORT || 3000);
const AUTH_USERNAME = process.env.TL_USERNAME || "yuri";
const AUTH_PASSWORD = process.env.TL_PASSWORD || "izanurdin";
const SESSION_SECRET = process.env.TL_SESSION_SECRET || crypto.randomBytes(32).toString("hex");

app.set("view engine", "ejs");
app.set("views", path.join(__dirname, "views"));

app.use(express.json({ limit: "50mb" }));
app.use(express.urlencoded({ extended: true, limit: "50mb" }));
app.use(cookieParser());
app.use("/public", express.static(path.join(__dirname, "public"), { maxAge: 0, etag: false, setHeaders: (res) => res.setHeader("Cache-Control", "no-store") }));

app.use(createAuthRouter({ username: AUTH_USERNAME, password: AUTH_PASSWORD, sessionSecret: SESSION_SECRET }));
app.use(requireAuth(SESSION_SECRET), createProjectRouter());

app.listen(PORT, "127.0.0.1", () => {
  console.log(`TL-NINONAKANO EJS Workspace running on http://127.0.0.1:${PORT}`);
});
