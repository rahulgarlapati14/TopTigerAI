self.addEventListener('push', event => {
  event.waitUntil(self.registration.showNotification('TopTigerAI', {
    body: 'Your boxing video review has finished.',
    tag: 'review-finished',
  }));
});

self.addEventListener('notificationclick', event => {
  event.notification.close();
  event.waitUntil(self.clients.openWindow('/?tab=review'));
});
