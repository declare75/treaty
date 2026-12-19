self.addEventListener('push',event=>{
    const data=event.data.json();
    event.waitUntil(self.registration.showNotification('Treaty',{body:data.title,data:data.path}));
});
self.addEventListener('notificationclick',event=>{
    event.notification.close();
    const url=new URL(event.notification.data,self.location.origin);
    if (url.origin===self.location.origin) event.waitUntil(self.clients.openWindow(url.href));
});
