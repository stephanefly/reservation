const planning = '/team/planning/';

self.addEventListener('push', event => {
    const payload = event.data ? event.data.json() : {};
    event.waitUntil(self.registration.showNotification(payload.title || 'MySelfieBooth', {
        body: payload.body || 'Ouvrez le planning des prestations.',
        tag: payload.tag || 'planning',
        data: {url: payload.url},
    }));
});

self.addEventListener('notificationclick', event => {
    event.notification.close();
    const requestedUrl = event.notification.data?.url;
    const url = /^\/team\/planning\/(#event-\d+)?$/.test(requestedUrl) ? requestedUrl : planning;
    event.waitUntil((async () => {
        const windows = await self.clients.matchAll({type: 'window', includeUncontrolled: true});
        const client = windows.find(window => window.url.startsWith(self.location.origin + planning));
        if (client) {
            await client.navigate(url);
            return client.focus();
        }
        return self.clients.openWindow(url);
    })());
});
