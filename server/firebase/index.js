const { initializeApp } = require("firebase-admin/app");
const { getAuth } = require("firebase-admin/auth");
const { FieldValue, getFirestore } = require("firebase-admin/firestore");
const { onRequest } = require("firebase-functions/v2/https");
const { createApi } = require("./api");
const { createCalendar } = require("./calendar");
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
  notifications: notifications.handle,
}));
