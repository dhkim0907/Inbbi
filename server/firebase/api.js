const { IdentityError } = require("./identity");

const TOKEN_PATH = "/api/v1/auth/firebase/token";
const PROFILE_PATH = "/api/v1/firebase/profile";
const COURSE_DEADLINES_PATH = "/api/v1/course-deadlines";
const DOMAIN_ROUTES = [
  { path: /^\/api\/v1\/calendar\/sync-course-deadlines$/, methods: ["POST"], domain: "deadlineSync" },
  { path: /^\/api\/v1\/calendar\/events$/, methods: ["GET"], domain: "calendar" },
  { path: /^\/api\/v1\/calendar\/app-events$/, methods: ["POST"], domain: "calendar" },
  { path: /^\/api\/v1\/calendar\/app-events\/[^/]+$/, methods: ["PATCH", "DELETE"], domain: "calendar" },
  { path: /^\/api\/v1\/notifications$/, methods: ["GET"], domain: "notifications" },
  { path: /^\/api\/v1\/notifications\/[^/]+\/receipts$/, methods: ["POST"], domain: "notifications" },
  { path: /^\/api\/v1\/devices\/[^/]+\/fcm-token$/, methods: ["PUT", "DELETE"], domain: "notifications" },
  { path: /^\/api\/v1\/notification-preferences$/, methods: ["PUT"], domain: "notifications" },
];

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

function createApi(identity, env = process.env, domains = {}) {
  return async (request, response) => {
    const isTokenRoute = request.path === TOKEN_PATH;
    const isProfileRoute = request.path === PROFILE_PATH;
    const isCourseDeadlinesRoute = request.path === COURSE_DEADLINES_PATH;
    const route = DOMAIN_ROUTES.find(({ path, domain }) =>
      domains[domain] && path.test(request.path));
    if (!isTokenRoute && !isProfileRoute && !isCourseDeadlinesRoute && !route) {
      return serveApi(request, response);
    }

    const methods = route?.methods ?? [isTokenRoute ? "POST" : "GET"];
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
      response.set("Access-Control-Allow-Methods", [...methods, "OPTIONS"].join(", "));
      response.set("Access-Control-Allow-Headers", isProfileRoute
        ? "Authorization, X-Firebase-ID-Token"
        : "Authorization, Content-Type");
      return response.status(204).end();
    }

    if (!methods.includes(request.method)) {
      response.set("Allow", [...methods, "OPTIONS"].join(", "));
      return response.status(405).json({ detail: "Method Not Allowed" });
    }

    try {
      const authorization = request.get("Authorization");
      if (isCourseDeadlinesRoute) {
        return response.status(200).json(await identity.courseDeadlines(authorization));
      }
      if (route) {
        if (["POST", "PATCH", "PUT"].includes(request.method) &&
            (!request.is("application/json") || request.rawBody?.length > 16_384)) {
          throw new IdentityError(400, "invalid_input");
        }
        const uid = await identity.resolveUserId(authorization);
        const result = await domains[route.domain](request, uid);
        return result.status === 204
          ? response.status(204).end()
          : response.status(result.status).json(result.body);
      }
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
