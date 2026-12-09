const { createHash } = require("node:crypto");
const { enqueueNotification } = require("./notifications");

const BATCH_SIZE = 50;
const MAX_DEVICES = 100;
const SOURCE = "iclass-deadline";
const REMINDER_PATH = /^users\/([a-f0-9]{64})\/deadlineReminders\/(iclass-[a-f0-9]{64})$/;

function hash(value) {
  return createHash("sha256").update(value).digest("hex");
}

function createDeadlineDelivery(firestore, messaging, { clock = Date.now } = {}) {
  async function claim(db, reference, now) {
    const match = REMINDER_PATH.exec(reference.path);
    if (!match) return null;
    const [, uid, id] = match;
    const user = db.collection("users").doc(uid);
    const state = user.collection("notificationState");
    return db.runTransaction(async (transaction) => {
      const reminder = (await transaction.get(reference)).data();
      if (reminder?.source !== SOURCE || !reminder.scheduledAt || reminder.scheduledAt > now
          || reminder.processedAt) return null;

      const { scheduledAt, ...retained } = reminder;
      const processed = { ...retained, processedAt: now };
      const due = Date.parse(reminder.dueAt);
      if (!Number.isFinite(due) || due <= Date.parse(now)) {
        transaction.set(reference, processed);
        return { user };
      }

      const preferences = (await transaction.get(state.doc("preferences"))).data();
      if (preferences && (!Array.isArray(preferences.enabledKinds)
          || !preferences.enabledKinds.includes("deadline"))) {
        transaction.set(reference, processed);
        return { user };
      }

      const eventId = SOURCE + ":" + hash(JSON.stringify([reminder.deadlineId, reminder.dueAt]));
      const event = {
        type: "notification",
        eventId,
        version: 1,
        eventType: "schedule.deadline",
        title: reminder.title,
        body: "I-Class 마감이 다가오고 있습니다.",
        target: { type: "calendarEvent", id },
        deepLink: "",
        occurredAt: now,
      };
      const enqueued = await enqueueNotification(transaction, user, event);
      transaction.set(reference, processed);
      return { user, event: enqueued ? event : null };
    });
  }

  async function push(user, event) {
    const { docs } = await user.collection("notificationDevices").limit(MAX_DEVICES).get();
    const tokens = [...new Set(docs.map((doc) => doc.data()?.token).filter(
      (token) => typeof token === "string" && token.length > 0 && token.length <= 4096
    ))];
    if (!tokens.length) return { successCount: 0, failureCount: 0 };
    // Keep course details in the authenticated feed, including on shared devices.
    const title = "I-Class 마감 알림";
    return messaging().sendEachForMulticast({
      tokens,
      notification: { title, body: event.body },
      data: {
        ...event,
        title,
        version: String(event.version),
        target: JSON.stringify(event.target),
      },
    });
  }

  return async () => {
    const db = firestore();
    const now = new Date(clock()).toISOString();
    const { docs } = await db.collectionGroup("deadlineReminders")
      .where("scheduledAt", "<=", now).orderBy("scheduledAt").limit(BATCH_SIZE).get();
    const counts = { processed: 0, pushed: 0, pushFailed: 0 };
    for (const doc of docs) {
      const result = await claim(db, doc.ref, now);
      if (!result) continue;
      counts.processed++;
      if (!result.event || !messaging) continue;
      // The durable feed is committed before FCM. An ambiguous or failed
      // multicast is not retried so it cannot duplicate a push on reruns.
      try {
        const report = await push(result.user, result.event);
        counts.pushed += report.successCount;
        counts.pushFailed += report.failureCount;
      } catch {
        counts.pushFailed++;
      }
    }
    return counts;
  };
}

module.exports = { createDeadlineDelivery };
