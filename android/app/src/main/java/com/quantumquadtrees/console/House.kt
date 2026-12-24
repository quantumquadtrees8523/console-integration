package com.quantumquadtrees.console

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.security.MessageDigest
import java.util.Base64

/**
 * The house as something that can notify this phone. The app registers with it as any phone app does with Home
 * Assistant, so everything there that can notify a phone can notify this one (console-relay,
 * protocol/tunnel.md, "Notifications for Console's own apps").
 */
class House(private val site: String) {
    /**
     * Registers this phone with the sign-in its pages use. The house then knows it by a webhook: with it, and no
     * sign-in, the app says what was tapped.
     */
    fun register(tokens: JSONObject, phone: Phone): Registered {
        val again = Web.form(
            "grant_type" to "refresh_token",
            "refresh_token" to tokens.text("refresh_token"),
            "client_id" to tokens.text("clientId"),
        )
        val access = Web.post("$site/auth/token", again, Web.FORM).json.text("access_token")
        val name = phone.known ?: free(phone.name, access)
        val about = about(phone, signInOf(access))
            .put("device_name", name)
            .put("app_id", BuildConfig.APPLICATION_ID)
            .put("app_name", "Console")
            .put("device_id", phone.id)
            .put("os_name", "Android")
            .put("supports_encryption", false)
        return Registered(Web.post("$site/api/mobile_app/registrations", about.toString(), bearer = access).json.text("webhook_id"), name)
    }

    /**
     * A name nothing else in the house goes by. Home Assistant tells phones apart by name alone: of two "Pixel 8"s,
     * one would never hear a thing.
     */
    private fun free(name: String, access: String): String {
        val all = JSONArray(Web.get("$site/api/services", access))
        val taken = (0 until all.length()).map { all.getJSONObject(it) }.firstOrNull { it.optString("domain") == "notify" }
            ?.optJSONObject("services") ?: return name
        fun action(it: String) = "mobile_app_" + it.lowercase().replace(Regex("[^a-z0-9]+"), "_").trim('_')
        return (sequenceOf(name) + (2..99).asSequence().map { "$name $it" }).first { !taken.has(action(it)) }
    }

    /** Still here, and this is how to reach it now. */
    fun renew(webhook: String, phone: Phone, signIn: String) = tell(webhook, "update_registration", about(phone, signIn))

    /** A button on a notification was tapped. Whoever sent it listens for this. */
    fun tapped(webhook: String, action: String, tag: String) = tell(
        webhook, "fire_event",
        JSONObject().put("event_type", "mobile_app_notification_action")
            .put("event_data", JSONObject().put("action", action).put("tag", tag)),
        patience = 8_000, // Android gives a tap ten seconds
    )

    private fun tell(webhook: String, what: String, data: JSONObject, patience: Int = 30_000) {
        Web.post("$site/api/webhook/$webhook", JSONObject().put("type", what).put("data", data).toString(), patience = patience)
    }

    private fun about(phone: Phone, signIn: String) = JSONObject()
        .put("app_version", BuildConfig.VERSION_NAME)
        .put("device_name", phone.known ?: phone.name)
        .put("manufacturer", phone.maker)
        .put("model", phone.model)
        .put("os_version", phone.version)
        .put(
            "app_data",
            JSONObject().put("push_url", "$site/_console/push").put("push_token", phone.address).put("console_sign_in", signIn),
        )

    companion object {
        /** Which of the person's sign-ins a token is from: Home Assistant's own id for it, which is no secret. */
        fun signInOf(access: String): String = try {
            JSONObject(String(Base64.getUrlDecoder().decode(access.split(".")[1]))).text("iss")
        } catch (e: IndexOutOfBoundsException) {
            throw Refused("not a token")
        } catch (e: IllegalArgumentException) {
            throw Refused("not a token")
        } catch (e: JSONException) {
            throw Refused("not a token")
        }

        /** How a notification says which house it's from, without saying the webhook. */
        fun markOf(webhook: String): String =
            MessageDigest.getInstance("SHA-256").digest(webhook.toByteArray()).joinToString("") { "%02x".format(it) }
    }
}

class Registered(val webhook: String, val name: String)

/** This phone. `known` is what a house already calls it, and `address` where Google's push service finds the app. */
class Phone(val id: String, val name: String, val known: String?, val maker: String, val model: String, val version: String, val address: String)
