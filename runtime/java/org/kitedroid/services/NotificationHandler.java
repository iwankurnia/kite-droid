package org.kitedroid.services;

import android.app.INotificationManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.content.pm.ParceledListSlice;
import java.util.ArrayList;

/** Android's notification service, as far as an app asks it about its own: {@link Notifications} does it. */
final class NotificationHandler extends Handler {
    private final Notifications notifications;

    NotificationHandler(Notifications notifications) {
        super(INotificationManager.class);
        this.notifications = notifications;
    }

    void enqueueNotificationWithTag(String pkg, String opPkg, String tag, int id,
            Notification notification, int userId) {
        notifications.notify(tag, id, notification);
    }

    void cancelNotificationWithTag(String pkg, String opPkg, String tag, int id, int userId) {
        notifications.cancel(tag, id);
    }

    void cancelAllNotifications(String pkg, int userId) {
        notifications.cancelAll();
    }

    void createNotificationChannels(String pkg, ParceledListSlice<?> list) {
        notifications.create(list);
    }

    NotificationChannel getNotificationChannel(String pkg, int userId, String target, String id) {
        return notifications.channel(id);
    }

    ParceledListSlice<?> getNotificationChannels(String pkg, String target, int userId) {
        return notifications.channels();
    }

    void deleteNotificationChannel(String pkg, String id) {
        notifications.delete(id);
    }

    ParceledListSlice<?> getAppActiveNotifications(String pkg, int userId) {
        return new ParceledListSlice<>(new ArrayList<>());
    }

    boolean areNotificationsEnabledForPackage(String pkg, int uid) {
        return notifications.enabled();
    }
}
