package com.quantumquadtrees.console

import org.json.JSONException
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/** The site or the house said no: `status` is its answer, or 0 when what it said made no sense. */
class Refused(what: String, val status: Int = 0) : Exception(what)

fun JSONObject.text(name: String): String = optString(name).ifEmpty { throw Refused("no $name") }

/** The few requests the app makes by itself, all to the site. */
object Web {
    const val JSON = "application/json"
    const val FORM = "application/x-www-form-urlencoded"

    class Answer(val json: JSONObject, val cookies: List<String>)

    fun form(vararg fields: Pair<String, String>) =
        fields.joinToString("&") { (name, value) -> "$name=${URLEncoder.encode(value, "UTF-8")}" }

    fun get(address: String, bearer: String): String {
        val call = URL(address).openConnection() as HttpURLConnection
        try {
            call.connectTimeout = 15_000
            call.readTimeout = 30_000
            call.instanceFollowRedirects = false
            call.setRequestProperty("Authorization", "Bearer $bearer")
            if (call.responseCode != 200) throw Refused("${call.url.path} ${call.responseCode}", call.responseCode)
            return call.inputStream.bufferedReader().readText()
        } finally {
            call.disconnect()
        }
    }

    fun post(address: String, body: String, type: String = JSON, bearer: String? = null, patience: Int = 30_000): Answer {
        val call = URL(address).openConnection() as HttpURLConnection
        try {
            call.requestMethod = "POST"
            call.connectTimeout = patience / 2
            call.readTimeout = patience
            call.instanceFollowRedirects = false
            call.doOutput = true
            call.setRequestProperty("Content-Type", type)
            if (bearer != null) call.setRequestProperty("Authorization", "Bearer $bearer")
            call.outputStream.use { it.write(body.toByteArray()) }
            if (call.responseCode !in 200..299) throw Refused("${call.url.path} ${call.responseCode}", call.responseCode)
            val cookies = call.headerFields.filterKeys { it.equals("Set-Cookie", ignoreCase = true) }.values.flatten()
            return Answer(JSONObject(call.inputStream.bufferedReader().readText().ifBlank { "{}" }), cookies)
        } catch (e: JSONException) {
            throw Refused("${call.url.path} answered something else")
        } finally {
            call.disconnect()
        }
    }
}
