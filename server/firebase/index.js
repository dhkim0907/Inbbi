const { initializeApp } = require("firebase-admin/app");
const { getAuth } = require("firebase-admin/auth");
const { FieldValue, getFirestore } = require("firebase-admin/firestore");
const { onRequest } = require("firebase-functions/v2/https");
const { createApi } = require("./api");
const { createIdentityBridge } = require("./identity");

const adminApp = initializeApp();
const identity = createIdentityBridge({
  auth: () => getAuth(adminApp),
  firestore: () => getFirestore(adminApp),
  serverTimestamp: () => FieldValue.serverTimestamp(),
});

exports.api = onRequest({ cors: false }, createApi(identity));
