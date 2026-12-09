const { createHash } = require("node:crypto");
const { IdentityError } = require("./identity");

const kinds = new Set(["deadline", "course", "notice", "other"]);
const receiptPriority = { listed: 1, opened: 2 };
const pageSize = 50;

function invalid() {
  return new IdentityError(400, "invalid_input");
}

function text(value, minimum, maximum) {
  if (typeof value !== "string" || value.length < minimum || value.length > maximum) {
    throw invalid();
  }
  return value;
}

function fields(value, allowed) {
  if (!value || typeof value !== "object" || Array.isArray(value)
      || Object.keys(value).some((key) => !allowed.includes(key))) {
    throw invalid();
  }
  return value;
}

function timestamp(value) {
  const iso = text(value, 20, 30);
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z$/.test(iso)) {
    throw invalid();
  }
  const parsed = new Date(iso);
  if (!Number.isFinite(parsed.getTime()) || parsed.toISOString().slice(0, 19) !== iso.slice(0, 19)) {
    throw invalid();
  }
  return parsed.toISOString();
}

function keyFor(value) {
  return createHash("sha256").update(value).digest("hex");
}

function pathId(value) {
  try {
    return text(decodeURIComponent(value), 1, 200);
  } catch {
    throw invalid();
  }
}

function parseCursor(value) {
  if (value === undefined) {
    return 0;
  }
  if (typeof value !== "string" || !/^[1-9][0-9]{0,15}$/.test(value)) {
    throw invalid();
  }
  const cursor = Number(value);
  if (!Number.isSafeInteger(cursor)) {
    throw invalid();
  }
  return cursor;
}

function notification(value) {
  fields(value, ["type", "eventId", "version", "eventType", "title", "body",
    "target", "deepLink", "occurredAt"]);
  const version = value.version ?? 1;
  if ((value.type !== undefined && value.type !== "notification")
      || !Number.isSafeInteger(version) || version < 1) {
    throw invalid();
  }
  const target = fields(value.target, ["type", "id"]);
  return {
    type: "notification",
    eventId: text(value.eventId, 1, 200),
    version,
    eventType: text(value.eventType, 1, 200),
    title: text(value.title, 1, 200),
    body: text(value.body, 0, 2000),
    target: { type: text(target.type, 1, 200), id: text(target.id, 1, 200) },
    deepLink: text(value.deepLink ?? "", 0, 2048),
    occurredAt: timestamp(value.occurredAt),
  };
}

async function enqueueNotification(transaction, user, value) {
  const event = notification(value);
  const document = user.collection("notifications").doc(keyFor(event.eventId));
  const feed = user.collection("notificationState").doc("feed");
  const existing = await transaction.get(document);
  if (existing.exists && existing.data().event.version >= event.version) {
    return false;
  }
  const state = await transaction.get(feed);
  const sequence = (state.data()?.sequence ?? 0) + 1;
  if (!Number.isSafeInteger(sequence)) {
    throw new IdentityError(503, "service_unavailable");
  }
  transaction.set(feed, { sequence });
  transaction.set(document, { sequence, event });
  return true;
}

function createNotifications(firestore) {
  const userDocument = (db, uid) => db.collection("users").doc(uid);

  async function enqueue(uid, value) {
    if (typeof uid !== "string" || !/^[a-f0-9]{64}$/.test(uid)) {
      throw invalid();
    }
    const db = firestore();
    const user = userDocument(db, uid);
    return db.runTransaction((transaction) => enqueueNotification(transaction, user, value));
  }

  async function list(user, query) {
    const cursor = parseCursor(query.cursor);
    const page = await user.collection("notifications").orderBy("sequence")
      .startAfter(cursor).limit(pageSize).get();
    return {
      status: 200,
      body: {
        items: page.docs.map((document) => document.get("event")),
        nextCursor: page.empty ? null : String(page.docs.at(-1).get("sequence")),
      },
    };
  }

  async function receipt(db, user, eventId, body) {
    fields(body, ["status", "receivedAt"]);
    if (typeof body.status !== "string" || !Object.hasOwn(receiptPriority, body.status)) {
      throw invalid();
    }
    const receivedAt = timestamp(body.receivedAt);
    const key = keyFor(eventId);
    const event = user.collection("notifications").doc(key);
    const document = user.collection("notificationReceipts").doc(key);
    await db.runTransaction(async (transaction) => {
      const target = await transaction.get(event);
      if (!target.exists) {
        throw new IdentityError(404, "notification_not_found");
      }
      const existing = await transaction.get(document);
      const priorStatus = existing.get("status");
      if (existing.exists && receiptPriority[priorStatus] >= receiptPriority[body.status]) {
        return;
      }
      transaction.set(document, { status: body.status, receivedAt });
    });
    return { status: 204 };
  }

  async function handle(request, uid) {
    const { path, method, body } = request;
    const db = firestore();
    const user = userDocument(db, uid);
    if (path === "/api/v1/notifications" && method === "GET") {
      return list(user, request.query ?? {});
    }
    const receiptMatch = /^\/api\/v1\/notifications\/([^/]+)\/receipts$/.exec(path);
    if (receiptMatch && method === "POST") {
      return receipt(db, user, pathId(receiptMatch[1]), body);
    }
    const deviceMatch = /^\/api\/v1\/devices\/([^/]+)\/fcm-token$/.exec(path);
    if (deviceMatch && (method === "PUT" || method === "DELETE")) {
      const device = user.collection("notificationDevices").doc(keyFor(pathId(deviceMatch[1])));
      if (method === "PUT") {
        const token = text(fields(body, ["token"]).token, 1, 4096);
        if (/\s/.test(token)) {
          throw invalid();
        }
        await device.set({ token });
      } else {
        await device.delete();
      }
      return { status: 204 };
    }
    if (path === "/api/v1/notification-preferences" && method === "PUT") {
      const { enabledKinds } = fields(body, ["enabledKinds"]);
      if (!Array.isArray(enabledKinds) || enabledKinds.length > kinds.size
          || enabledKinds.some((kind) => !kinds.has(kind))
          || new Set(enabledKinds).size !== enabledKinds.length) {
        throw invalid();
      }
      await user.collection("notificationState").doc("preferences").set({ enabledKinds });
      return { status: 204 };
    }
    throw new IdentityError(404, "not_found");
  }

  return { handle, enqueue };
}

module.exports = { createNotifications, enqueueNotification };
