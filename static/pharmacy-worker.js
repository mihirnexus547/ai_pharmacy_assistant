self.addEventListener("push", event => {
    event.waitUntil(self.registration.showNotification("PharmAssist", {
        body: "You have a new pharmacy alert. Open your Alerts to review it.",
        tag: "pharmacy-alert"
    }));
});
self.addEventListener("notificationclick", event => {
    event.notification.close();
    event.waitUntil(clients.openWindow("/assistant#alerts"));
});
