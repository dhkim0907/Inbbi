const { IdentityError } = require("./identity");

const TOKEN_PATH = "/api/v1/auth/firebase/token";
const PROFILE_PATH = "/api/v1/firebase/profile";

function serveApi(request, response) {
  if (request.path !== "/healthz") {
    return response.status(404).json({ detail: "Not Found" });
  }

  if (request.method !== "GET") {
    response.set("Allow", "GET");
    return response.status(405).json({ detail: "Method Not Allowed" });
  }

  return response.status(200).json({ status: "ok" });
}

function createApi(identity, env = process.env) {
  return async (request, response) => {
    const isTokenRoute = request.path === TOKEN_PATH;
    if (!isTokenRoute && request.path !== PROFILE_PATH) {
      return serveApi(request, response);
    }

    const method = isTokenRoute ? "POST" : "GET";
    response.set("Cache-Control", "no-store");
    response.vary("Origin");
    const origin = request.get("Origin");
    if (origin !== undefined) {
      const allowed = (env.INBBI_FIREBASE_ALLOWED_ORIGINS ?? "")
        .split(",").map((value) => value.trim());
      if (!/^https?:\/\/[^\s/]+$/.test(origin) || !allowed.includes(origin)) {
        return response.status(403).json({ error: "forbidden" });
      }
      response.set("Access-Control-Allow-Origin", origin);
    }

    if (request.method === "OPTIONS") {
      response.set("Access-Control-Allow-Methods", `${method}, OPTIONS`);
      response.set("Access-Control-Allow-Headers", isTokenRoute
        ? "Authorization, Content-Type"
        : "Authorization, X-Firebase-ID-Token");
      return response.status(204).end();
    }

    if (request.method !== method) {
      response.set("Allow", `${method}, OPTIONS`);
      return response.status(405).json({ detail: "Method Not Allowed" });
    }

    try {
      const authorization = request.get("Authorization");
      const payload = isTokenRoute
        ? await identity.exchange(authorization)
        : await identity.profile(authorization, request.get("X-Firebase-ID-Token"));
      return response.status(200).json(payload);
    } catch (error) {
      if (error instanceof IdentityError) {
        return response.status(error.status).json({ error: error.code });
      }
      return response.status(503).json({ error: "service_unavailable" });
    }
  };
}

module.exports = { createApi, serveApi };
