const INVALID_FIREBASE_TOKENS = new Set([
  "auth/argument-error",
  "auth/invalid-argument",
  "auth/invalid-id-token",
  "auth/id-token-expired",
  "auth/id-token-revoked",
  "auth/user-disabled",
  "auth/user-not-found",
]);

class IdentityError extends Error {
  constructor(status, code) {
    super(code);
    this.status = status;
    this.code = code;
  }
}

function sessionEndpoint(env) {
  let url;
  try {
    url = new URL(env.INBBI_SESSION_API_URL);
  } catch {
    throw new IdentityError(503, "service_unavailable");
  }

  const localDemo = env.FUNCTIONS_EMULATOR === "true"
    && env.GCLOUD_PROJECT?.startsWith("demo-")
    && ["127.0.0.1", "[::1]", "localhost"].includes(url.hostname);
  const allowedProtocol = url.protocol === "https:"
    || (localDemo && url.protocol === "http:");
  if (!allowedProtocol || url.username || url.password || url.search || url.hash
      || url.pathname !== "/api/v1/auth/me") {
    throw new IdentityError(503, "service_unavailable");
  }
  return url;
}

function createIdentityBridge({ auth, firestore, serverTimestamp, env = process.env }) {
  async function readSessionApi(authorization, path) {
    const token = /^Bearer ([A-Za-z0-9_-]{1,512})$/i.exec(authorization ?? "")?.[1];
    if (!token) {
      throw new IdentityError(401, "invalid_credentials");
    }

    const url = sessionEndpoint(env);
    url.pathname = path;
    const signal = AbortSignal.timeout(5000);
    let response;
    try {
      response = await fetch(url, {
        method: "GET",
        headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
        redirect: "manual",
        signal,
      });
    } catch {
      throw new IdentityError(503, "service_unavailable");
    }

    if (response.status !== 200) {
      await response.body?.cancel().catch(() => {});
      if (response.status === 401 || response.status === 403) {
        throw new IdentityError(401, "invalid_credentials");
      }
      throw new IdentityError(502, "session_service_error");
    }

    try {
      return await response.json();
    } catch {
      if (signal.aborted) {
        throw new IdentityError(503, "service_unavailable");
      }
      throw new IdentityError(502, "session_service_error");
    }

  }

  async function resolveUserId(authorization) {
    const uid = (await readSessionApi(authorization, "/api/v1/auth/me"))?.userId;
    if (typeof uid !== "string" || !/^[a-f0-9]{64}$/.test(uid)) {
      throw new IdentityError(502, "session_service_error");
    }
    return uid;
  }

  return {
    resolveUserId,

    async courseDeadlines(authorization) {
      const payload = await readSessionApi(authorization, "/api/v1/course-deadlines");
      const states = ["ready", "partial", "stale", "unavailable", "not_collected"];
      if (!states.includes(payload?.status) || !Array.isArray(payload.items)
          || (payload.collectedAt !== null && typeof payload.collectedAt !== "string")) {
        throw new IdentityError(502, "session_service_error");
      }
      return { status: payload.status, collectedAt: payload.collectedAt, items: payload.items };
    },

    async exchange(authorization) {
      const uid = await resolveUserId(authorization);
      const customToken = await auth().createCustomToken(uid);
      try {
        await firestore().collection("users").doc(uid).create({
          createdAt: serverTimestamp(),
        });
      } catch (error) {
        if (error.code !== 6) { // gRPC ALREADY_EXISTS means the profile was retained.
          throw error;
        }
      }
      return { customToken };
    },

    async profile(authorization, idToken) {
      if (typeof idToken !== "string" || idToken.length > 8192
          || !/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*$/.test(idToken)) {
        throw new IdentityError(401, "invalid_credentials");
      }

      const uid = await resolveUserId(authorization);
      let verified;
      try {
        verified = await auth().verifyIdToken(idToken, true);
      } catch (error) {
        if (INVALID_FIREBASE_TOKENS.has(error.code)) {
          throw new IdentityError(401, "invalid_credentials");
        }
        throw error;
      }
      if (verified.uid !== uid) {
        throw new IdentityError(403, "forbidden");
      }

      const snapshot = await firestore().collection("users").doc(uid).get();
      if (!snapshot.exists) {
        throw new IdentityError(404, "profile_not_found");
      }
      return { uid, createdAt: snapshot.get("createdAt").toDate().toISOString() };
    },
  };
}

module.exports = { createIdentityBridge, IdentityError };
