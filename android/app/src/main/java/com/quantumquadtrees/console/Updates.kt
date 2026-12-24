package com.quantumquadtrees.console

import android.app.Activity
import android.app.PendingIntent
import android.content.ActivityNotFoundException
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.content.pm.PackageInstaller.SessionParams
import android.os.Build
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/** The number in version.json, beside the newest APK (.github/workflows/android.yml writes both). */
fun newer(versionJson: String, mine: Int): Boolean = try {
    JSONObject(versionJson).getInt("code") > mine
} catch (e: JSONException) {
    false
}

/**
 * A new version of the app itself. The house's pages never need one. Android takes it only when it's signed with
 * the key this one is, so a swapped file is refused by the phone.
 */
object Updates {
    /** Hears that the update didn't go in. When it does, Android closes the app, so there is nothing to hear. */
    @Volatile var stopped: (() -> Unit)? = null

    /** Whether there's a newer one. No, when that can't be found out. */
    fun waiting(): Boolean = try {
        get("version.json") { newer(it.inputStream.bufferedReader().readText(), BuildConfig.VERSION_CODE) }
    } catch (e: IOException) {
        false
    }

    /** Downloads it straight into Android's installer, and hands it over. */
    @Throws(IOException::class)
    fun install(context: Context) {
        val installer = context.packageManager.packageInstaller
        val params = SessionParams(SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(context.packageName) // nothing but this app
        if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(SessionParams.USER_ACTION_NOT_REQUIRED)
        val id = installer.createSession(params)
        try {
            installer.openSession(id).use { session ->
                get("console.apk") { from ->
                    session.openWrite("console.apk", 0, from.contentLengthLong).use { to ->
                        from.inputStream.copyTo(to)
                        session.fsync(to)
                    }
                }
                // Android fills in how it went, so it has to be able to change this one.
                val changeable = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
                val told = Intent(context, InstallReceiver::class.java)
                session.commit(
                    PendingIntent.getBroadcast(context, id, told, changeable or PendingIntent.FLAG_UPDATE_CURRENT).intentSender,
                )
            }
        } catch (e: IOException) {
            installer.abandonSession(id)
            throw e
        }
    }

    private fun <T> get(file: String, use: (HttpURLConnection) -> T): T {
        val call = URL("${BuildConfig.UPDATES}/$file").openConnection() as HttpURLConnection
        try {
            call.connectTimeout = 15_000
            call.readTimeout = 30_000
            call.useCaches = false
            if (call.responseCode != 200) throw IOException("$file ${call.responseCode}")
            return use(call)
        } finally {
            call.disconnect()
        }
    }
}

/** What Android's installer says: that it needs the person's yes, or that it stopped. */
class InstallReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        if (status == PackageInstaller.STATUS_SUCCESS) return
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            @Suppress("DEPRECATION")
            val ask = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
            try {
                return context.startActivity(ask.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            } catch (e: ActivityNotFoundException) { /* it stopped, then */ }
        }
        Updates.stopped?.invoke()
    }
}
