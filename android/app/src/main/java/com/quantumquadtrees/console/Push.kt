package com.quantumquadtrees.console

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.util.Log
import android.widget.Toast
import com.google.android.gms.tasks.Tasks
import com.google.firebase.FirebaseApp
import com.google.firebase.installations.FirebaseInstallations
import com.google.firebase.messaging.FirebaseMessaging
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.util.UUID
import kotlin.concurrent.thread

private const val CHANNEL = "house"
private const val CLEAR = "clear_notification" // Home Assistant's word for taking one back
private const val TAG = "Console"

/** Notifications from the house: letting it reach this phone, and showing what it sends. */
object Push {
    private val house = House(BuildConfig.SITE)

    /** Where Google's push service finds this app, or null in a build without its Firebase ids. A test puts its own. */
    var address: (Context) -> String? = { context ->
        if (!possible(context)) null
        else {
            FirebaseMessaging.getInstance().isAutoInitEnabled = true // from now on it says when the address changes
            Tasks.await(FirebaseMessaging.getInstance().register())
            Tasks.await(FirebaseInstallations.getInstance().id)
        }
    }

    /** Whether this build can have any: one without its Firebase ids asks nobody to allow them. */
    fun possible(context: Context) = FirebaseApp.getApps(context).isNotEmpty()

    private fun kept(context: Context) = context.getSharedPreferences("push", Context.MODE_PRIVATE)
    private fun manager(context: Context) = context.getSystemService(NotificationManager::class.java)

    /**
     * The house may notify this phone, from here on. `tokens` is the sign-in its pages keep: the same one registers
     * once, and after that the house is only told that the app is still here. Not on the main thread.
     */
    @Synchronized
    fun join(context: Context, tokens: String) {
        try {
            val mine = JSONObject(tokens)
            val phone = phone(context, address(context) ?: return)
            val signIn = House.signInOf(mine.text("access_token"))
            val webhook = kept(context).getString("webhook", null)
            kept(context).edit().putString("address", phone.address).apply()
            if (webhook != null && kept(context).getString("sign_in", null) == signIn) {
                try {
                    return house.renew(webhook, phone, signIn)
                } catch (e: Refused) {
                    if (e.status != 404 && e.status != 410) throw e // else the house has let it go: register again
                }
            }
            val new = house.register(mine, phone)
            kept(context).edit().putString("webhook", new.webhook).putString("name", new.name).putString("sign_in", signIn).apply()
        } catch (e: Exception) { // no internet, no Play services, a house from before: the next start tries again
            Log.w(TAG, "notifications: not set up (${e.javaClass.simpleName})")
        }
    }

    /** Signed out: nothing more from that house, even if it still sends. */
    fun leave(context: Context) {
        kept(context).edit().remove("webhook").remove("sign_in").apply()
        manager(context).cancelAll()
    }

    /** Google gave this phone another address, maybe while the app wasn't open. */
    @Synchronized
    fun moved(context: Context, address: String) {
        if (address == kept(context).getString("address", null)) return
        val webhook = kept(context).getString("webhook", null) ?: return
        val signIn = kept(context).getString("sign_in", null) ?: return
        house.renew(webhook, phone(context, address), signIn)
        kept(context).edit().putString("address", address).apply()
    }

    private fun phone(context: Context, address: String): Phone {
        val id = kept(context).getString("device", null)
            ?: UUID.randomUUID().toString().also { kept(context).edit().putString("device", it).apply() }
        val called = Settings.Global.getString(context.contentResolver, Settings.Global.DEVICE_NAME) ?: Build.MODEL
        // Its own name, beside Home Assistant's app on the same phone.
        return Phone(id, "Console on $called", kept(context).getString("name", null), Build.MANUFACTURER, Build.MODEL, Build.VERSION.RELEASE, address)
    }

    fun show(context: Context, note: Map<String, String>) {
        val webhook = kept(context).getString("webhook", null) ?: return
        if (note["house"] != House.markOf(webhook)) return // from a home this app isn't in any more
        val words = note["message"].orEmpty()
        val tag = note["tag"] ?: UUID.randomUUID().toString() // without one, each stands by itself
        if (words == CLEAR) return manager(context).cancel(tag, 0)
        manager(context).createNotificationChannel(
            NotificationChannel(CHANNEL, context.getString(R.string.from_the_house), NotificationManager.IMPORTANCE_HIGH),
        )
        val made = Notification.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_note)
            .setColor(context.getColor(R.color.ember))
            .setContentTitle(note["title"] ?: context.getString(R.string.app_name))
            .setContentText(words)
            .setStyle(Notification.BigTextStyle().bigText(words))
            .setContentIntent(opens(context, tag, note["url"]))
            .setAutoCancel(true)
        for ((action, title) in buttons(note["actions"])) {
            made.addAction(Notification.Action.Builder(null, title, taps(context, tag, action)).build())
        }
        manager(context).notify(tag, 0, made.build())
    }

    private fun buttons(actions: String?): List<Pair<String, String>> = try {
        val all = JSONArray(actions ?: "[]")
        (0 until all.length()).map { all.getJSONObject(it).run { getString("action") to getString("title") } }
    } catch (e: JSONException) {
        emptyList()
    }

    private fun opens(context: Context, tag: String, url: String?) = PendingIntent.getActivity(
        context, tag.hashCode(),
        Intent(context, MainActivity::class.java).addFlags(MainActivity.ON_TOP).putExtra(MainActivity.TO, url),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    private fun taps(context: Context, tag: String, action: String) = PendingIntent.getBroadcast(
        context, "$tag $action".hashCode(),
        Intent(context, TapReceiver::class.java).putExtra("tag", tag).putExtra("action", action),
        PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    /** Tells the house. The notification goes once it knows, and stays when it couldn't be told. */
    fun tapped(context: Context, tag: String, action: String) {
        try {
            house.tapped(kept(context).getString("webhook", null) ?: return, action, tag)
            manager(context).cancel(tag, 0)
        } catch (e: Exception) {
            if (e !is IOException && e !is Refused) throw e
            Handler(Looper.getMainLooper()).post { Toast.makeText(context, R.string.offline, Toast.LENGTH_LONG).show() }
        }
    }
}

/** Google's push service, handing over. */
class PushService : FirebaseMessagingService() {
    override fun onMessageReceived(message: RemoteMessage) = Push.show(this, message.data)

    override fun onRegistered(installationId: String) {
        try {
            Push.moved(this, installationId)
        } catch (e: Exception) {
            if (e !is IOException && e !is Refused) throw e // else the app's next start says it
        }
    }
}

/** A button on a notification. */
class TapReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val tag = intent.getStringExtra("tag") ?: return
        val action = intent.getStringExtra("action") ?: return
        val done = goAsync()
        thread { try { Push.tapped(context.applicationContext, tag, action) } finally { done.finish() } }
    }
}
