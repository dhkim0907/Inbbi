const { initializeApp } = require("firebase-admin/app");
const { getAuth } = require("firebase-admin/auth");
const { FieldValue, getFirestore } = require("firebase-admin/firestore");
const { getMessaging } = require("firebase-admin/messaging");
const { warn } = require("firebase-functions/logger");
const { onRequest } = require("firebase-functions/v2/https");
const { onSchedule } = require("firebase-functions/v2/scheduler");
const { createApi } = require("./api");
const { createCalendar } = require("./calendar");
const { createDeadlineSync } = require("./deadline-sync");
const { createDeadlineDelivery } = require("./deadline-delivery");
const { createIdentityBridge } = require("./identity");
const { createNotifications } = require("./notifications");

const adminApp = initializeApp();
const firestore = () => getFirestore(adminApp);
const identity = createIdentityBridge({
  auth: () => getAuth(adminApp),
  firestore,
  serverTimestamp: () => FieldValue.serverTimestamp(),
});

const calendar = createCalendar(firestore);
const notifications = createNotifications(firestore);
exports.api = onRequest({ cors: false }, createApi(identity, process.env, {
  calendar,
  deadlineSync: createDeadlineSync(firestore, identity.courseDeadlines),
  notifications: notifications.handle,
}));

const local = process.env.FUNCTIONS_EMULATOR === "true"
  || Boolean(process.env.FIRESTORE_EMULATOR_HOST)
  || [process.env.GCLOUD_PROJECT, process.env.GOOGLE_CLOUD_PROJECT, adminApp.options.projectId]
    .some((project) => project?.startsWith("demo-"));
const runDeadlineDelivery = createDeadlineDelivery(firestore, local ? null : () => getMessaging(adminApp));
exports.deliverCourseDeadlineReminders = onSchedule({
  schedule: "every 5 minutes",
  timeZone: "Etc/UTC",
  maxInstances: 1,
}, async () => {
  const counts = await runDeadlineDelivery();
  if (counts.pushFailed > 0) {
    warn("Course reminder delivery had FCM failures", counts);
  }
});
